"""Finanzanalyse as an MCP server, so other agent apps (e.g. OpenWorker) can use it.

The division of work stays the same as in ``agentkit finanzanalyse``: the program computes
every ratio, the model only writes the memo, and every number in the memo is checked
against the data. The model gets no file tools here; it can write exactly one file,
``memo.md`` inside a result folder this server created.

Run: ``python -m agentkit.finanz_mcp`` (stdio, newline-delimited JSON-RPC 2.0).
``AGENTKIT_FINANZ_ROOT`` limits which client folders may be opened.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import kennzahlen, memo_check
from .contracts import ContractError
from .finanzanalyse import HINWEISE, MEMO, RESULTS, TABLE, ZAHLEN, compute

SERVER = {"name": "agentkit-finanzanalyse", "version": "1.0.0"}
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_MEMO_CHARS = 60_000
# Words a memo for management must not contain: working files and this server's tools.
INTERNAL = ("STATUS.md", "SOUL.md", "AGENTS.md", "kennzahlen_berechnen", "memo_schreiben", "mcp__")

TOOLS = [
    {"name": "kennzahlen_berechnen",
     "description": "Liest zahlen.csv (und hinweise.md, falls vorhanden) aus dem Mandantenordner, berechnet alle "
                    "Kennzahlen und die URG-Prüfung und legt einen neuen Ergebnisordner an. Gibt die Kennzahlentabelle, "
                    "die Hinweise und den Ergebnisordner zurück. Immer zuerst aufrufen.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "required": ["ordner", "unternehmen", "jahr"],
                     "properties": {"ordner": {"type": "string", "description": "Mandantenordner mit zahlen.csv"},
                                    "unternehmen": {"type": "string"},
                                    "jahr": {"type": "string", "description": "Geschäftsjahr JJJJ"}}}},
    {"name": "memo_schreiben",
     "description": "Schreibt memo.md in den Ergebnisordner und prüft jede Zahl gegen die Daten. Liefert "
                    "bestanden=false mit den unbelegten Zahlen; dann das Memo korrigieren und erneut schreiben.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["ergebnisordner", "text"],
                     "properties": {"ergebnisordner": {"type": "string"},
                                    "text": {"type": "string", "description": "Vollständiges Memo in Markdown"}}}},
]


def _inside_root(path: Path) -> Path:
    path = path.expanduser().resolve()
    root = os.environ.get("AGENTKIT_FINANZ_ROOT", "").strip()
    if root and not path.is_relative_to(Path(root).expanduser().resolve()):
        raise ContractError(f"Ordner liegt außerhalb von AGENTKIT_FINANZ_ROOT: {path}")
    return path


def _text(value: object, name: str, limit: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError(f"{name} fehlt oder ist zu lang.")
    return value.strip()


def berechnen(ordner: str, unternehmen: str, jahr: str, *, now: datetime | None = None) -> dict:
    folder = _inside_root(Path(_text(ordner, "ordner", 1000)))
    unternehmen = _text(unternehmen, "unternehmen")
    if not (isinstance(jahr, str) and jahr.isascii() and jahr.isdigit() and len(jahr) == 4):
        raise ContractError("Geschäftsjahr als JJJJ angeben, z. B. 2026.")
    if not folder.is_dir():
        raise ContractError(f"Ordner fehlt: {folder}")
    _, table = compute(folder, unternehmen, jahr)
    workspace = folder / RESULTS / f"{jahr}_{(now or datetime.now()).strftime('%Y%m%d-%H%M%S')}"
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise ContractError(f"{workspace} gibt es schon; in einer Sekunde erneut aufrufen.") from exc
    shutil.copyfile(folder / ZAHLEN, workspace / ZAHLEN)
    (workspace / TABLE).write_text(table, encoding="utf-8")
    notes = ""
    if (folder / HINWEISE).is_file():
        shutil.copyfile(folder / HINWEISE, workspace / HINWEISE)
        notes = kennzahlen.decode_text((folder / HINWEISE).read_bytes())
    return {"ergebnisordner": str(workspace), "kennzahlen_md": table,
            "hinweise_md": notes or "(keine hinweise.md: Ursachen als offen kennzeichnen)"}


def _result_folder(value: object) -> Path:
    workspace = _inside_root(Path(_text(value, "ergebnisordner", 1000)))
    if workspace.parent.name != RESULTS or not (workspace / TABLE).is_file() or not (workspace / ZAHLEN).is_file():
        raise ContractError("Kein Ergebnisordner von kennzahlen_berechnen; zuerst kennzahlen_berechnen aufrufen.")
    return workspace


def schreiben(ergebnisordner: str, text: str) -> dict:
    workspace = _result_folder(ergebnisordner)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_MEMO_CHARS:
        raise ContractError(f"Memo fehlt oder ist länger als {MAX_MEMO_CHARS} Zeichen.")
    memo = workspace / MEMO
    if memo.is_symlink():
        raise ContractError("memo.md ist ein Link; abgebrochen.")
    memo.write_text(text, encoding="utf-8")
    unknown = memo_check.check_files(text, workspace / ZAHLEN, workspace / HINWEISE)
    internal = [name for name in INTERNAL if name in text]
    return {"memo": str(memo), "bestanden": not unknown and not internal,
            "unbelegte_zahlen": unknown, "interne_begriffe": internal}


def call_tool(name: str, arguments: object) -> dict:
    """MCP tools/call result; tool errors are results with isError, not protocol errors."""
    try:
        if not isinstance(arguments, dict):
            raise ContractError("Argumente fehlen.")
        if name == "kennzahlen_berechnen":
            data = berechnen(arguments.get("ordner"), arguments.get("unternehmen"), arguments.get("jahr"))
        elif name == "memo_schreiben":
            data = schreiben(arguments.get("ergebnisordner"), arguments.get("text"))
        else:
            raise ContractError(f"Unbekanntes Werkzeug: {name}")
    except (ContractError, OSError) as exc:
        return {"content": [{"type": "text", "text": f"Fehler: {exc}"}], "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}],
            "structuredContent": data, "isError": False}


def handle(message: object) -> dict | None:
    """One JSON-RPC message in, the response out (None for notifications)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in message:
        return None
    method, params, ident = message["method"], message.get("params") or {}, message["id"]
    if method == "initialize":
        asked = params.get("protocolVersion") if isinstance(params, dict) else None
        result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                  "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call" and isinstance(params, dict):
        result = call_tool(str(params.get("name")), params.get("arguments"))
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            response = handle(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    serve()
