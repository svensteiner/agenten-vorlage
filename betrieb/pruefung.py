"""Bind a single export layout and refuse obsolete or inconsistent decisions."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from agentkit.mcp import bounded_read, inside
from agentkit.risiko.forderungen import pruefen
from . import importer, verlauf

PROFILE = "Arbeitsplatz.json"
CAP = 2_000_000


def ordner(root: Path, *, pruefe_stopp=True) -> Path:
    if not root.is_absolute() or root == root.parent or ".." in root.parts or str(root).startswith("\\\\"):
        raise ValueError("Eigenen absoluten, lokalen Betriebsordner wählen.")
    for item in (root, *root.parents):
        if item.is_symlink() or getattr(item.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Keine verknüpften Ordner verwenden.")
    if not root.is_dir():
        raise ValueError("Betriebsordner fehlt.")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(root.anchor) != 3:
            raise ValueError("Bitte einen lokalen Ordner auf einer Festplatte wählen.")
    scope = os.environ.get("AGENTKIT_ROOT")
    if scope and root.resolve() != Path(scope).resolve():
        raise ValueError("Dieser Ordner ist nicht freigegeben.")
    if pruefe_stopp and inside(root, root / "STOP").exists():
        raise ValueError("STOP ist aktiv. Vor dem Neustart intern abklären.")
    return root


def export(root, name):
    ordner(root)
    if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.lower() != ".csv":
        raise ValueError("Eine CSV direkt im Betriebsordner wählen.")
    source = inside(root, root / name)
    try:
        info = source.stat()
    except FileNotFoundError:
        raise ValueError("CSV fehlt. Bitte den heutigen Export bereitstellen.") from None
    if datetime.fromtimestamp(info.st_mtime).date() != date.today():
        raise ValueError("Der heutige Export fehlt. Dateidatum und Quelle prüfen.")
    data = bounded_read(source, CAP)
    after = inside(root, source).stat()
    if not os.path.samestat(info, after) or info.st_size != after.st_size or info.st_mtime_ns != after.st_mtime_ns:
        raise ValueError("Datei wird gerade geändert. Export abschließen und neu prüfen.")
    return data


def profil(root):
    ordner(root)
    settings = json.loads(bounded_read(inside(root, root / PROFILE), 64000).decode("utf-8"))
    if not isinstance(settings, dict) or settings.get("ordner") != str(root) or not isinstance(settings.get("profil"), dict):
        raise ValueError("Der Arbeitsplatz gehört nicht zu diesem Ordner. Einrichtung kontrollieren.")
    return settings


def vorschau(root, name, layout):
    data = export(root, name)
    text = importer.normalisieren(data, layout)
    report = pruefen(text, date.today().isoformat())
    # Independent cent check before a case can be reviewed.
    values = [(Decimal(x["offen"]), x["aktion"] == "nachfassen") for x in report["posten"]]
    if (len(values) != report["anzahl"]
            or sum(v for v, _ in values) != Decimal(report["offen"])
            or sum(v for v, follow in values if follow) != Decimal(report["nachfassen"])
            or any(bool(x["entwurf"]) != (x["aktion"] == "nachfassen") for x in report["posten"])):
        raise ValueError("Kontrollsumme oder Entwurf passt nicht zur Liste. Lauf gesperrt.")
    return report, hashlib.sha256(data).hexdigest()


def einrichten(root, name, layout, erwartet):
    report, digest = vorschau(root, name, layout)
    if digest != erwartet:
        raise ValueError("Export seit der Vorschau geändert. Bitte nochmals prüfen.")
    target = inside(root, root / PROFILE)
    settings = {"ordner": str(root), "datei": name, "profil": layout}
    if target.exists():
        pending = profil(root)
        if not pending.get("einrichtung") or any(pending.get(k) != v for k, v in settings.items()):
            raise ValueError("Profil bereits vorhanden. Arbeitsplatz öffnen oder ursprüngliches Profil verwenden.")
    elif (root / verlauf.DATEINAME).exists():
        raise ValueError("Verlauf ohne Profil. Sicherung kontrollieren.")
    else:
        pending = {**settings, "einrichtung": digest}
        _profil_schreiben(root, target, pending, neu=True)
    # A failed first write leaves a recoverable, unapproved profile. Never create an
    # empty history from an already active workspace that lost its database.
    if vorschau(root, name, layout) != (report, digest):
        raise ValueError("Export seit der Vorschau geändert. Erneut prüfen.")
    result = verlauf.speichern(root, report, digest)
    if profil(root) != pending or vorschau(root, name, layout) != (report, digest):
        raise ValueError("Stand während der Einrichtung geändert. Vorschau wiederholen.")
    _profil_schreiben(root, target, settings, neu=False)
    return pruefstand(root, result)


def _profil_schreiben(root, target, settings, *, neu):
    content = json.dumps(settings, ensure_ascii=False).encode()
    if len(content) > 64000:
        raise ValueError("Profil zu groß. Spaltenzahl reduzieren.")
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_bytes(content)
        ordner(root)
        if neu:
            os.link(temp, target)
        else:
            temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def _aktuell(root):
    settings = profil(root)
    if settings.get("einrichtung"):
        raise ValueError("Ersteinrichtung unvollständig. Neuen CSV-Export einrichten wählen und erneut bestätigen.")
    report, digest = vorschau(root, settings["datei"], settings["profil"])
    if profil(root) != settings or hashlib.sha256(export(root, settings["datei"])).hexdigest() != digest:
        raise ValueError("Daten oder Zuordnung während der Prüfung geändert. Erneut prüfen.")
    return report, digest


def lauf(root):
    report, digest = _aktuell(root)
    if verlauf.lesen(root) is None:
        raise ValueError("Der gespeicherte Verlauf fehlt. Vor dem Neustart die Sicherung prüfen.")
    result = verlauf.speichern(root, report, digest)
    return pruefstand(root, result)


def pruefstand(root, angezeigt):
    """Match both the source data and the persisted report; never trust a stored draft alone."""
    report, digest = _aktuell(root)
    current = verlauf.lesen(root)
    if not current or digest != current["digest"] or digest != angezeigt["digest"]:
        raise ValueError("Der Export hat sich geändert. Liste aktualisieren.")
    for obj in [current, angezeigt]:
        if (any(report[k] != obj[k] for k in ("offen", "nachfassen", "stichtag", "anzahl"))
                or len(obj["posten"]) != report["anzahl"]
                or any(any(item[k] != v for k, v in expected.items())
                       for item, expected in zip(obj["posten"], report["posten"]))):
            raise ValueError("Abweichende Tagesliste. Daten neu prüfen.")
    return current


def bearbeiten(root, angezeigt, beleg, status):
    if status not in {"offen", "geprueft", "zurueck"}:
        raise ValueError("Unbekannter Prüfstatus.")
    current = pruefstand(root, angezeigt)
    row = next((x for x in current["posten"] if x["beleg"] == beleg), None)
    if not row or (status == "geprueft" and not row["entwurf"]):
        raise ValueError("Für diesen Posten ist kein Entwurf vorgesehen.")
    previous = next(x["status"] for x in angezeigt["posten"] if x["beleg"] == beleg)
    verlauf.entscheiden(root, current["digest"], beleg, status, stichtag=current["stichtag"], erwartet=previous)
    return pruefstand(root, current)


def entwurf(root, angezeigt, beleg):
    current = pruefstand(root, angezeigt)
    for row in current["posten"]:
        if row["beleg"] == beleg and row["status"] == "geprueft" and row["aktion"] == "nachfassen":
            return row["entwurf"]
    raise ValueError("Bitte zuerst den Zahlungseingang prüfen und den Entwurf bestätigen.")

def abschliessen(root, angezeigt, kunde, beleg):
    current = pruefstand(root, angezeigt)
    verlauf.klaeren(root, current["digest"], kunde, beleg, stichtag=current["stichtag"])
    return pruefstand(root, current)
