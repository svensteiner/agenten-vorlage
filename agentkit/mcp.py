"""The specialists' tools as MCP servers (stdio, newline-delimited JSON-RPC 2.0).

Run ``python -m agentkit.mcp <server>``; OpenWorker or any other MCP client starts it.
Each server is a module with ``TOOLS`` (MCP tool definitions) and ``call(name, arguments)``.
A tool that fails returns ``isError`` with a German message the model can act on.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import traceback
from importlib import import_module
from pathlib import Path

from . import __version__

SERVERS = {"finanzanalyse": "agentkit.finanzanalyse", "bmd": "agentkit.bmd", "dokumente": "agentkit.dokumente",
           "abschluss": "agentkit.abschluss", "risiko": "agentkit.risiko"}
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


class Fehler(ValueError):
    """A tool input the server refuses; the message goes back to the model."""


def text(value: object, name: str, limit: int = 1000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Fehler(f"{name} fehlt oder ist zu lang.")
    return value.strip()


def inside(root: Path, candidate: Path) -> Path:
    """Reject paths outside the operator's scope and links within that scope."""
    if not candidate.is_relative_to(root):
        root = root.resolve()
        if not candidate.is_relative_to(root):
            raise Fehler("Pfad liegt außerhalb des freigegebenen Ordners.")
    if not root.is_dir() or root.is_symlink():
        raise Fehler("Der freigegebene Ordner fehlt.")
    if getattr(root.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise Fehler("Der freigegebene Ordner ist ein Link.")
    current = root
    for part in candidate.relative_to(root).parts:
        if part == ".." or ":" in part or (os.name == "nt" and part.endswith((" ", "."))):
            raise Fehler("Ungültiger Pfad im freigegebenen Ordner.")
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or stat.S_ISREG(info.st_mode) and info.st_nlink != 1
                or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
            raise Fehler("Datei ist ein Link oder eine Spezialdatei. Zugriff verweigert.")
    return candidate


def bounded_read(path: Path, maximum: int) -> bytes:
    if not path.is_file():
        raise Fehler("Eingabedatei fehlt oder ist keine reguläre Datei.")
    with path.open("rb") as handle:
        result = handle.read(maximum + 1)
    if len(result) > maximum:
        raise Fehler("Datei ist größer als das Größenlimit.")
    return result


def path(value: object, name: str) -> Path:
    """An absolute path from the model, limited to AGENTKIT_ROOT when that is set."""
    raw = Path(text(value, name)).expanduser()
    if not raw.is_absolute():
        raise Fehler(f"{name} als vollständigen Pfad angeben, z. B. C:\\Mandanten\\Firma.")
    root = os.environ.get("AGENTKIT_ROOT", "").strip()
    return inside(Path(root).expanduser(), raw) if root else raw.resolve()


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
        specs = {tool["name"]: tool for tool in module.TOOLS}
        if name not in specs:
            raise Fehler(f"Unbekanntes Werkzeug: {name}")
        root = os.environ.get("AGENTKIT_ROOT", "").strip()
        if not root or not Path(root).is_absolute():
            raise Fehler("Kein Mandantenordner freigegeben. Bitte agentkit einrichten --ordner verwenden.")
        schema = specs[name]["inputSchema"]
        fields = schema["properties"]
        types = {"string": str, "boolean": bool, "integer": int}
        if not set(schema["required"]) <= arguments.keys() <= fields.keys():
            raise Fehler("Ungültige Werkzeugparameter. Pflichtfelder und Feldnamen prüfen.")
        for key, value in arguments.items():
            field = fields[key]
            if type(value) is not types[field["type"]] or ("enum" in field and value not in field["enum"]):
                raise Fehler(f"Ungültige Angabe für {key}. Bitte Format prüfen.")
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
        except (ValueError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            response = handle(module, name, message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=True) + "\n")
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
    # Tool modules import agentkit.mcp.Fehler. Use that canonical module here too,
    # otherwise python -m catches a different class defined under __main__.
    from .mcp import main as serve_cli

    raise SystemExit(serve_cli())
