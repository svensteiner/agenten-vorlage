"""The specialists' tools as MCP servers (stdio, newline-delimited JSON-RPC 2.0).

Run ``python -m agentkit.mcp <server>``; OpenWorker or any other MCP client starts it.
Each server is a module with ``TOOLS`` (MCP tool definitions) and ``call(name, arguments)``.
A tool that fails returns ``isError`` with a German message the model can act on.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from importlib import import_module
from pathlib import Path

from . import __version__

SERVERS = {"finanzanalyse": "agentkit.finanzanalyse", "bmd": "agentkit.bmd", "dokumente": "agentkit.dokumente",
           "abschluss": "agentkit.abschluss"}
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


class Fehler(ValueError):
    """A tool input the server refuses; the message goes back to the model."""


def text(value: object, name: str, limit: int = 1000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Fehler(f"{name} fehlt oder ist zu lang.")
    return value.strip()


def path(value: object, name: str) -> Path:
    """An absolute path from the model, limited to AGENTKIT_ROOT when that is set."""
    raw = Path(text(value, name)).expanduser()
    if not raw.is_absolute():
        raise Fehler(f"{name} als vollständigen Pfad angeben, z. B. C:\\Mandanten\\Firma.")
    resolved = raw.resolve()
    root = os.environ.get("AGENTKIT_ROOT", "").strip()
    if root and not resolved.is_relative_to(Path(root).expanduser().resolve()):
        raise Fehler(f"{resolved} liegt außerhalb des freigegebenen Ordners {root}.")
    return resolved


def server(name: str):
    if name not in SERVERS:
        raise Fehler(f"Unbekannter Server {name!r}; vorhanden: {', '.join(SERVERS)}")
    return import_module(SERVERS[name])


def _error(message: str) -> dict:
    return {"content": [{"type": "text", "text": f"Fehler: {message}"}], "isError": True}


def call_tool(module, name: str, arguments: object) -> dict:
    """MCP tools/call result; tool errors are results with isError, not protocol errors."""
    try:
        if not isinstance(arguments, dict):
            raise Fehler("Argumente fehlen.")
        if name not in {tool["name"] for tool in module.TOOLS}:
            raise Fehler(f"Unbekanntes Werkzeug: {name}")
        data = module.call(name, arguments)
    except Fehler as exc:
        return _error(str(exc))
    except OSError as exc:
        return _error(f"{exc.filename or 'Datei'} ist nicht zugänglich ({type(exc).__name__}); prüfen, ob Datei "
                      "und Ordner existieren, nicht in einem anderen Programm geöffnet sind und beschrieben "
                      "werden dürfen.")
    except Exception as exc:  # the server must answer the next call; the traceback goes to the log
        traceback.print_exc(file=sys.stderr)
        return _error(f"Interner Fehler im Werkzeug {name} ({type(exc).__name__}); die Eingabedateien prüfen "
                      "und den Fehler mit der Datei an den Betreuer melden.")
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}],
            "structuredContent": data, "isError": False}


def handle(module, name: str, message: object) -> dict | None:
    """One JSON-RPC message in, the response out (None for notifications)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in message:
        return None
    method, params, ident = message["method"], message.get("params") or {}, message["id"]
    if method == "initialize":
        asked = params.get("protocolVersion") if isinstance(params, dict) else None
        result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": f"agentkit-{name}", "version": __version__}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": module.TOOLS}
    elif method == "tools/call" and isinstance(params, dict):
        result = call_tool(module, str(params.get("name")), params.get("arguments"))
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(name: str, stdin=None, stdout=None) -> None:
    module = server(name)
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            response = handle(module, name, message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in SERVERS:
        print(f"Aufruf: python -m agentkit.mcp <{'|'.join(SERVERS)}>", file=sys.stderr)
        return 2
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    serve(args[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
