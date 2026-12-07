"""Local, model-free BMD shadow pilot. Records a review, never imports or pays."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import bmd
from .mcp import Fehler, bounded_read, inside

POLICY = "bmd-vorschlag/1"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
DIGEST = re.compile(r"[a-f0-9]{64}")


def _identifier(value: str) -> str:
    if not IDENTIFIER.fullmatch(value):
        raise Fehler("Mandant und Prüfer brauchen eine kurze interne Kennung.")
    return value


def _scope(root: Path) -> Path:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise Fehler("Pilotordner fehlt.")
    if (root / "STOP").exists() or (root / "STOP").is_symlink():
        raise Fehler("Pilot gestoppt (STOP-Datei).")
    return root


@contextmanager
def _transaction(root: Path, tenant: str):
    _identifier(tenant)
    db = inside(root, root / "pruefung.sqlite3")
    inside(root, root / "pruefung.sqlite3-journal")
    connection = None
    try:
        connection = sqlite3.connect(db, timeout=5)
        connection.row_factory = sqlite3.Row
        with connection:
            _scope(root)
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("CREATE TABLE IF NOT EXISTS scope (id INTEGER PRIMARY KEY CHECK(id=1), "
                               "tenant TEXT NOT NULL)")
            connection.execute("INSERT OR IGNORE INTO scope VALUES (1, ?)", (tenant,))
            if connection.execute("SELECT tenant FROM scope WHERE id=1").fetchone()[0] != tenant:
                raise Fehler("Der Pilotordner gehört zu einem anderen Mandanten.")
            connection.execute("""CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY, digest TEXT NOT NULL, policy TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('gesperrt','wartet_auf_mensch','geprueft','abgelehnt')),
                rows INTEGER NOT NULL, problems INTEGER NOT NULL,
                created_utc TEXT NOT NULL, reviewer TEXT, decision_utc TEXT,
                UNIQUE (digest, policy))""")
            yield connection
    except sqlite3.Error as exc:
        raise Fehler("Prüfregister nicht verfügbar; keine Aktion ausgeführt.") from exc
    finally:
        if connection is not None:
            connection.close()


def _read_proposal(root: Path, file: Path) -> bytes:
    inbox = inside(root, root / "eingang")
    source = inside(inbox, inbox / file)
    if source.suffix.lower() != ".csv":
        raise Fehler("Nur BMD-CSV im Ordner eingang zulässig.")
    return bounded_read(source, bmd.MAX_IMPORT_BYTES)


def erfassen(root: Path, tenant: str, file: Path) -> dict:
    root = _scope(root)
    content = _read_proposal(root, file)
    digest = hashlib.sha256(content).hexdigest()
    case_id = hashlib.sha256(f"{tenant}:{POLICY}:{digest}".encode()).hexdigest()
    report = bmd.check_import(bmd.decode(content), strict=True)
    state = "gesperrt" if report["problems"] else "wartet_auf_mensch"
    with _transaction(root, tenant) as db:
        cursor = db.execute(
            "INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL) "
            "ON CONFLICT(digest, policy) DO NOTHING",
            (case_id, digest, POLICY, state, report["rows"], len(report["problems"]), datetime.now(UTC).isoformat()),
        )
        saved = db.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        return {**dict(saved), "bereits_erfasst": cursor.rowcount == 0,
                "pruefhinweise": [p.split(":", 1)[0] if p.startswith("Zeile ") else p
                                  for p in report["problems"]],
                "naechster_schritt": "Originalbeleg, Kontierung und Steuercode fachlich prüfen. "
                                     "Dieses Werkzeug importiert nichts."}


def entscheiden(root: Path, tenant: str, file: Path, case_id: str, digest: str, reviewer: str,
                decision: str) -> dict:
    root = _scope(root)
    _identifier(reviewer)
    if not DIGEST.fullmatch(case_id) or not DIGEST.fullmatch(digest):
        raise Fehler("Fall-ID oder Prüfsumme ungültig.")
    if decision not in {"geprueft", "abgelehnt"}:
        raise Fehler("Ungültige Entscheidung.")
    with _transaction(root, tenant) as db:
        if hashlib.sha256(_read_proposal(root, file)).hexdigest() != digest:
            raise Fehler("CSV wurde geändert. Erneut erfassen und prüfen.")
        result = db.execute(
            "UPDATE cases SET state=?, reviewer=?, decision_utc=? "
            "WHERE case_id=? AND digest=? AND policy=? AND state='wartet_auf_mensch'",
            (decision, reviewer, datetime.now(UTC).isoformat(), case_id, digest, POLICY),
        )
        if result.rowcount != 1:
            raise Fehler("Fall nicht offen, fachlich gesperrt oder Prüfsumme stimmt nicht.")
        return dict(db.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone())
