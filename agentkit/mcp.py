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
from importlib import import_module
from pathlib import Path

from . import __version__

SERVERS = {"finanzanalyse": "agentkit.finanzanalyse", "bmd": "agentkit.bmd"}
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


class Fehler(ValueError):
    """A tool input the server refuses; the message goes back to the model."""


def text(value: object, name: str, limit: int = 1000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Fehler(f"{name} fehlt oder ist zu lang.")
    return value.strip()


def inside(root: Path, candidate: Path) -> Path:
    """Reject paths outside the operator's scope and links within that scope."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise Fehler("Der freigegebene Ordner fehlt.")
    if not candidate.is_relative_to(root) or not candidate.resolve().is_relative_to(root):
        raise Fehler("Pfad liegt außerhalb des freigegebenen Ordners.")
    current = root
    for part in candidate.relative_to(root).parts:
        if part == ".." or ":" in part:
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
            raise Fehler("Links und Spezialdateien sind im freigegebenen Ordner nicht erlaubt.")
    return candidate


def bounded_read(path: Path, maximum: int) -> bytes:
    if not path.is_file():
        raise Fehler("Eingabedatei fehlt oder ist keine reguläre Datei.")
    with path.open("rb") as handle:
        result = handle.read(maximum + 1)
    if len(result) > maximum:
        raise Fehler("Eingabedatei überschreitet das Größenlimit.")
    return result


def path(value: object, name: str) -> Path:
    """An absolute tool path, scoped when called as a registered MCP server."""
    raw = Path(text(value, name)).expanduser()
    if not raw.is_absolute():
        raise Fehler(f"{name} als vollständigen Pfad angeben, z. B. C:\\Mandanten\\Firma.")
    root = os.environ.get("AGENTKIT_ROOT", "").strip()
    return inside(Path(root).expanduser().resolve(), raw) if root else raw.resolve()


def server(name: str):
    if name not in SERVERS:
        raise Fehler(f"Unbekannter Server {name!r}; vorhanden: {', '.join(SERVERS)}")
    return import_module(SERVERS[name])


def call_tool(module, name: str, arguments: object) -> dict:
    """MCP tools/call result; tool errors are results with isError, not protocol errors."""
    try:
        if not isinstance(arguments, dict):
            raise Fehler("Argumente fehlen.")
        specs = {tool["name"]: tool["inputSchema"] for tool in module.TOOLS}
        if name not in specs:
            raise Fehler(f"Unbekanntes Werkzeug: {name}")
        if not os.environ.get("AGENTKIT_ROOT", "").strip():
            raise Fehler("Kein Mandantenordner freigegeben. AgentKit mit --ordner einrichten.")
        schema = specs[name]
        if set(arguments) != set(schema["required"]) or any(not isinstance(v, str) for v in arguments.values()):
            raise Fehler("Ungültige Werkzeugparameter.")
        data = module.call(name, arguments)
    except Fehler as exc:
        return {"content": [{"type": "text", "text": f"Fehler: {exc}"}], "isError": True}
    except (OSError, RuntimeError, ValueError):
        return {"content": [{"type": "text", "text": "Fehler: Eingabe konnte nicht verarbeitet werden."}],
                "isError": True}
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
