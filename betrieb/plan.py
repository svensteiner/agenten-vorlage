"""Per-user Windows task. Only register from an explicit confirmation in the installed application."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime

from agentkit.mcp import bounded_read, inside
from . import pruefung


def aufgabe(root, executable, zeit):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", zeit):
        raise ValueError("Bitte eine Uhrzeit wie 08:15 eingeben.")
    if any(c in str(root) + str(executable) for c in ('"', '%', '\r', '\n')):
        raise ValueError("Pfad mit ungeeigneten Zeichen. Ordner prüfen.")
    name = "AgentKit-Tagespruefung-" + hashlib.sha256(str(root).casefold().encode()).hexdigest()[:16]
    command = subprocess.list2cmdline([str(executable), "--tageslauf", str(root)])
    if len(command) > 250:
        raise ValueError("Bitte kürzere Ordnernamen für den Tageslauf wählen.")
    return ["/Create", "/SC", "DAILY", "/TN", name, "/TR", command, "/ST", zeit, "/IT"]


def einplanen(root, zeit):
    pruefung.profil(root)
    if os.name != "nt" or not getattr(sys, "frozen", False):
        raise ValueError("Die automatische Planung setzt die Windows-Ausgabe voraus.")
    args = aufgabe(root, Path(sys.executable), zeit)
    exe = Path(os.environ["SystemRoot"]) / "System32" / "schtasks.exe"
    result = subprocess.run([str(exe), *args], stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError("Aufgabe existiert bereits oder konnte nicht angelegt werden. Windows-Aufgabenplanung prüfen.")
    return args[4]


def diagnose(root, ok):
    """Health text deliberately contains no names, paths, exception messages or amounts."""
    target = inside(root, root / "AgentKit-Laufstatus.txt")
    if target.exists() and not bounded_read(target, 1024).startswith(b"AgentKit / "):
        raise ValueError("Fremde Datei im Pfad für den Laufstatus. Bitte prüfen.")
    content = (datetime.now().isoformat(timespec="seconds") + "\n"
               + ("OK · Tagesliste geprüft." if ok else "STOPP · Keine aktuelle Freigabe. Arbeitsplatz öffnen.")
               + "\nKein Versand.\n")
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_text("AgentKit / " + content, encoding="utf-8")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def tageslauf(root):
    pruefung.ordner(root, pruefe_stopp=False)
    if not inside(root, root / pruefung.PROFILE).is_file():
        raise ValueError("Keine Einrichtung in diesem Ordner. Bitte den Betriebsordner wählen.")
    try:
        result = pruefung.lauf(root)
    except Exception:
        diagnose(root, False)
        raise
    diagnose(root, True)
    return result
