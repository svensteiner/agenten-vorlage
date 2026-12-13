"""Validate a proposed Python bug fix. Trusted code only. A copy is not an OS sandbox."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import pruefung, spezialisten
from .mcp import Fehler, inside


def _git(root, *args):
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=30, check=False)
    if done.returncode:
        raise Fehler(f"Git-Prüfung fehlgeschlagen ({args[0]}).")
    return done.stdout


def _path(name):
    if not re.fullmatch(r"[\w-]+(?:/[\w-]+)*(?:\.py)?", name) or Path(name).is_reserved():
        raise Fehler(f"Unzulässiger Projektpfad: {name!r}")
    return name


def _capture(root, paths):
    files = {}
    total = 0
    for name in paths:
        f = inside(root, root / name)
        total += f.stat().st_size
        if not f.is_file() or total > 5_000_000 or len(files) >= 500:
            raise Fehler("Nur kleine Python-Projekte bis 500 Dateien und 5 MB sind zugelassen.")
        files[name] = f.read_bytes()
    return files


def _snapshot(root):
    if _git(root, "rev-parse", "--show-prefix").strip() or _git(root, "status", "--porcelain", "-z"):
        raise Fehler("Bitte ein sauberes Git-Projekt am Projektstamm angeben.")
    paths = _git(root, "ls-files", "-z", "--", "*.py").decode("utf-8").split("\0")[:-1]
    if any(Path(p).stem.lower() in {"credentials", "secrets", "passwords", "private_key"} for p in paths):
        raise Fehler("Mögliche Zugangsdaten im Projekt. Bitte nur bereinigte Quelldateien verwenden.")
    return _capture(root, [_path(p) for p in paths])


def _write(root, files):
    root.mkdir(exist_ok=True)
    for name, data in files.items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def _tree(root):
    paths = []
    for folder, dirs, names in os.walk(root, onerror=_abort):
        for name in dirs + names:
            inside(root, Path(folder) / name)
        paths.extend((Path(folder) / n).relative_to(root).as_posix() for n in names)
    return _capture(root, paths)


def _abort(exc):
    raise exc


def _test(files, target):
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "HOME", "LANG"}}
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        _write(folder, files)
        done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                               "--tb=short", "--", target], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90, check=False)
        if _tree(folder) != files:
            raise Fehler("Test hat Dateien verändert.")
        return done.returncode, done.stdout.decode("utf-8", "replace")[-3000:]


def _patch(old, new):
    # Let Git format paths, new files, line endings and missing final newlines.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        _write(folder, old)
        _git(folder, "init", "--quiet")
        _git(folder, "add", "-f", ".")
        _write(folder, new)
        _git(folder, "add", "-N", "-f", "--", *sorted(new.keys() - old.keys()))
        return _git(folder, "diff", "--no-ext-diff", "--no-color", "--no-textconv", "--")


def _check(old, new, allowed, test, tests, log):
    if old.keys() - new.keys() or any(old.get(k) != v and k not in allowed for k, v in new.items()):
        raise Fehler("Änderung außerhalb der Freigabe oder Datei gelöscht.")
    if test not in new or not any(old[k] != new[k] for k in old):
        return "Es fehlen Implementierung oder neuer Regressionstest."
    for name in allowed:
        try:
            compile(new[name], name, "exec")
        except (ValueError, SyntaxError) as exc:
            return f"Python-Syntax: {exc}"
    red, log["vorher"] = _test({**old, test: new[test]}, test)
    if red != 1 or "AssertionError" not in log["vorher"] and "assert " not in log["vorher"]:
        return "Der neue Test muss am alten Code mit einer Assertion scheitern.\n" + log["vorher"]
    fixed, log["regression"] = _test(new, test)
    if fixed or " passed" not in log["regression"] or " skipped" in log["regression"]:
        return "Der neue Test muss am neuen Code bestehen.\n" + log["regression"]
    green, log["nachher"] = _test(new, tests)
    if green != 0 or " passed" not in log["nachher"] or " skipped" in log["nachher"]:
        return "Tests nach Änderung fehlgeschlagen.\n" + log["nachher"]
    return ""


def vorschlag(repo: Path, auftrag: str, dateien: str, tests: str, modell: str, runden: int = 3) -> dict:
    if not 1 <= runden <= 5 or not auftrag.strip() or not re.fullmatch(r"(anthropic|openai|ollama):[\w.:-]+", modell):
        raise Fehler("Auftrag, Runden oder Modell ungültig.")
    root = repo.resolve(strict=True)
    old = _snapshot(root)
    tests = _path(tests)
    allowed = {_path(n.strip()) for n in dateien.split(",")}
    fresh = allowed - old.keys()
    if len(fresh) != 1 or len(allowed) < 2:
        raise Fehler("Eine neue Testdatei und mindestens ein vorhandenes Modul freigeben.")
    test = fresh.pop()
    if not test.startswith(tests + "/") or not Path(test).match("test_*.py") or inside(root, root / test).exists():
        raise Fehler("Die neue test_*.py muss im Testordner liegen und frei sein.")
    for name in allowed - {test}:
        if name.startswith(tests + "/") or Path(name).match("test_*.py") or name.endswith(("_test.py", "conftest.py")):
            raise Fehler("Bestehende Tests sind geschützt.")
    out = pruefung._new_folder(spezialisten.state_dir() / "agentkit-code", "patch")
    report = out / "bericht.json"
    baseline, text = _test(old, tests)
    if baseline or " passed" not in text or " skipped" in text:
        raise Fehler("Bestehende Tests müssen vor dem Auftrag bestehen.\n" + text)
    info = {"modell": modell, "basis": text, "runden": []}
    workspace = out / "kopie"
    _write(workspace, old)
    feedback = ""
    for i in range(1, runden + 1):
        prompt = (f"{auftrag}\nNur diese Dateien ändern: {', '.join(sorted(allowed))}. "
                  f"Erstelle {test} mit pytest und assert. Bestehende Tests in {tests} sind geschützt. "
                  "Die Tests startet AgentKit separat.\n" + feedback)
        run = pruefung.ausfuehren("coding-agent", workspace, prompt, out / f"lauf-{i}", modell=modell)
        if run.get("outcome") != "completed" or run.get("tool_calls_denied"):
            raise Fehler(f"OpenWorker hat den Auftrag nicht abgeschlossen. Protokoll: {out}")
        new = _tree(workspace)
        # Windows PowerShell can create this cache in an isolated runtime's cwd.
        # It is never a tracked Python input. Discard it before tests and patch generation.
        if os.name == "nt":
            new.pop("Microsoft/Windows/PowerShell/ModuleAnalysisCache", None)
        log = {"runde": i, "kosten_usd": run.get("kosten_usd")}
        feedback = _check(old, new, allowed, test, tests, log)
        log["befund"] = feedback
        info["runden"].append(log)
        report.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        if not feedback:
            diff = _patch(old, new)
            if not diff or _snapshot(root) != old:
                raise Fehler("Kein Patch oder Projekt zwischenzeitlich verändert.")
            patch = out / "vorschlag.patch"
            draft = out / "entwurf.diff"
            draft.write_bytes(diff)
            _git(root, "apply", "--check", str(draft))
            draft.rename(patch)
            return {"patch": patch, "bericht": report, "runden": i}
    raise Fehler(f"Keine geprüfte Lösung nach {runden} Runden. Prüfbericht: {report}")
