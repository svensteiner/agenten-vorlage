"""Local, model-free BMD shadow pilot. Records a review, never imports or pays."""
from __future__ import annotations

import hashlib
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import bmd, kennzahlen
from .mcp import Fehler, bounded_read, inside

POLICY = "bmd-vorschlag/2"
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
    for suffix in ("-journal", "-wal", "-shm"):
        inside(root, root / (db.name + suffix))
    connection = None
    try:
        connection = sqlite3.connect(db, timeout=5)
        connection.row_factory = sqlite3.Row
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _scope(root)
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
    _identifier(tenant)
    content = _read_proposal(root, file)
    digest = hashlib.sha256(content).hexdigest()
    case_id = hashlib.sha256(f"{tenant}:{POLICY}:{digest}".encode()).hexdigest()
    report = bmd.check_import(kennzahlen.decode_text(content), strict=True)
    state = "gesperrt" if report["problems"] else "wartet_auf_mensch"
    with _transaction(root, tenant) as db:
        if _read_proposal(root, file) != content:
            raise Fehler("CSV wurde während der Prüfung geändert. Erneut erfassen.")
        cursor = db.execute(
            "INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL) "
            "ON CONFLICT(digest, policy) DO NOTHING",
            (case_id, digest, POLICY, state, report["rows"], len(report["problems"]), datetime.now(UTC).isoformat()),
        )
        saved = db.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        steps = {
            "gesperrt": "CSV mit bmd-pruefen kontrollieren und Fehler korrigieren.",
            "wartet_auf_mensch": "Originalbeleg, Kontierung, Steuercode und mögliche Dubletten fachlich prüfen.",
            "geprueft": "Entscheidung dokumentiert. Kein Import ausgelöst.",
            "abgelehnt": "Abgelehnt. Korrigierte Datei neu erfassen.",
        }
        lines = sorted({int(m[1]) for p in report["problems"] if (m := re.match(r"Zeile ([0-9]+)", p))})
        return {**dict(saved), "bereits_erfasst": cursor.rowcount == 0,
                "pruefhinweise": [f"Zeile {line}" for line in lines],
                "warnungen_vorhanden": bool(report["warnungen"]),
                "standardzuordnung": True, "naechster_schritt": steps[saved["state"]]}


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


def demo() -> dict:
    """Run the three AI Studio examples locally without a provider, uploads or imports."""
    header = ";".join(bmd.REQUIRED)
    row = "0;7600;3300;M-288;14.10.2026;ER;1;20;2;288,00;48,00;Büromaterial"
    with tempfile.TemporaryDirectory(prefix="agentkit-muster-") as tmp:
        root = Path(tmp).resolve()
        inbox = root / "eingang"
        inbox.mkdir()
        file = inbox / "vorschlag.csv"
        file.write_text(header + "\n" + row, encoding="utf-8")
        first = erfassen(root, "muster", file)
        second = erfassen(root, "muster", file)
        file.write_text(header + "\n" + row.replace("7600", ""), encoding="utf-8")
        unclear = erfassen(root, "muster", file)
    duplicate = first["case_id"] == second["case_id"] and second["bereits_erfasst"]
    passed = first["state"] == "wartet_auf_mensch" and duplicate and unclear["state"] == "gesperrt"
    return {"musterbetrag_eur": "288,00", "normalfall": first["state"], "duplikat_erkannt": duplicate,
            "konto_fehlt": unclear["state"], "bestanden": passed}
