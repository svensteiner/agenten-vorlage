"""Run Python only inside a pinned, offline Linux container. No host project mounts."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from uuid import uuid4

from .mcp import Fehler

IMAGE = "python@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1"
PINS = {
    "iniconfig-2.3.1-py3-none-any.whl": "9121e2c1fdb355232495be3194c8dfe87ccc2d5dee45947b78e68f499790d7a7",
    "packaging-26.4-py3-none-any.whl": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
    "pluggy-1.7.0-py3-none-any.whl": "7dd7b0d8832ba3cb632c306926ded123429211b83641b35dc5c41ad2d34f9bec",
    "pygments-2.21.0-py3-none-any.whl": "2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9",
    "pytest-9.0.3-py3-none-any.whl": "2c5efc453d45394fdd706ade797c0a81091eccd1d6e4bccfcd476e2b8e0ab5d9",
}
LIMITS = ("--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
          "--security-opt=no-new-privileges", "--user=65534:65534", "--pids-limit=32",
          "--memory=384m", "--memory-swap=384m", "--cpus=1", "--ulimit=nofile=256:256",
          "--tmpfs=/work:rw,noexec,nosuid,nodev,size=48m,mode=1777", "--log-driver=none")


def _cache():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "AgentKit" / "pytest-v1"


def _command():
    if os.name == "nt":
        return ["wsl.exe", "-d", "Ubuntu", "--exec", "/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
    return ["docker", "--host", "unix:///var/run/docker.sock"]


def _docker(args, *, payload=None, timeout=30):
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "HOME", "LANG", "LOCALAPPDATA"}}
    try:
        return subprocess.run([*_command(), *args], input=payload or b"", env=env, timeout=timeout,
                              capture_output=True, check=False)
    except OSError as exc:
        raise Fehler("Lokale Docker-Laufzeit fehlt. Unter Windows ist WSL 2 mit Ubuntu erforderlich.") from exc


def _wheels():
    wheels = {}
    for filename, digest in PINS.items():
        path = _cache() / filename
        if not path.is_file() or path.stat().st_size > 4_000_000:
            raise Fehler("Testpakete fehlen. Bitte python -m agentkit sandbox ausführen.")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != digest:
            raise Fehler("Prüfsumme eines Testpakets stimmt nicht. Bitte python -m agentkit sandbox ausführen.")
        wheels[filename] = base64.b64encode(content).decode("ascii")
    return wheels


def prepare():
    """Only setup needs a network. Neither build nor execution receives the user's project."""
    if _docker(["image", "inspect", IMAGE]).returncode:
        if _docker(["pull", IMAGE], timeout=240).returncode:
            raise Fehler("Docker-Image nicht verfügbar. Lokalen Docker-Dienst und Netzwerk prüfen.")
    cache = _cache()
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        lock = Path(tmp) / "requirements.txt"
        rows = [f"{n.split('-')[0]}=={n.split('-')[1]} --hash=sha256:{digest}" for n, digest in PINS.items()]
        lock.write_text("\n".join(rows), encoding="ascii")
        download = subprocess.run([sys.executable, "-I", "-m", "pip", "download", "--disable-pip-version-check",
                                   "--dest", tmp, "--only-binary=:all:", "--no-deps", "--require-hashes",
                                   "-r", str(lock)], timeout=180, capture_output=True, check=False)
        if download.returncode:
            raise Fehler("Die festgelegten pytest-Pakete konnten nicht verifiziert werden.")
        for name in PINS:
            (Path(tmp) / name).replace(cache / name)
    check()


@dataclass(frozen=True)
class TestResult:
    rc: int
    text: str
    passed: int = 0
    failed: int = 0
    assertions: int = 0
    inventory: str = ""

    def __iter__(self):
        yield self.rc
        yield self.text


def check():
    result = run({"test_probe.py": b"import os\ndef test_user(): assert os.getuid() == 65534\n"}, "test_probe.py")
    if result.rc or result.passed != 1:
        raise Fehler("Container-Selbsttest fehlgeschlagen.")


def run(files: dict[str, bytes], target: str) -> TestResult:
    if not re.fullmatch(r"[\w-]+(?:/[\w-]+)*(?:\.py)?", target) or not all(
            re.fullmatch(r"[\w-]+(?:/[\w-]+)*\.py", path) for path in files):
        raise Fehler("Ungültiger Testpfad.")
    if not files or len(files) > 500 or sum(map(len, files.values())) > 5_000_000:
        raise Fehler("Ungültige Größe des Testprojekts.")
    request = {"files": {p: base64.b64encode(b).decode("ascii") for p, b in files.items()},
               "wheels": _wheels(), "target": target}
    runner = Path(__file__).with_name("_sandbox_runner.py").read_text(encoding="utf-8")
    name = "agentkit-test-" + uuid4().hex
    try:
        result = _docker(["run", "--name", name, "--rm", "-i", *LIMITS, IMAGE, "python", "-I", "-B", "-c", runner],
                         payload=json.dumps(request).encode("ascii"), timeout=100)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        _docker(["rm", "-f", name], timeout=15)
        raise
    if result.returncode:
        raise Fehler(f"Containerprüfung abgebrochen (Code {result.returncode}). Bitte python -m agentkit sandbox prüfen.")
    try:
        report = json.loads(result.stdout)
        if type(report["rc"]) is not int or report["rc"] not in (0, 1, 2) or not isinstance(report["text"], str):
            raise ValueError
        text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", report["text"])
        rc = report["rc"]
        if rc == 2:
            return TestResult(rc, text[-3000:])
        stats = report["stats"]
        passed, failed, assertions = (stats[key] for key in ("passed", "failed", "assertions"))
        if (not all(type(n) is int and n >= 0 for n in (passed, failed, assertions))
                or not passed + failed or bool(rc) != bool(failed) or assertions > failed
                or not re.fullmatch(r"[a-f0-9]{64}", stats["inventory"])):
            raise ValueError
        return TestResult(rc, text[-3000:], passed, failed, assertions, stats["inventory"])
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise Fehler("Ungültiger Containerbericht. Keine Freigabe.") from exc
