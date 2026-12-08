"""Finanzanalyse: balance sheet and income statement in, a checked management memo out.

The client folder holds ``zahlen.csv`` (see ``kennzahlen``) and optionally ``hinweise.md``
with the CFO's notes. ``kennzahlen_berechnen`` computes every ratio and the URG test into a
fresh result folder; the model writes the memo only through ``memo_schreiben``, which checks
every number in it against the data (see ``memo_check``). The same server serves the 13-week
liquidity forecast of ``liquiditaet`` (``liquiditaet_berechnen``, ``vorschau_schreiben``).
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from . import kennzahlen, liquiditaet, memo_check
from .mcp import Fehler, path, text

ZAHLEN = "zahlen.csv"
HINWEISE = "hinweise.md"
TABLE = "kennzahlen.md"
MEMO = "memo.md"
RESULTS = "Analyse"
MAX_MEMO_CHARS = 60_000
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
    *liquiditaet.TOOLS,
]


def compute(folder: Path, unternehmen: str, jahr: str) -> tuple[dict, str]:
    """Ratios and the Markdown table, or an error listing every input problem."""
    source = folder / ZAHLEN
    if not source.is_file():
        raise Fehler(f"{ZAHLEN} fehlt in {folder}. Format: docs/FINANZANALYSE.md")
    result = kennzahlen.analyse(kennzahlen.decode_text(source.read_bytes()))
    if result["problems"]:
        raise Fehler(f"{ZAHLEN} prüfen:\n- " + "\n- ".join(result["problems"]))
    return result, kennzahlen.report(result, unternehmen, jahr)


def _year(jahr: object) -> str:
    if not (isinstance(jahr, str) and jahr.isascii() and jahr.isdigit() and len(jahr) == 4):
        raise Fehler("Geschäftsjahr als JJJJ angeben, z. B. 2026.")
    return jahr


def berechnen(ordner: object, unternehmen: object, jahr: object, *, now: datetime | None = None) -> dict:
    folder = path(ordner, "ordner")
    unternehmen, jahr = text(unternehmen, "unternehmen", 300), _year(jahr)
    if not folder.is_dir():
        raise Fehler(f"Ordner fehlt: {folder}")
    _, table = compute(folder, unternehmen, jahr)
    workspace = folder / RESULTS / f"{jahr}_{(now or datetime.now()).strftime('%Y%m%d-%H%M%S')}"
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise Fehler(f"{workspace} gibt es schon; in einer Sekunde erneut aufrufen.") from exc
    shutil.copyfile(folder / ZAHLEN, workspace / ZAHLEN)
    (workspace / TABLE).write_text(table, encoding="utf-8")
    notes = ""
    if (folder / HINWEISE).is_file():
        shutil.copyfile(folder / HINWEISE, workspace / HINWEISE)
        notes = kennzahlen.decode_text((folder / HINWEISE).read_bytes())
    return {"ergebnisordner": str(workspace), "kennzahlen_md": table,
            "hinweise_md": notes or "(keine hinweise.md: Ursachen als offen kennzeichnen)"}


def result_folder(value: object) -> Path:
    workspace = path(value, "ergebnisordner")
    if workspace.parent.name != RESULTS or not (workspace / TABLE).is_file() or not (workspace / ZAHLEN).is_file():
        raise Fehler("Kein Ergebnisordner von kennzahlen_berechnen; zuerst kennzahlen_berechnen aufrufen.")
    return workspace


def check(workspace: Path, memo_text: str) -> dict:
    """Numbers without backing and internal words; both empty means the memo may go out."""
    unknown = memo_check.check_files(memo_text, workspace / ZAHLEN, workspace / HINWEISE)
    internal = [name for name in INTERNAL if name in memo_text]
    return {"bestanden": not unknown and not internal, "unbelegte_zahlen": unknown, "interne_begriffe": internal}


def schreiben(ergebnisordner: object, memo_text: object) -> dict:
    workspace = result_folder(ergebnisordner)
    if not isinstance(memo_text, str) or not memo_text.strip() or len(memo_text) > MAX_MEMO_CHARS:
        raise Fehler(f"Memo fehlt oder ist länger als {MAX_MEMO_CHARS} Zeichen.")
    memo = workspace / MEMO
    if memo.is_symlink():
        raise Fehler("memo.md ist ein Link; abgebrochen.")
    memo.write_text(memo_text, encoding="utf-8")
    return {"memo": str(memo), **check(workspace, memo_text)}


def call(name: str, arguments: dict) -> dict:
    if name in {tool["name"] for tool in liquiditaet.TOOLS}:
        return liquiditaet.call(name, arguments)
    if name == "kennzahlen_berechnen":
        return berechnen(arguments.get("ordner"), arguments.get("unternehmen"), arguments.get("jahr"))
    return schreiben(arguments.get("ergebnisordner"), arguments.get("text"))
