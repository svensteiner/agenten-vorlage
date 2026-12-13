"""Self test after the installation: does everything AgentKit needs in OpenWorker work?

Each check returns a ``Punkt`` with a traffic light and, when it is not green, a German action
the customer can follow. Without ``mit_modell`` nothing calls a model; with it one small case
(linkedin-post) runs in a temporary folder and its cost is shown. A key is only ever reported
as present or missing, never printed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import pruefung, spezialisten
from .mcp import Fehler
from .startbefehl import befehl

GRUEN, GELB, ROT = "gruen", "gelb", "rot"
MIN_PYTHON = (3, 11)
SERVER_TIMEOUT = 20
MODELL_FALL = ("linkedin-post", "kmu-controlling")
# Environment variables OpenWorker reads a model key from (coworker/providers/registry.py).
KEY_VARIABLES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                 "AZURE_OPENAI_API_KEY", "MISTRAL_API_KEY", "DEEPSEEK_API_KEY", "XAI_API_KEY")
_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")  # as coworker/secrets.py resolves them
NEU_INSTALLIEREN = ("AgentKit neu installieren: AgentKit-installieren.cmd erneut doppelklicken oder die "
                    "Installationszeile aus der Anleitung erneut in PowerShell ausführen.")
SERVER = "Werkzeug-Server"
# OpenWorker creates its session database here on its first start (coworker/conversations.py).
OPENWORKER_SPUR = "coworker.db"


@dataclass(frozen=True)
class Punkt:
    name: str
    ampel: str
    text: str
    aktion: str = ""


def _einrichten() -> str:
    """How to set everything up again, with the start command that works on this machine."""
    return f"AgentKit-installieren.cmd erneut doppelklicken (oder im Terminal '{befehl()} einrichten')."


def _neu_einrichten() -> str:
    text = _einrichten()
    return text[0].upper() + text[1:]


def _python() -> Punkt:
    version = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info[:2] >= MIN_PYTHON:
        return Punkt("Python", GRUEN, f"Python {version}")
    return Punkt("Python", ROT, f"Python {version} ist zu alt",
                 "Python 3.11 oder neuer von python.org installieren, dann " + _einrichten())


def _zustand(state: Path) -> Punkt:
    if not state.is_dir():
        return Punkt("OpenWorker-Einstellungen", ROT, f"{state} fehlt",
                     "OpenWorker einmal starten und schließen, dann " + _einrichten())
    if not (state / OPENWORKER_SPUR).is_file():  # einrichten alone creates the folder, not this file
        return Punkt("OpenWorker-Einstellungen", ROT, "OpenWorker wurde mit diesem Benutzerkonto noch nie gestartet",
                     "OpenWorker installieren (falls noch nicht geschehen) und einmal starten. "
                     "Die Spezialisten sind schon eingetragen und erscheinen dann links unter Coworker.")
    return Punkt("OpenWorker-Einstellungen", GRUEN, str(state))


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _spezialist_problem(name: str, data: dict, state: Path) -> str | None:
    enabled = data.get("enabled")
    if not isinstance(enabled, dict) or not enabled.get(name):
        return f"{name} nicht freigegeben"
    bundle = state / "personas-installed" / name
    if not (bundle / "manifest.md").is_file():
        return f"{name} nicht installiert"
    try:
        skills = spezialisten.manifest(bundle).get("skills", [])
    except (Fehler, OSError, ValueError, yaml.YAMLError):
        return f"{name} ist beschädigt"
    missing = [s for s in skills if not (bundle / "skills" / s / "SKILL.md").is_file()]
    return f"{name}: Skills fehlen ({', '.join(missing)})" if missing else None


def _spezialisten(state: Path) -> list[Punkt]:
    data = _read_json(state / "personas.json")
    if data is None:
        return [Punkt("Spezialisten", ROT, "Einstellungsdatei personas.json fehlt oder ist beschädigt", _neu_einrichten())]
    names = spezialisten.ids()
    problems = [p for p in (_spezialist_problem(n, data, state) for n in names) if p]
    if problems:
        return [Punkt("Spezialisten", ROT, "; ".join(problems),
                      "OpenWorker schließen, dann " + _einrichten())]
    return [Punkt("Spezialisten", GRUEN, f"{len(names)} installiert und freigegeben, Skills vorhanden")]


def _command_exists(command: object) -> bool:
    return isinstance(command, str) and bool(command) and (Path(command).is_file() or bool(shutil.which(command)))


def _tools_listed(entry: dict) -> list[str]:
    """Start the server, ask for tools/list and return the tool names; raises Fehler on failure."""
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                            "clientInfo": {"name": "agentkit-selbsttest", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    env = {**os.environ, **{str(k): str(v) for k, v in (entry.get("env") or {}).items()}}
    args = [str(a) for a in entry.get("args") or []]
    # The command is the one OpenWorker itself would start from mcp.json; no shell is involved.
    try:
        done = subprocess.run([entry["command"], *args], input="".join(json.dumps(r) + "\n" for r in requests),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                              timeout=SERVER_TIMEOUT, check=False)  # nosec B603
    except subprocess.TimeoutExpired as exc:
        raise Fehler(f"antwortet nicht innerhalb von {SERVER_TIMEOUT} s") from exc
    except OSError as exc:
        raise Fehler(f"startet nicht ({exc.strerror or exc})") from exc
    for line in done.stdout.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("id") == 2 and isinstance(message.get("result"), dict):
            return [t.get("name", "") for t in message["result"].get("tools", []) if isinstance(t, dict)]
    last = done.stderr.strip().splitlines()[-1:] or [f"Exit {done.returncode}"]
    raise Fehler(f"listet keine Werkzeuge ({last[0][:200]})")


def _server(name: str, servers: dict) -> Punkt:
    label = f"{SERVER} {name}"
    entry = servers.get(name)
    if not isinstance(entry, dict):
        return Punkt(label, ROT, "nicht in mcp.json eingetragen", _neu_einrichten())
    if not _command_exists(entry.get("command")):
        return Punkt(label, ROT, f"Programm {entry.get('command')!r} fehlt",
                     NEU_INSTALLIEREN)
    try:
        tools = _tools_listed(entry)
    except Fehler as exc:
        return Punkt(label, ROT, str(exc), NEU_INSTALLIEREN)
    if not tools:
        return Punkt(label, ROT, "listet keine Werkzeuge", _neu_einrichten())
    root = (entry.get("env") or {}).get("AGENTKIT_ROOT")
    if not isinstance(root, str) or not Path(root).is_absolute() or not Path(root).is_dir():
        return Punkt(label, ROT, "Kein gültiger Arbeitsordner freigegeben",
                     f"Im Terminal '{befehl()} einrichten --ordner <Ordner>' ausführen und OpenWorker neu laden.")
    count = "1 Werkzeug" if len(tools) == 1 else f"{len(tools)} Werkzeuge"
    return Punkt(label, GRUEN, f"{count} ({', '.join(tools)})")


def _mcp(state: Path) -> list[Punkt]:
    data = _read_json(state / "mcp.json")
    servers = data.get("mcpServers") if data else None
    if not isinstance(servers, dict):
        return [Punkt(SERVER, ROT, "Einstellungsdatei mcp.json fehlt oder ist beschädigt", _neu_einrichten())]
    needed = spezialisten.servers(spezialisten.ids())
    return [_server(spezialisten.SERVER_PREFIX + name, servers) for name in needed]


def _openworker_programm() -> Punkt:
    try:
        return Punkt("OpenWorker-Programm", GRUEN, str(pruefung.openworker()))
    except Fehler:
        return Punkt("OpenWorker-Programm", GELB, "nicht gefunden (nur für Läufe aus dem Terminal nötig)",
                     f"Für '{befehl()} lauf' OpenWorker installieren oder OPENWORKER_EXE auf openworker.exe setzen.")


def _dotenv(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def _has_value(value: object, env: dict[str, str]) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    # OpenWorker leaves an unresolved ${VAR} in place, so the key it would send is unusable.
    return all(env.get(name) for name in _REF.findall(value))


def _key_sources(state: Path) -> list[str]:
    """Where a model key is set: names only, never values."""
    sources = [name for name in KEY_VARIABLES if os.environ.get(name, "").strip()]
    secrets = _read_json(state / "secrets.json") or {}
    env = {**_dotenv(state / ".env"), **os.environ}
    sources += [profile for profile, data in sorted(secrets.items())
                if profile.startswith("provider:") and isinstance(data, dict) and _has_value(data.get("api_key"), env)]
    return sources


def _schluessel(state: Path) -> Punkt:
    sources = _key_sources(state)
    if sources:
        return Punkt("Modellschlüssel", GRUEN, "vorhanden: " + ", ".join(sources))
    return Punkt("Modellschlüssel", GELB, "kein Schlüssel gefunden",
                 "In OpenWorker unter Einstellungen einen Modellschlüssel (z. B. Anthropic) eintragen.")


def _copy_case(case: Path, workspace: Path) -> None:
    for item in case.iterdir():
        if item.name == "eval.yaml" or item.name in pruefung.BEISPIELE:
            continue
        target = workspace / item.name
        (shutil.copytree if item.is_dir() else shutil.copyfile)(item, target)


def _mit_modell(modell: str) -> Punkt:
    name, fall = MODELL_FALL
    label = f"Mini-Auftrag ({name})"
    case = spezialisten.CATALOG / name / "evals" / fall
    try:
        spec = pruefung.fall(case)
        with tempfile.TemporaryDirectory(prefix="agentkit-selbsttest-") as tmp:
            workspace = Path(tmp)
            _copy_case(case, workspace)
            result = pruefung._freigegebener_lauf(name, workspace, spec["auftrag"], modell=modell)
            problems = pruefung.bewerten(spec["erwartet"], workspace)
    except (Fehler, OSError, ValueError, subprocess.SubprocessError) as exc:
        return Punkt(label, ROT, f"Lauf nicht möglich: {exc}",
                     "Modellschlüssel und OpenWorker prüfen (Punkte oben), dann erneut versuchen.")
    cost = result.get("kosten_usd")
    cost_text = f"{cost:.3f} USD" if isinstance(cost, (int, float)) else "Kosten unbekannt"
    finished = result.get("ergebnis") == "completed"
    if not finished or problems:
        reason = "; ".join(problems) if finished else f"Lauf {result.get('ergebnis')}: {result.get('fehler')}"
        return Punkt(label, ROT, f"{reason} ({cost_text})", f"Protokoll ansehen: {result.get('protokoll')}")
    return Punkt(label, GRUEN, f"erledigt in {result.get('sekunden')} s, {cost_text}")


def pruefen(*, mit_modell: bool = False, modell: str = pruefung.STANDARD_MODELL) -> list[Punkt]:
    """Run every check in order; later checks still run when an earlier one fails."""
    state = spezialisten.state_dir()
    punkte = [_python(), _zustand(state), *_spezialisten(state), *_mcp(state),
              _openworker_programm(), _schluessel(state)]
    if mit_modell:
        punkte.append(_mit_modell(modell))
    return punkte


def bestanden(punkte: list[Punkt]) -> bool:
    """Green or yellow everywhere: yellow items are optional."""
    return all(p.ampel != ROT for p in punkte)


def _fazit(punkte: list[Punkt]) -> str:
    reds = sum(p.ampel == ROT for p in punkte)
    if reds:
        return f"{'1 Punkt ist' if reds == 1 else f'{reds} Punkte sind'} rot: bitte die Hinweise oben befolgen."
    return "Alles bereit." if all(p.ampel == GRUEN for p in punkte) else "Bereit; gelbe Punkte sind optional."


ZEICHEN = {GRUEN: "[OK]  ", GELB: "[GELB]", ROT: "[ROT] "}


def bericht(punkte: list[Punkt]) -> str:
    lines = []
    for p in punkte:
        lines.append(f"{ZEICHEN[p.ampel]} {p.name}: {p.text}")
        if p.aktion and p.ampel != GRUEN:
            lines.append(f"       -> {p.aktion}")
    lines.append(_fazit(punkte))
    return "\n".join(lines)
