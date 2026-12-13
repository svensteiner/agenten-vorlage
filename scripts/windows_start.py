"""Standalone ZIP launcher. Uses only Python's standard library until the wheel is installed."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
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


def workspaces(args):
    """Find explicit data directories before handing any key to the installed CLI."""
    for name in ("AGENTKIT_LAUFORDNER", "AGENTKIT_ROOT"):
        if os.environ.get(name):
            yield Path(os.environ[name])
    if not args or args[0] not in ("code", "lauf"):
        return
    parser = argparse.ArgumentParser(add_help=False, exit_on_error=False)
    for name in ("--auftrag", "--modell"):
        parser.add_argument(name)
    if args[0] == "code":
        for name in ("--dateien", "--tests", "--runden"):
            parser.add_argument(name)
        parser.add_argument("ordner", nargs="?")
    else:
        parser.add_argument("spezialist", nargs="?")
        parser.add_argument("--ordner")
        parser.add_argument("--json", action="store_true")
    try:
        parsed, unknown = parser.parse_known_args(args[1:])
    except argparse.ArgumentError:
        raise ValueError("Arbeitsordner für die Schlüsselprüfung fehlt.") from None
    if unknown or not parsed.ordner:
        raise ValueError("Arbeitsordner für die Schlüsselprüfung fehlt. Bitte den Aufruf prüfen.")
    yield Path(parsed.ordner)


def read_key(keyfile, settings, args):
    path = Path(keyfile)
    message = "Geschützte lokale Schlüsseldatei außerhalb von Paket, Laufzeit und Arbeitsordnern angeben."
    if not path.is_absolute() or PureWindowsPath(keyfile).drive.startswith("\\\\"):
        raise ValueError(message)
    try:
        target = path.resolve(strict=True)
        if target.drive.startswith("\\\\") or path.is_symlink() or not target.is_file():
            raise ValueError(message)
        for folder in (ROOT, settings.parent, *workspaces(args)):
            if target.is_relative_to(folder.resolve()):
                raise ValueError(message)
        if target.stat().st_nlink != 1:
            raise ValueError(message)
        with target.open("rb") as stream:
            data = stream.read(1025)
        if len(data) > 1024:
            raise ValueError(message)
        key = data.decode("utf-8-sig").strip()
    except (OSError, RuntimeError, UnicodeError):
        raise ValueError(message) from None
    if not re.fullmatch(r"sk-ant-[a-zA-Z0-9_-]{20,}", key):
        raise ValueError("Ungültiges Format der Anthropic-Schlüsseldatei.")
    return key


def environment(settings: Path, keyfile: str | None, args=()):
    env = os.environ.copy()
    use_worker = not args or args[0] in ("selbsttest", "lauf", "code", "pruefen", "benchmark")
    if "benchmark" in args[:1] and any(k.split("=")[0] in ("--export", "--vergleich") for k in args):
        use_worker = False
    if "--verlauf" in args or "--kalibrieren" in args or "--help" in args or "-h" in args:
        use_worker = False
    if use_worker and settings.exists():
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
            path = Path(data["openworker"])
            if not path.is_absolute() or path.name.lower() != "openworker.exe" or not path.is_file():
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            raise ValueError("OpenWorker-Pfad ungültig. Mit installieren --openworker PFAD aktualisieren "
                             "oder mit installieren --openworker-vergessen zurücksetzen.") from None
        env["OPENWORKER_EXE"] = str(path)
    if keyfile:
        env["ANTHROPIC_API_KEY"] = read_key(keyfile, settings, args)
    return env


def one_wheel(folder, pattern):
    candidates = list(folder.glob(pattern))
    if len(candidates) != 1:
        raise ValueError("Das Windows-Paket ist unvollständig. Bitte in einen neuen Ordner entpacken.")
    return candidates[0]


def benchmark_model(args):
    return args[:1] == ["benchmark"] and any(arg.split("=", 1)[0] == "--modell" for arg in args[1:])


def run(args):
    if sys.platform != "win32" or not (11 <= sys.version_info.minor <= 14) or sys.maxsize < 2**32:
        raise ValueError("Der Windows-Starter benötigt CPython 3.11 bis 3.14 für Windows x64.")
    scripts = {"testdaten": "abnahme_testdaten.py", "testshop": "shop_demo.py", "benchmark": "benchmark_code.py"}
    scripts["stapel-erfassen"] = "bmd_stapel.py"
    if args in (["--help"], ["-h"]):
        print("AgentKit.cmd installieren [--openworker PFAD | --openworker-vergessen]\n"
              "AgentKit.cmd testdaten [--ziel NEUER_ORDNER]    Lokale Abnahme mit Testfirma\n"
              "AgentKit.cmd testshop NEUER_ORDNER             Beispiel für Python-Reparaturen\n"
              "AgentKit.cmd benchmark --help                  Lösungen vergleichen\n"
              "AgentKit.cmd pilot demo                        Vorgänge prüfen\n"
              "AgentKit.cmd stapel-erfassen --help            Parallele BMD-Erfassung\n"
              "AgentKit.cmd spezialisten                      Alle Rollen anzeigen\n"
              "AgentKit.cmd hilfe                             Weitere AgentKit-Befehle nach Installation")
        return 0
    if args == ["hilfe"]:
        args = ["--help"]
    keyfile = None
    if args[:1] == ["--schluesseldatei"]:
        if len(args) < 3 or (args[2] not in ("selbsttest", "pruefen", "lauf", "code")
                             and not benchmark_model(args[2:])):
            raise ValueError("Schlüsseldatei nur für Modellbefehle und selbsttest angeben.")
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
        reset = args[1:] == ["--openworker-vergessen"]
        if len(args) != 1 and not reset and not (len(args) == 3 and args[1] == "--openworker"):
            raise ValueError("Aufruf: AgentKit.cmd installieren [--openworker PFAD | --openworker-vergessen]")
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
        if reset:
            settings.unlink(missing_ok=True)
        else:
            remember(settings, args[2] if len(args) == 3 else None)
        print("Installation geprüft. Weiter mit AgentKit.cmd pilot demo oder AgentKit.cmd selbsttest.")
        return 0
    if not ready:
        raise ValueError("Bitte zuerst AgentKit.cmd installieren ausführen.")
    if args and args[0] in scripts:
        script = ROOT / "scripts" / scripts[args[0]]
        verify([script])
        env = environment(settings, keyfile, args)
        if not benchmark_model(args):
            for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
                env.pop(key, None)
        return subprocess.call([python, "-I", "-X", "utf8", script, *args[1:]], env=env)
    return subprocess.call([python, "-I", "-X", "utf8", "-m", "agentkit", *(args or ["selbsttest"])],
                           env=environment(settings, keyfile, args))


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
