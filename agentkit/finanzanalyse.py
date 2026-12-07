"""Finanzanalyse: balance sheet and income statement in, a checked management memo out.

The client folder holds ``zahlen.csv`` (see ``kennzahlen``) and optionally ``hinweise.md``
with the CFO's notes. ``kennzahlen_berechnen`` computes every ratio and the URG test into a
fresh result folder; the model writes the memo only through ``memo_schreiben``, which checks
every number in it against the data (see ``memo_check``).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import kennzahlen, memo_check
from .mcp import Fehler, bounded_read, inside, path, text

ZAHLEN = "zahlen.csv"
HINWEISE = "hinweise.md"
TABLE = "kennzahlen.md"
MEMO = "memo.md"
RESULTS = "Analyse"
MAX_MEMO_CHARS = 60_000
MAX_INPUT_BYTES = 2_000_000
# A memo for management must not mention the tools or working steps.
INTERNAL = ("kennzahlen_berechnen", "memo_schreiben", "mcp__", "STATUS.md")

TOOLS = [
    {"name": "kennzahlen_berechnen",
     "description": "Liest zahlen.csv (und hinweise.md, falls vorhanden) aus dem Mandantenordner, berechnet alle "
                    "Kennzahlen und die URG-Prüfung und legt einen neuen Ergebnisordner an. Gibt die Kennzahlentabelle, "
                    "die Hinweise und den Ergebnisordner zurück. Immer zuerst aufrufen.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "required": ["ordner", "unternehmen", "jahr"],
                     "properties": {"ordner": {"type": "string",
                                               "description": "Mandantenordner mit zahlen.csv, vollständiger Pfad"},
                                    "unternehmen": {"type": "string"},
                                    "jahr": {"type": "string", "description": "Geschäftsjahr JJJJ"}}}},
    {"name": "memo_schreiben",
     "description": "Schreibt memo.md in den Ergebnisordner und prüft jede Zahl gegen die Daten. Liefert "
                    "bestanden=false mit den unbelegten Zahlen; dann das Memo korrigieren und erneut schreiben.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["ergebnisordner", "text"],
                     "properties": {"ergebnisordner": {"type": "string"},
                                    "text": {"type": "string", "description": "Vollständiges Memo in Markdown"}}}},
]


def compute(folder: Path, unternehmen: str, jahr: str) -> tuple[dict, str]:
    """Ratios and the Markdown table, or an error listing every input problem."""
    source = inside(folder, folder / ZAHLEN)
    if not source.is_file():
        raise Fehler(f"{ZAHLEN} fehlt in {folder}. Format: docs/FINANZANALYSE.md")
    result = _analyse(bounded_read(source, MAX_INPUT_BYTES))
    return result, kennzahlen.report(result, unternehmen, jahr)


def _analyse(raw: bytes) -> dict:
    result = kennzahlen.analyse(kennzahlen.decode_text(raw))
    if result["problems"]:
        raise Fehler(f"{ZAHLEN} prüfen:\n- " + "\n- ".join(result["problems"]))
    return result


def _year(jahr: object) -> str:
    if not (isinstance(jahr, str) and jahr.isascii() and jahr.isdigit() and len(jahr) == 4):
        raise Fehler("Geschäftsjahr als JJJJ angeben, z. B. 2026.")
    return jahr


def berechnen(ordner: object, unternehmen: object, jahr: object, *, now: datetime | None = None) -> dict:
    folder = path(ordner, "ordner")
    unternehmen, jahr = text(unternehmen, "unternehmen", 300), _year(jahr)
    if not folder.is_dir():
        raise Fehler(f"Ordner fehlt: {folder}")
    source = inside(folder, folder / ZAHLEN)
    if not source.is_file():
        raise Fehler(f"{ZAHLEN} fehlt im Mandantenordner.")
    raw = bounded_read(source, MAX_INPUT_BYTES)
    table = kennzahlen.report(_analyse(raw), unternehmen, jahr)
    notes_source = inside(folder, folder / HINWEISE)
    notes_raw = bounded_read(notes_source, MAX_INPUT_BYTES) if notes_source.exists() else b""
    notes = kennzahlen.decode_text(notes_raw) if notes_raw else ""
    workspace = inside(folder, folder / RESULTS / f"{jahr}_{(now or datetime.now()):%Y%m%d-%H%M%S}")
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise Fehler(f"{workspace} gibt es schon; in einer Sekunde erneut aufrufen.") from exc
    (workspace / ZAHLEN).write_bytes(raw)
    (workspace / TABLE).write_text(table, encoding="utf-8")
    if notes_raw:
        (workspace / HINWEISE).write_bytes(notes_raw)
    return {"ergebnisordner": str(workspace), "kennzahlen_md": table,
            "hinweise_md": notes or "(keine hinweise.md: Ursachen als offen kennzeichnen)"}


def result_folder(value: object) -> Path:
    workspace = path(value, "ergebnisordner")
    if workspace.parent.name != RESULTS or not (workspace / TABLE).is_file() or not (workspace / ZAHLEN).is_file():
        raise Fehler("Kein Ergebnisordner von kennzahlen_berechnen; zuerst kennzahlen_berechnen aufrufen.")
    return workspace


def check(workspace: Path, memo_text: str) -> dict:
    """Numbers without backing and internal words; both empty means the memo may go out."""
    workspace = workspace.resolve(strict=True)
    source, notes = (inside(workspace, workspace / name) for name in (ZAHLEN, HINWEISE))
    for candidate in (source, notes):
        if candidate.exists() and candidate.stat().st_size > MAX_INPUT_BYTES:
            raise Fehler("Quelldatei überschreitet das Größenlimit.")
    unknown = memo_check.check_files(memo_text, source, notes)
    internal = [name for name in INTERNAL if name in memo_text]
    return {"bestanden": not unknown and not internal, "unbelegte_zahlen": unknown, "interne_begriffe": internal}


def schreiben(ergebnisordner: object, memo_text: object) -> dict:
    workspace = result_folder(ergebnisordner)
    if not isinstance(memo_text, str) or not memo_text.strip() or len(memo_text) > MAX_MEMO_CHARS:
        raise Fehler(f"Memo fehlt oder ist länger als {MAX_MEMO_CHARS} Zeichen.")
    memo = inside(workspace, workspace / MEMO)
    result = check(workspace, memo_text)
    if not result["bestanden"]:
        return {"memo": None, **result}
    memo.write_text(memo_text, encoding="utf-8")
    return {"memo": str(memo), **result}


def call(name: str, arguments: dict) -> dict:
    if name == "kennzahlen_berechnen":
        return berechnen(arguments.get("ordner"), arguments.get("unternehmen"), arguments.get("jahr"))
    return schreiben(arguments.get("ergebnisordner"), arguments.get("text"))
