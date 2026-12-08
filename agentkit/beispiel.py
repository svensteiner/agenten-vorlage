"""Try a specialist in a minute: copy the inputs of one of its eval cases into a fresh folder.

The eval cases already hold realistic documents. ``anlegen`` copies the input files of one case
(never ``eval.yaml``, the calibration examples or rubric references) into a new folder below the
user's documents, writes ``LIESMICH.txt`` with the case's task and never overwrites anything.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import pruefung, spezialisten
from .mcp import Fehler

LIESMICH = "LIESMICH.txt"
BEISPIELORDNER = "AgentKit-Beispiele"
DOKUMENTE = ("Dokumente", "Documents")  # Windows keeps "Documents" on disk even in German
# Where Windows keeps the real documents folder, also when OneDrive or a policy redirects it.
SHELL_FOLDERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
DOKUMENTE_WERT = "Personal"  # REG_EXPAND_SZ, e.g. %USERPROFILE%\OneDrive\Dokumente
PLATZHALTER = "{ordner}"
MAX_NUMMER = 1000  # "-2" … "-999" before giving up


def _windows_dokumente() -> Path | None:
    """The documents folder Explorer shows (OneDrive included); None off Windows or when unusable."""
    try:
        import winreg
    except ImportError:  # not Windows
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SHELL_FOLDERS) as key:
            value, _ = winreg.QueryValueEx(key, DOKUMENTE_WERT)
    except OSError:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    folder = Path(os.path.expandvars(value.strip()))
    return folder if folder.is_absolute() and folder.is_dir() else None


def dokumente() -> Path:
    """The user's documents folder: Windows' own, else an existing one of DOKUMENTE, else ``~/Dokumente``."""
    found = _windows_dokumente()
    if found is not None:
        return found
    home = Path.home()
    return next((home / name for name in DOKUMENTE if (home / name).is_dir()), home / DOKUMENTE[0])


def _auftrag(spec: dict, ordner: str) -> str:
    return " ".join(spec["auftrag"].replace(PLATZHALTER, ordner).split())


def _ausgelassen(spec: dict) -> set[str]:
    references = {item["referenz"] for item in spec["erwartet"] if item.get("referenz")}
    return {"eval.yaml", *pruefung.BEISPIELE, *references}


def _eingaben(case: Path, spec: dict) -> list[Path]:
    """Input files of a case, relative to it; a link out of the case folder is an error."""
    root, skip = case.resolve(), _ausgelassen(spec)
    files = []
    for path in sorted(case.rglob("*")):
        relative = path.relative_to(case)
        if skip.intersection(relative.parts) or path.is_dir():  # same names lauf hides, at any depth
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise Fehler(f"{path}: liegt außerhalb des Beispielordners und wird nicht kopiert.")
        files.append(relative)
    return files


def _fall(spezialist: str, name: str | None) -> tuple[Path, dict]:
    """The chosen case, or the first one that has input files (else the first one at all)."""
    cases = pruefung.faelle(spezialist)
    if not cases:
        raise Fehler(f"Für {spezialist} gibt es noch kein Beispiel.")
    if name is not None:
        match = [c for c in cases if c.name == name]
        if not match:
            raise Fehler(f"Beispiel {name!r} gibt es nicht. Vorhanden: {', '.join(c.name for c in cases)}")
        return match[0], pruefung.fall(match[0])
    loaded = [(case, pruefung.fall(case)) for case in cases]
    return next(((c, s) for c, s in loaded if _eingaben(c, s)), loaded[0])


def uebersicht() -> list[dict]:
    """Every specialist with its name, one sentence and the task of its example."""
    entries = []
    for ident in spezialisten.ids():
        meta = spezialisten.manifest(ident)
        auftrag = _auftrag(_fall(ident, None)[1], "(Ordner)") if pruefung.faelle(ident) else None
        entries.append({"id": ident, "name": meta["name"], "satz": meta.get("tagline", ""), "auftrag": auftrag})
    return entries


def _frei(base: Path) -> Path:
    """``base`` or, when it exists, the first free ``base-2``, ``base-3`` …"""
    for number in range(1, MAX_NUMMER):
        candidate = base if number == 1 else base.with_name(f"{base.name}-{number}")
        if not candidate.exists():
            return candidate
    raise Fehler(f"{base}: zu viele Beispielordner, bitte alte löschen oder --ziel angeben.")


def _zielordner(spezialist: str, ziel: Path | None) -> Path:
    base = (ziel if ziel is not None else dokumente() / BEISPIELORDNER / spezialist).expanduser().resolve()
    if base.is_relative_to(spezialisten.PACKAGE.resolve()):
        raise Fehler(f"{base}: bitte einen Ordner außerhalb von AgentKit wählen.")
    return _frei(base)


def schritte(name: str, letzter: str) -> list[str]:
    """The three steps in OpenWorker; ``letzter`` says where the task comes from."""
    return [f"  1. OpenWorker öffnen und links unter Coworker „{name}“ wählen.",
            "  2. Diesen Ordner öffnen.", f"  3. {letzter}"]


def _liesmich(name: str, auftrag: str, files: list[Path]) -> str:
    listing = [f"  - {f.as_posix()}" for f in files] or ["  (keine, der Auftrag reicht)"]
    lines = [f"Beispiel für den Spezialisten {name}", "",
             "Diese Unterlagen sind erfunden und dienen nur zum Ausprobieren:", *listing, "",
             "So geht es:", *schritte(name, "Den folgenden Auftrag einfügen und abschicken."), "",
             "Auftrag:", auftrag]
    return "\n".join(lines) + "\n"


def _kopieren(case: Path, files: list[Path], folder: Path, liesmich: str) -> None:
    try:
        folder.mkdir(parents=True)
        for relative in files:
            (folder / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(case / relative, folder / relative)
        (folder / LIESMICH).write_text(liesmich, encoding="utf-8-sig")
    except OSError as exc:
        raise Fehler(f"{folder}: Beispielordner konnte nicht angelegt werden ({exc.strerror or exc}).") from exc


def anlegen(spezialist: str, fall: str | None = None, ziel: Path | None = None) -> dict:
    """Copy the inputs of a case into a new folder; returns folder, files, task and names."""
    meta = spezialisten.manifest(spezialist)
    case, spec = _fall(spezialist, fall)
    files = [f for f in _eingaben(case, spec) if f != Path(LIESMICH)]  # our own file wins
    folder = _zielordner(spezialist, ziel)
    auftrag = _auftrag(spec, str(folder))
    _kopieren(case, files, folder, _liesmich(meta["name"], auftrag, files))
    return {"ordner": folder, "dateien": files, "auftrag": auftrag, "name": meta["name"], "fall": case.name}
