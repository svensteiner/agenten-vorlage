"""The specialist catalog and its setup in OpenWorker (github.com/andrewyng/openworker).

A specialist is a folder ``agentkit/spezialisten/<id>/`` with an OpenWorker persona
``manifest.md`` (YAML front matter, the body is the system prompt) and ``evals/<case>/``.
Its skills come from the shared pool ``agentkit/skills/`` and are copied into the bundle on
export. A specialist that needs exact tools names AgentKit MCP servers as ``agentkit-<server>``
in ``mcp:``; ``einrichten`` registers those servers in OpenWorker's ``mcp.json``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import urllib.request
from datetime import date
from importlib import import_module
from pathlib import Path

import yaml

from .mcp import SERVERS, Fehler

PACKAGE = Path(__file__).resolve().parent
PACKAGE_ROOT = PACKAGE.parent
CATALOG = PACKAGE / "spezialisten"
SKILLS = PACKAGE / "skills"
SERVER_PREFIX = "agentkit-"
OPENWORKER_PORT = 8765
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def manifest(spezialist: str | Path) -> dict:
    """Front matter of a specialist plus ``prompt`` and ``ordner``; errors name the file."""
    folder = Path(spezialist) if isinstance(spezialist, Path) else CATALOG / spezialist
    source = folder / "manifest.md"
    if not source.is_file():
        raise Fehler(f"Unbekannter Spezialist: {folder.name}. Vorhanden: {', '.join(ids())}")
    text = source.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text.replace("\r\n", "\n"), re.DOTALL)
    if not match:
        raise Fehler(f"{source}: Front matter zwischen --- fehlt.")
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict) or meta.get("id") != folder.name or not match.group(2).strip():
        raise Fehler(f"{source}: id muss {folder.name!r} sein, und der Prompt darf nicht leer sein.")
    for skill in meta.get("skills", []):
        if not (SKILLS / skill / "SKILL.md").is_file():
            raise Fehler(f"{source}: Skill {skill!r} fehlt in agentkit/skills.")
    for server in meta.get("mcp", []):  # other servers are the customer's, set up in OpenWorker
        if server.startswith(SERVER_PREFIX) and server.removeprefix(SERVER_PREFIX) not in SERVERS:
            raise Fehler(f"{source}: MCP-Server {server!r} gibt es nicht; vorhanden: "
                         + ", ".join(SERVER_PREFIX + name for name in SERVERS))
    return {**meta, "prompt": match.group(2), "ordner": folder}


def ids() -> list[str]:
    return sorted(p.name for p in CATALOG.iterdir() if (p / "manifest.md").is_file())


def servers(spezialisten: list[str]) -> list[str]:
    """AgentKit MCP servers (without prefix) the given specialists need."""
    return sorted({s.removeprefix(SERVER_PREFIX) for i in spezialisten for s in manifest(i).get("mcp", [])
                   if s.startswith(SERVER_PREFIX)})


def export(spezialist: str, target: Path) -> Path:
    """Write the OpenWorker persona bundle (manifest + skills) to ``target/<id>``."""
    meta = manifest(spezialist)
    bundle = target.resolve() / spezialist
    if bundle.exists():
        if not (bundle / "manifest.md").is_file():
            raise Fehler(f"{bundle} gibt es schon und ist kein Spezialisten-Ordner; anderes Ziel wählen.")
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    shutil.copyfile(meta["ordner"] / "manifest.md", bundle / "manifest.md")
    for skill in meta.get("skills", []):
        shutil.copytree(SKILLS / skill, bundle / "skills" / skill)
    return bundle


def skills_global(spezialist: str, state: Path) -> None:
    """Copy a specialist's skills into ``state/skills``: unattended ``openworker run`` reads
    skills only from there, while the app reads them from the persona bundle."""
    for skill in manifest(spezialist).get("skills", []):
        target = state / "skills" / skill
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(SKILLS / skill, target)


def server_entry(server: str, root: Path | None = None) -> dict:
    """mcp.json entry that runs exactly this AgentKit copy with the current Python.

    PYTHONPATH pins the package: an older AgentKit installed in the same Python would
    otherwise be imported and lack the server.
    """
    env = {"PYTHONPATH": str(PACKAGE_ROOT), "PYTHONUTF8": "1", "AGENTKIT_ROOT": ""}
    if root is not None:
        env["AGENTKIT_ROOT"] = str(root.resolve())
    tools = [tool["name"] for tool in import_module(SERVERS[server]).TOOLS]
    return {"command": sys.executable, "args": ["-m", "agentkit.mcp", server], "env": env,
            "include_tools": tools, "requires_approval": True}


def state_dir() -> Path:
    """OpenWorker's settings folder: COWORKER_STATE_DIR, else %APPDATA%\\coworker or ~/.config/coworker."""
    override = os.environ.get("COWORKER_STATE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "coworker"
    return Path.home() / ".config" / "coworker"


def register(names: list[str], config: Path, root: Path | None = None) -> Path:
    """Add or replace the AgentKit servers in an mcp.json; other servers stay untouched."""
    data: dict = {}
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError as exc:
            raise Fehler(f"{config} ist kein gültiges JSON; bitte zuerst reparieren.") from exc
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            raise Fehler(f"{config} hat kein mcpServers-Objekt; bitte zuerst reparieren.")
    # Entries of earlier AgentKit versions (agentkit.finanz_mcp) go; foreign servers stay.
    kept = {key: value for key, value in data.get("mcpServers", {}).items()
            if "agentkit.finanz_mcp" not in json.dumps(value)}
    entries = {SERVER_PREFIX + name: server_entry(name, root) for name in names}
    config.parent.mkdir(parents=True, exist_ok=True)
    temporary = config.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({**data, "mcpServers": {**kept, **entries}},
                                    ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(config)
    return config


def _openworker(method: str, route: str, body: dict | None = None) -> dict | None:
    """Call the local OpenWorker server (fixed loopback URL); None when it is not running."""
    token_file = state_dir() / f"sidecar-{OPENWORKER_PORT}.token"
    if not token_file.is_file():
        return None
    request = urllib.request.Request(
        f"http://127.0.0.1:{OPENWORKER_PORT}{route}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-OpenWorker-Token": token_file.read_text(encoding="utf-8").strip(),
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # nosec B310
            return json.loads(response.read() or b"{}")
    except (OSError, ValueError):
        return None


def _install_offline(names: list[str]) -> list[str]:
    """Install the way OpenWorker's own installer does (snapshot plus personas.json), for its next start."""
    state = state_dir()
    path = state / "personas.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except json.JSONDecodeError as exc:
        raise Fehler(f"{path} ist kein gültiges JSON; bitte zuerst reparieren.") from exc
    for key in ("enabled", "surfaced", "installed_meta"):
        data.setdefault(key, {})
    for name in names:
        bundle = export(name, state / "personas-installed")
        data["enabled"][name] = data["surfaced"][name] = True
        data["installed_meta"][name] = {"version": str(manifest(name).get("version", "")),
                                        "source": str(bundle / "manifest.md"),
                                        "installed_at": date.today().isoformat()}
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return names


def _install_live(names: list[str]) -> list[str]:
    """Install and enable through the running OpenWorker, which owns personas.json while it runs."""
    installed = []
    for name in names:
        bundle = export(name, state_dir() / "agentkit-spezialisten")
        done = _openworker("POST", "/v1/personas/install", {"dir": bundle.as_posix()})
        if done and done.get("ok") and (_openworker("POST", f"/v1/personas/{name}", {"enabled": True}) or {}).get("ok"):
            installed.append(name)
    return installed


def einrichten(spezialisten: list[str] | None = None, *, root: Path | None = None) -> dict:
    """Register the MCP servers and install and enable the specialists, OpenWorker running or not."""
    chosen = spezialisten or ids()
    config = register(servers(chosen), state_dir() / "mcp.json", root)
    running = _openworker("GET", "/v1/personas") is not None
    installed = _install_live(chosen) if running else _install_offline(chosen)
    for name in installed:
        skills_global(name, state_dir())
    return {"mcp_json": str(config), "installiert": installed, "openworker_laeuft": running}


def neu(spezialist: str, name: str, beschreibung: str) -> Path:
    """Create a new specialist with one example eval; it validates immediately."""
    if not _ID.match(spezialist):
        raise Fehler("Kennung nur aus Kleinbuchstaben, Ziffern und Bindestrich, z. B. angebot-pruefen.")
    folder = CATALOG / spezialist
    if folder.exists():
        raise Fehler(f"Spezialist {spezialist} gibt es schon.")
    case = folder / "evals" / "beispiel"
    case.mkdir(parents=True)
    (folder / "manifest.md").write_text(
        f"---\nid: {spezialist}\nname: {name}\nicon: spark\ntagline: {beschreibung}\ngroup: general\n"
        "version: \"1\"\nrequires_folder: true\nscheduling: true\nsubagents: false\ntools: [files, todo]\n"
        "skills: []\nmodels: [anthropic:claude-sonnet-5-5]\ndefault_permission_mode: interactive\n"
        f"description: {beschreibung}\n---\n"
        f"Du bist der Coworker „{name}“. Beschreibe hier in klaren Regeln, wie er arbeitet: welche Dateien er\n"
        "liest, was er nie tun darf, welche Datei er schreibt und was am Ende im Bericht steht.\n",
        encoding="utf-8")
    (case / "eingabe.md").write_text("Beispieldaten für den Prüffall.\n", encoding="utf-8")
    (case / "eval.yaml").write_text(
        "auftrag: Lies eingabe.md und schreibe eine Zusammenfassung nach ergebnis.md.\n"
        "erwartet:\n  - datei: ergebnis.md\n    enthaelt: [Beispiel]\n    max_woerter: 300\n", encoding="utf-8")
    manifest(spezialist)
    return folder
