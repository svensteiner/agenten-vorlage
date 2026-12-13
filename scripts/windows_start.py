"""Standalone ZIP launcher. Uses only Python's standard library until the wheel is installed."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import venv
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent


def verify(files):
    pins = {}
    for line in (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        if name in pins or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("Ungültige Prüfsummenliste.")
        pins[name] = digest
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        if path.resolve() != path or pins.get(name) != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"Paketdatei fehlt oder wurde verändert. Bitte ZIP erneut entpacken ({name}).")


def verify_installation(runtime, packages):
    site = runtime / "Lib" / "site-packages"
    for package in packages:
        with ZipFile(package) as wheel:
            for entry in wheel.infolist():
                if entry.is_dir() or ".dist-info/" in entry.filename:
                    continue
                path = site / entry.filename
                if (not path.resolve().is_relative_to(site) or not path.is_file()
                        or path.stat().st_size != entry.file_size or path.read_bytes() != wheel.read(entry)):
                    raise ValueError("Installierte Dateien weichen vom Paket ab. AgentKit.cmd installieren ausführen.")


def remember(settings: Path, executable: str | None):
    if executable is None:
        return
    path = Path(executable)
    if not path.is_absolute() or path.name.lower() != "openworker.exe" or not path.is_file():
        raise ValueError("Vollständigen Pfad zur vorhandenen openworker.exe angeben.")
    new = settings.with_suffix(".tmp")
    new.write_text(json.dumps({"openworker": str(path.resolve())}), encoding="utf-8")
    new.replace(settings)


def environment(settings: Path, keyfile: str | None):
    env = os.environ.copy()
    if settings.exists():
        data = json.loads(settings.read_text(encoding="utf-8"))
        path = Path(data["openworker"])
        if not path.is_absolute() or path.name.lower() != "openworker.exe" or not path.is_file():
            raise ValueError("OpenWorker wurde verschoben. Pfad mit installieren --openworker erneut setzen.")
        env["OPENWORKER_EXE"] = str(path)
    if keyfile:
        path = Path(keyfile)
        if not path.is_absolute() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError("Vollständigen Pfad zu einer lokalen Schlüsseldatei angeben.")
        try:
            key = path.read_text(encoding="utf-8-sig").strip()
        except UnicodeError:
            raise ValueError("Die Schlüsseldatei muss UTF-8-Text enthalten.") from None
        if not re.fullmatch(r"sk-ant-[a-zA-Z0-9_-]{20,}", key):
            raise ValueError("Ungültiges Format der Anthropic-Schlüsseldatei.")
        env["ANTHROPIC_API_KEY"] = key
    return env


def one_wheel(folder, pattern):
    candidates = list(folder.glob(pattern))
    if len(candidates) != 1:
        raise ValueError("Das Windows-Paket ist unvollständig. Bitte in einen neuen Ordner entpacken.")
    return candidates[0]


def run(args):
    if sys.platform != "win32" or not (11 <= sys.version_info.minor <= 14) or sys.maxsize < 2**32:
        raise ValueError("Der Windows-Starter benötigt CPython 3.11 bis 3.14 für Windows x64.")
    keyfile = None
    if args[:1] == ["--schluesseldatei"]:
        if len(args) < 3 or args[2] not in ("selbsttest", "pruefen", "lauf", "code"):
            raise ValueError("Schlüsseldatei nur für selbsttest, pruefen, lauf oder code angeben.")
        keyfile, args = args[1], args[2:]
    product = one_wheel(ROOT, "company_agentkit-*-py3-none-any.whl")
    wheels = ROOT / "wheels"
    tag = f"cp3{sys.version_info.minor}"
    packages = [product, one_wheel(wheels, "pypdf-*-py3-none-any.whl"),
                one_wheel(wheels, f"pyyaml-*-{tag}-{tag}-win_amd64.whl")]
    verify(packages)
    fingerprint = hashlib.sha256(b"".join(hashlib.sha256(p.read_bytes()).digest() for p in packages)).hexdigest()
    custom = os.environ.get("AGENTKIT_RUNTIME_DIR")
    base = Path(custom) if custom else Path(os.environ["LOCALAPPDATA"]) / "AgentKit" / "Runtime"
    if not base.is_absolute() or base.drive.startswith("\\\\"):
        raise ValueError("Für AGENTKIT_RUNTIME_DIR einen vollständigen lokalen Ordnerpfad verwenden.")
    runtime = base.resolve() / fingerprint[:20]
    python = runtime / "Scripts" / "python.exe"
    marker = runtime / "installed.sha256"
    settings = runtime / "runtime.json"
    ready = python.is_file() and marker.is_file() and marker.read_text(encoding="ascii") == fingerprint
    if ready:
        try:
            verify_installation(runtime, packages)
        except ValueError:
            if args[:1] != ["installieren"]:
                raise
            ready = False
    if args[:1] == ["installieren"]:
        if len(args) != 1 and not (len(args) == 3 and args[1] == "--openworker"):
            raise ValueError("Aufruf: AgentKit.cmd installieren [--openworker PFAD]")
        if not ready:
            marker.unlink(missing_ok=True)
            venv.EnvBuilder(with_pip=True).create(runtime)
            subprocess.run([python, "-I", "-m", "pip", "--isolated", "install", "--no-index",
                            "--force-reinstall", "--no-deps", "--disable-pip-version-check", "--no-cache-dir",
                            *packages], check=True)
            verify_installation(runtime, packages)
            subprocess.run([python, "-I", "-m", "pip", "--isolated", "check"], check=True)
            subprocess.run([python, "-I", "-m", "agentkit", "--version"], check=True)
            marker.write_text(fingerprint, encoding="ascii")
        remember(settings, args[2] if len(args) == 3 else None)
        print("Installation geprüft. Weiter mit AgentKit.cmd pilot demo oder AgentKit.cmd selbsttest.")
        return 0
    if not ready:
        raise ValueError("Bitte zuerst AgentKit.cmd installieren ausführen.")
    return subprocess.call([python, "-I", "-X", "utf8", "-m", "agentkit", *(args or ["selbsttest"])],
                           env=environment(settings, keyfile))


if __name__ == "__main__":
    try:
        sys.exit(run(sys.argv[1:]))
    except subprocess.CalledProcessError:
        print("Installation fehlgeschlagen. Bei WinError 206 einen kurzen privaten Ordner mit "
              "AGENTKIT_RUNTIME_DIR wählen. Siehe START.md.", file=sys.stderr)
        sys.exit(1)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(f"AgentKit konnte nicht starten. {exc}", file=sys.stderr)
        sys.exit(1)
