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
# Mirrored from OpenWorker (coworker/personas/manifest.py, coworker/catalog.py, MIT): a manifest
# OpenWorker rejects stops the whole app at start, so AgentKit checks the same rules first.
# tests/test_spezialisten.py compares these sets with an OpenWorker checkout when one is present.
TOOL_IDS = frozenset({"code_files", "files", "git", "search", "shell", "todo"})
VALID_MODES = frozenset({"discuss", "plan", "interactive", "custom", "auto", "bypass-approvals",
                         "dangerously-bypass-approvals", "auto-approve"})
VALID_GROUPS = frozenset({"general", "engineering", "security"})
VALID_TEAM = frozenset({"lead", "worker"})
VALID_REC_TIERS = frozenset({"core", "optional"})
VALID_COVERAGE = frozenset({"code", "secrets", "deps", "iac"})
MAX_APPROVAL_GUIDANCE = 2400
# Two lines every specialist prompt carries: OpenWorker draws its progress panel from todo_write
# and opens an ``artifact:`` link in one click (conventions of coworker/agents/cowork.py).
PROMPT_FORTSCHRITT = ("Beginne mit todo_write (3–5 Schritte) und halte die Liste aktuell; "
                      "daraus entsteht die Fortschrittsanzeige.")
PROMPT_ERGEBNIS = "Beende die Antwort mit einem Link auf das Ergebnis: [Titel](artifact:<relativer Pfad>)."
# OpenWorker lists only these in a persona's flat media/ folder (coworker/server/manager.py); no SVG,
# which its local API would serve with script intact.
MEDIA_TYPES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
MAX_MEDIA_BYTES = 1_000_000


def manifest(spezialist: str | Path) -> dict:
    """Front matter of a specialist plus ``prompt`` and ``ordner``; errors name the file."""
    if isinstance(spezialist, str) and not _ID.fullmatch(spezialist):
        raise Fehler("Unbekannter Spezialist. Bitte eine Kennung aus der Liste verwenden.")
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
    _check_openworker_rules(meta, source)
    for skill in meta.get("skills", []):
        if not _ID.fullmatch(skill) or not (SKILLS / skill / "SKILL.md").is_file():
            raise Fehler(f"{source}: Skill {skill!r} fehlt in agentkit/skills.")
    for server in _string_list(source, meta, "mcp"):  # other servers are the customer's, set up in OpenWorker
        if server.startswith(SERVER_PREFIX) and server.removeprefix(SERVER_PREFIX) not in SERVERS:
            raise Fehler(f"{source}: MCP-Server {server!r} gibt es nicht; vorhanden: "
                         + ", ".join(SERVER_PREFIX + name for name in SERVERS))
    return {**meta, "prompt": match.group(2), "ordner": folder}


def _one_of(source: Path, field: str, value: object, allowed: frozenset) -> None:
    if value not in allowed:
        raise Fehler(f"{source}: {field} {value!r} kennt OpenWorker nicht; erlaubt: {', '.join(sorted(allowed))}.")


def _string_list(source: Path, meta: dict, field: str) -> list[str]:
    value = meta.get(field, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise Fehler(f"{source}: {field} muss eine Liste von Namen sein, z. B. {field}: [a, b].")
    return value


def _check_recommends(source: Path, meta: dict) -> None:
    recommends = meta.get("recommends", [])
    if not isinstance(recommends, list) or not all(isinstance(item, dict) for item in recommends):
        raise Fehler(f"{source}: recommends muss eine Liste von Einträgen mit mcp: oder connector: sein.")
    declared = set(_string_list(source, meta, "mcp"))
    granted = {str(c).strip() for c in meta.get("connectors") or []}
    for item in recommends:
        if not item.get("mcp") and not item.get("connector"):
            raise Fehler(f"{source}: Jeder recommends-Eintrag braucht mcp: oder connector:.")
        _one_of(source, "recommends.tier", str(item.get("tier", "optional")).strip().lower(), VALID_REC_TIERS)
        if "connector" in item and str(item["connector"]).strip() not in granted:
            raise Fehler(f"{source}: recommends nennt Connector {item['connector']!r}, der unter connectors: fehlt.")
        if item.get("mcp") and item["mcp"] not in declared:
            raise Fehler(f"{source}: recommends nennt MCP-Server {item['mcp']!r}, der unter mcp: fehlt.")


def _check_openworker_rules(meta: dict, source: Path) -> None:
    """The rules OpenWorker's parse_manifest enforces, with a German message naming the file."""
    for tool in _string_list(source, meta, "tools"):
        _one_of(source, "Werkzeug", tool, TOOL_IDS)
    _string_list(source, meta, "skills")
    for area in _string_list(source, meta, "coverage"):
        _one_of(source, "coverage", area, VALID_COVERAGE)
    mode = meta.get("default_permission_mode", "interactive")
    _one_of(source, "default_permission_mode", str(mode).strip().lower(), VALID_MODES)
    _one_of(source, "group", str(meta.get("group") or "general").strip().lower(), VALID_GROUPS)
    if meta.get("team"):
        _one_of(source, "team", str(meta["team"]).strip().lower(), VALID_TEAM)
    guidance = meta.get("approval_guidance", "")
    if not isinstance(guidance, str) or len(guidance) > MAX_APPROVAL_GUIDANCE:
        raise Fehler(f"{source}: approval_guidance muss Text mit höchstens {MAX_APPROVAL_GUIDANCE} Zeichen sein.")
    if "version" in meta and not isinstance(meta["version"], str):
        raise Fehler(f"{source}: version muss in Anführungszeichen stehen, z. B. version: \"2\".")
    if "connectors" in meta and not isinstance(meta["connectors"], list):
        raise Fehler(f"{source}: connectors muss eine Liste sein; 'all' ist eingebauten Coworkern vorbehalten.")
    _check_recommends(source, meta)


def ids() -> list[str]:
    return sorted(p.name for p in CATALOG.iterdir() if (p / "manifest.md").is_file())


def servers(spezialisten: list[str]) -> list[str]:
    """AgentKit MCP servers (without prefix) the given specialists need."""
    return sorted({s.removeprefix(SERVER_PREFIX) for i in spezialisten for s in manifest(i).get("mcp", [])
                   if s.startswith(SERVER_PREFIX)})


def export(spezialist: str, target: Path) -> Path:
    """Write the OpenWorker persona bundle (manifest + skills) to ``target/<id>``."""
    meta = manifest(spezialist)
    media = meta["ordner"] / "media"
    if media.is_dir():  # checked before anything is written, so a bad file leaves no half bundle
        _check_media(media)
    bundle = target.resolve() / spezialist
    if bundle.exists():
        if not (bundle / "manifest.md").is_file():
            raise Fehler(f"{bundle} gibt es schon und ist kein Spezialisten-Ordner; anderes Ziel wählen.")
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    shutil.copyfile(meta["ordner"] / "manifest.md", bundle / "manifest.md")
    for skill in meta.get("skills", []):
        shutil.copytree(SKILLS / skill, bundle / "skills" / skill)
    if media.is_dir():
        shutil.copytree(media, bundle / "media")
    return bundle


def _check_media(media: Path) -> None:
    """Screenshots for the persona card: a flat folder of images, each under 1 MB, no links."""
    for item in sorted(media.iterdir()):
        if (item.is_symlink() or not item.is_file() or item.name.startswith(".")
                or item.suffix.lower() not in MEDIA_TYPES or item.stat().st_size >= MAX_MEDIA_BYTES):
            raise Fehler(f"{item}: In media/ gehören nur Bilder ({', '.join(sorted(MEDIA_TYPES))}) "
                         "unter 1 MB, ohne Unterordner und Verknüpfungen.")


def skills_global(spezialist: str, state: Path) -> None:
    """Copy a specialist's skills into ``state/skills``: unattended ``openworker run`` reads
    skills only from there, while the app reads them from the persona bundle. Only isolated
    test runs use it; a customer install must not, or the skills show up in every coworker."""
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
    env = {"PYTHONPATH": str(PACKAGE_ROOT), "PYTHONUTF8": "1", "PYTHONSAFEPATH": "1", "AGENTKIT_ROOT": ""}
    if server in {"dokumente", "risiko"}:
        # In an isolated OpenWorker run HOME and APPDATA are empty. Pin the actual PDF dependency.
        import pypdf

        library = Path(pypdf.__file__).resolve().parents[1]
        if library != PACKAGE_ROOT:
            env["PYTHONPATH"] += os.pathsep + str(library)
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
    if root is not None and (not root.is_dir() or root.resolve() == root.resolve().parent):
        raise Fehler("Einen vorhandenen Arbeitsordner unterhalb des Laufwerks angeben.")
    entries = {SERVER_PREFIX + name: server_entry(name, root) for name in names}
    if root is None:
        for key, entry in entries.items():
            previous = kept.get(key)
            env = previous.get("env") if isinstance(previous, dict) else None
            scope = env.get("AGENTKIT_ROOT") if isinstance(env, dict) else None
            if isinstance(scope, str) and Path(scope).is_absolute():
                entry["env"]["AGENTKIT_ROOT"] = scope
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
        if not isinstance(data, dict) or not isinstance(data.setdefault(key, {}), dict):
            raise Fehler(f"{path} ist beschädigt. Bitte die OpenWorker-Einstellungen prüfen.")
    failed = None
    for name in names:
        try:
            bundle = _export_checked(name, state / "personas-installed")
        except Fehler as exc:
            for key in ("enabled", "surfaced", "installed_meta"):
                data[key].pop(name, None)
            failed = exc
            break
        data["enabled"][name] = data["surfaced"][name] = True
        data["installed_meta"][name] = {"version": str(manifest(name).get("version", "")),
                                        "source": str(bundle / "manifest.md"),
                                        "installed_at": date.today().isoformat()}
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    if failed:
        raise failed
    return names


def _export_checked(name: str, target: Path) -> Path:
    """Export and parse the written bundle again; a bundle that fails is removed, never left behind,
    because OpenWorker does not start with one broken manifest in personas-installed."""
    bundle = export(name, target)
    try:
        manifest(bundle)
    except Fehler as exc:
        shutil.rmtree(bundle, ignore_errors=True)
        raise Fehler(f"{name} wurde nicht installiert: {exc}") from exc
    return bundle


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
        "liest, was er nie tun darf, welche Datei er schreibt und was am Ende im Bericht steht.\n\n"
        f"{PROMPT_FORTSCHRITT}\n{PROMPT_ERGEBNIS}\n",
        encoding="utf-8")
    (case / "eingabe.md").write_text("Beispieldaten für den Prüffall.\n", encoding="utf-8")
    (case / "eval.yaml").write_text(
        "auftrag: Lies eingabe.md und schreibe eine Zusammenfassung nach ergebnis.md.\n"
        "erwartet:\n  - datei: ergebnis.md\n    enthaelt: [Beispiel]\n    max_woerter: 300\n", encoding="utf-8")
    manifest(spezialist)
    return folder
