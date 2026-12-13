"""Local review history for one operator-controlled receivables folder. No posting or sending."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

from agentkit.mcp import inside

DATEINAME = "forderungen.sqlite3"
_ACTIONS = {"nachfassen": "Nachfassen", "klaeren": "Klären", "zusage": "Zusage abwarten", "warten": "Warten"}
_STATES = ("offen", "geprueft", "zurueck")
# Active rows have their zero-based report position. NULL marks an unconfirmed
# absence. A reconciled absence is hidden until the same customer and invoice recur.
_GEKLAERT = -1
_MISSING = "Fehlt im Export. Zahlungseingang unbestätigt, bitte abgleichen."
_SCHEMA = (
    "CREATE TABLE mandant (id INTEGER PRIMARY KEY CHECK(id=1), ordner TEXT NOT NULL)",
    "CREATE TABLE lauf (id INTEGER PRIMARY KEY, tag TEXT NOT NULL, digest TEXT NOT NULL, "
    "kopf TEXT NOT NULL, pruefsumme TEXT NOT NULL, UNIQUE(tag, digest))",
    "CREATE TABLE bestand (schluessel TEXT PRIMARY KEY, platz INTEGER, daten TEXT NOT NULL)",
    "CREATE TABLE chronik (schluessel TEXT NOT NULL, von INTEGER REFERENCES lauf, bis INTEGER REFERENCES lauf, "
    "art TEXT NOT NULL, notiz TEXT NOT NULL, PRIMARY KEY(schluessel, von))",
    "CREATE TABLE pruefung (lauf INTEGER REFERENCES lauf, schluessel TEXT NOT NULL, "
    "status TEXT NOT NULL CHECK(status IN ('offen','geprueft','zurueck')), PRIMARY KEY(lauf, schluessel))",
)


def _paths(root: Path, schreiben: bool):
    if not root.is_absolute() or root.parent == root or root.drive.startswith("\\\\"):
        raise ValueError("Eigener lokaler Mandantenordner erforderlich.")
    db = inside(root, root / DATEINAME)
    for suffix in ("-journal", "-wal", "-shm"):
        inside(root, root / (DATEINAME + suffix))
    if schreiben and inside(root, root / "STOP").exists():
        raise ValueError("STOP ist gesetzt. Änderung ausgesetzt.")
    return db


@contextmanager
def _transaction(root, *, schreiben=False, neu=False):
    try:
        path = _paths(root, schreiben)
        if not neu and not path.exists():
            yield None
            return
        mode = "rwc" if neu else "rw"
        with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                db.execute("BEGIN IMMEDIATE" if schreiben else "BEGIN")
                folder = os.path.normcase(str(root.resolve(strict=True)))
                if neu and not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                    for statement in _SCHEMA:
                        db.execute(statement)
                    db.execute("INSERT INTO mandant VALUES (1, ?)", (folder,))
                scope = db.execute("SELECT ordner FROM mandant WHERE id=1").fetchone()
                if not scope or scope[0] != folder:
                    raise ValueError("Datenbank gehört nicht zu diesem Mandantenordner.")
                yield db
                _paths(root, schreiben)
    except (sqlite3.Error, OSError) as exc:
        raise ValueError("Verlauf nicht verfügbar. Ordner, Speicherplatz und Datenbank prüfen.") from exc
    except (KeyError, TypeError, RecursionError) as exc:
        raise ValueError("Beschädigter Verlauf. Gesicherten Stand prüfen.") from exc


def _json(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _checksum(report):
    return hashlib.sha256(_json(report).encode("utf-8")).hexdigest()


def _id(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("Kunde und Beleg sind erforderlich.")
    return unicodedata.normalize("NFC", value.strip()).upper()


def _key(row):
    return _json([_id(row["kunde"]), _id(row["beleg"])])


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-fA-F]{64}", value):
        raise ValueError("Ungültige SHA-256-Prüfsumme.")
    return value.lower()


def _date(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("Ungültiges Datum.")
    return day.strftime("%d.%m.") + str(day.year).zfill(4)


def _validate(report):
    try:
        if set(report) != {"stichtag", "anzahl", "offen", "nachfassen", "posten"}:
            raise ValueError("Vollständigen Originalbericht übergeben.")
        _date(report["stichtag"])
        entries = report["posten"]
        if (not isinstance(entries, list) or type(report["anzahl"]) is not int
                or len(entries) != report["anzahl"] or len(entries) > 5000):
            raise ValueError("Ungültige Postenzahl.")
        ids = set()
        total = follow = 0
        for row in entries:
            if set(row) != {"kunde", "beleg", "offen", "faellig", "zusage", "aktion", "grund", "entwurf"}:
                raise ValueError("Ungültige Postenfelder.")
            _key(row)
            nr = _id(row["beleg"])
            if nr in ids:
                raise ValueError("Doppelte Belegnummer.")
            ids.add(nr)
            _date(row["faellig"])
            if row["zusage"] is not None:
                _date(row["zusage"])
            if (not isinstance(row["grund"], str) or not row["grund"] or row["aktion"] not in _ACTIONS
                    or not re.fullmatch(r"[0-9]{1,12}\.[0-9]{2}", row["offen"])):
                raise ValueError("Ungültiger Posten.")
            cents = int(row["offen"].replace(".", ""))
            if not cents:
                raise ValueError("Nur offene Beträge in der Tagesliste zulässig.")
            total += cents
            if row["aktion"] == "nachfassen":
                if not isinstance(row["entwurf"], str) or not row["entwurf"].strip():
                    raise ValueError("Entwurf fehlt.")
                follow += cents
            elif row["entwurf"] is not None:
                raise ValueError("Unzulässiger Entwurf.")
        for field, amount in (("offen", total), ("nachfassen", follow)):
            if report[field] != f"{amount // 100}.{amount % 100:02d}":
                raise ValueError("Summen stimmen nicht mit den Posten überein.")
    except (TypeError, KeyError) as exc:
        raise ValueError("Ungültiger Tagesbericht.") from exc


def _latest(db):
    return db.execute("SELECT * FROM lauf ORDER BY id DESC LIMIT 1").fetchone() if db else None


def _note(row):
    text = (row["offen"].replace(".", ",") + " EUR offen, fällig " + _date(row["faellig"])
            + ". " + _ACTIONS[row["aktion"]] + ". " + row["grund"])
    if row["zusage"]:
        text += " Zusage bis " + _date(row["zusage"]) + "."
    return text


def _append(db, run, entries):
    previous = {r["schluessel"]: r for r in db.execute("SELECT * FROM bestand")}
    for pos, row in enumerate(entries):
        key = _key(row)
        before = previous.pop(key, None)
        if before is None:
            event = "Neu"
        elif before["platz"] in (None, _GEKLAERT):
            event = "Wieder offen"
        else:
            old = json.loads(before["daten"])
            # Drafts contain the processing date and change even if the debt has not.
            fields = ("offen", "faellig", "zusage", "aktion", "grund")
            event = "Geändert" if any(old[k] != row[k] for k in fields) else "Unverändert"
        db.execute("INSERT INTO bestand VALUES (?, ?, ?) ON CONFLICT(schluessel) DO UPDATE SET "
                   "platz=excluded.platz, daten=excluded.daten", (key, pos, _json(row)))
        if event == "Unverändert":
            # Keep long runs of identical observations compact.
            updated = db.execute("UPDATE chronik SET bis=? WHERE schluessel=? AND art=? AND bis=?",
                                 (run, key, event, run - 1))
            if updated.rowcount:
                continue
        db.execute("INSERT INTO chronik VALUES (?, ?, ?, ?, ?)", (key, run, run, event, _note(row)))
    for key, before in previous.items():
        if before["platz"] in (None, _GEKLAERT):
            continue
        amount = json.loads(before["daten"])["offen"].replace(".", ",")
        db.execute("UPDATE bestand SET platz=NULL WHERE schluessel=?", (key,))
        db.execute("INSERT INTO chronik VALUES (?, ?, ?, ?, ?)",
                   (key, run, run, "Fehlt", f"Zuletzt {amount} EUR offen. Klären. {_MISSING}"))


def _view(db, current):
    if current is None:
        return None
    history = {}
    for key, start, end, kind, note in db.execute(
        "SELECT h.schluessel, a.tag, b.tag, h.art, h.notiz FROM chronik h "
        "JOIN lauf a ON a.id=h.von JOIN lauf b ON b.id=h.bis JOIN bestand x ON x.schluessel=h.schluessel "
        "WHERE x.platz IS NOT ? ORDER BY h.schluessel, h.von", (_GEKLAERT,)
    ):
        period = _date(start) if start == end else _date(start) + " bis " + _date(end)
        history.setdefault(key, []).append(f"{period} · {kind} · {note}")
    active, missing = [], []
    raw = json.loads(current["kopf"])
    raw["posten"] = []
    for key, pos, data, status in db.execute(
        "SELECT b.schluessel, b.platz, b.daten, p.status FROM bestand b "
        "LEFT JOIN pruefung p ON p.schluessel=b.schluessel AND p.lauf=? "
        "WHERE b.platz IS NOT ? ORDER BY b.platz IS NULL, b.platz, b.schluessel", (current["id"], _GEKLAERT)
    ):
        row = json.loads(data)
        if key != _key(row) or key not in history:
            raise ValueError("Unvollständiger Verlauf.")
        if pos is None:
            row.update(aktion="klaeren", grund=_MISSING, entwurf=None)
        else:
            raw["posten"].append(row)
        text = "\n".join(history[key]) + "\nKein Versand."
        group = missing if pos is None else active
        group.append({**row, "status": status or "offen", "verlauf": text})
    if _checksum(raw) != current["pruefsumme"]:
        raise ValueError("Die gespeicherte Tagesliste wurde verändert.")
    return {**raw, "posten": active, "entfallen": missing, "digest": current["digest"]}


def speichern(root: Path, report: dict, digest: str) -> dict:
    """An identical replay retains decisions. A new snapshot starts without decisions."""
    digest = _digest(digest)
    _validate(report)
    day = report["stichtag"]
    checksum = _checksum(report)
    header = _json({k: v for k, v in report.items() if k != "posten"})
    with _transaction(root, schreiben=True, neu=True) as db:
        latest = _latest(db)
        if latest:
            if day < latest["tag"]:
                raise ValueError("Veralteter Stichtag.")
            if day == latest["tag"] and digest == latest["digest"]:
                if checksum != latest["pruefsumme"]:
                    raise ValueError("Abweichender Bericht für denselben Datenstand.")
                return _view(db, latest)
            if db.execute("SELECT 1 FROM lauf WHERE tag=? AND digest=?", (day, digest)).fetchone():
                raise ValueError("Dieser Tagesstand wurde bereits abgelöst.")
            # Do not let an inconsistent prior balance silently become history.
            prior = json.loads(latest["kopf"])
            prior["posten"] = [json.loads(row[0]) for row in db.execute(
                "SELECT daten FROM bestand WHERE platz >= 0 ORDER BY platz")]
            if _checksum(prior) != latest["pruefsumme"]:
                raise ValueError("Die gespeicherte Tagesliste wurde verändert.")
        run = db.execute("INSERT INTO lauf(tag, digest, kopf, pruefsumme) VALUES (?, ?, ?, ?)",
                         (day, digest, header, checksum)).lastrowid
        _append(db, run, report["posten"])
        return _view(db, _latest(db))


def lesen(root: Path) -> dict | None:
    with _transaction(root) as db:
        return _view(db, _latest(db))


def klaeren(root: Path, digest: str, kunde: str, beleg: str, *, stichtag: str) -> None:
    """Acknowledge one missing pair after manual reconciliation. Never infer payment."""
    digest, key = _digest(digest), _json([_id(kunde), _id(beleg)])
    with _transaction(root, schreiben=True) as db:
        latest = _latest(db)
        if not latest or latest["digest"] != digest or stichtag != latest["tag"]:
            raise ValueError("Datenstand veraltet. Aktuelle Liste neu laden.")
        if not any(_key(row) == key for row in _view(db, latest)["entfallen"]):
            raise ValueError("Kein ungeklärter fehlender Posten für dieses Paar.")
        note = f"\n{_date(stichtag)} · Geklärt · Manuell abgeglichen. Keine Buchung."
        changed = db.execute(
            "UPDATE chronik SET notiz=notiz || ? WHERE schluessel=? AND art='Fehlt' "
            "AND von=(SELECT MAX(von) FROM chronik WHERE schluessel=?)", (note, key, key))
        if changed.rowcount != 1:
            raise ValueError("Fehlender Verlauf. Abgleich nicht gespeichert.")
        db.execute("UPDATE bestand SET platz=? WHERE schluessel=? AND platz IS NULL", (_GEKLAERT, key))


def entscheiden(root: Path, digest: str, beleg: str, status: str, *, stichtag: str | None = None,
                erwartet: str | None = None) -> None:
    """Scope the operator's review to one current snapshot. Never send or post."""
    digest, number = _digest(digest), _id(beleg)
    if status not in _STATES:
        raise ValueError("Unbekannter Prüfstatus.")
    with _transaction(root, schreiben=True) as db:
        latest = _latest(db)
        if not latest or latest["digest"] != digest or (stichtag is not None and stichtag != latest["tag"]):
            raise ValueError("Datenstand veraltet. Aktuelle Liste neu laden.")
        if stichtag is None and db.execute("SELECT 1 FROM lauf WHERE digest=? AND id<>?",
                                          (digest, latest["id"])).fetchone():
            raise ValueError("Bei wiederholtem Export den Stichtag angeben.")
        view = _view(db, latest)
        item = next((p for p in view["posten"] if _id(p["beleg"]) == number), None)
        if not item:
            raise ValueError("Beleg ist nicht in der aktuellen Liste offen.")
        if erwartet is not None and item["status"] != erwartet:
            raise ValueError("Prüfstatus zwischenzeitlich geändert. Liste neu laden.")
        if status == "geprueft" and item["aktion"] != "nachfassen":
            raise ValueError("Nur aktuell nachzufassende Posten können als geprüft markiert werden.")
        db.execute("INSERT INTO pruefung VALUES (?, ?, ?) ON CONFLICT(lauf, schluessel) "
                   "DO UPDATE SET status=excluded.status", (latest["id"], _key(item), status))
