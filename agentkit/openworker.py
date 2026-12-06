"""Set up the Finanzanalyse coworker for OpenWorker (github.com/andrewyng/openworker).

OpenWorker brings the desktop app, models, approvals and audit trail; AgentKit brings the
specialist. Two pieces are needed there:

1. the persona bundle (``manifest.md`` plus the memo skill), installed from a folder in the
   OpenWorker app, and
2. the MCP server ``finanzanalyse`` (``python -m agentkit.finanz_mcp``) in OpenWorker's
   ``mcp.json``; it computes the ratios and checks every number in the memo.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from .contracts import ContractError

PERSONA = "finanzanalyse"
SERVER = "finanzanalyse"
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
LIBRARY = Path(__file__).resolve().parent / "library"
MANIFEST = LIBRARY / "openworker" / PERSONA / "manifest.md"
SKILL = LIBRARY / "plugins" / "finanzanalyse" / "skills" / "kennzahlen-memo" / "SKILL.md"


def state_dir() -> Path:
    """OpenWorker's settings folder: COWORKER_STATE_DIR, else %APPDATA%\\coworker or ~/.config/coworker."""
    override = os.environ.get("COWORKER_STATE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "coworker"
    return Path.home() / ".config" / "coworker"


def server_entry(root: Path | None = None) -> dict:
    """mcp.json entry that starts the server with this Python and exactly this AgentKit copy.

    PYTHONPATH pins the package: another, older AgentKit installed in the same Python would
    otherwise be imported and lack the server module.
    """
    env = {"PYTHONPATH": str(PACKAGE_ROOT), "PYTHONUTF8": "1"}
    if root is not None:
        env["AGENTKIT_FINANZ_ROOT"] = str(root.resolve())
    return {"command": sys.executable, "args": ["-m", "agentkit.finanz_mcp"], "env": env,
            "include_tools": ["kennzahlen_berechnen", "memo_schreiben"], "requires_approval": True}


def export(target: Path) -> Path:
    """Write the persona bundle to ``target/finanzanalyse``; this folder is installed in OpenWorker."""
    bundle = target.resolve() / PERSONA
    if bundle.exists():
        if not (bundle / "manifest.md").is_file():
            raise ContractError(f"{bundle} gibt es schon und ist kein Persona-Ordner; anderes Ziel wählen.")
        shutil.rmtree(bundle)
    skill = bundle / "skills" / "kennzahlen-memo"
    skill.mkdir(parents=True)
    shutil.copyfile(MANIFEST, bundle / "manifest.md")
    shutil.copyfile(SKILL, skill / "SKILL.md")
    return bundle


def register(config: Path | None = None, root: Path | None = None) -> Path:
    """Add or replace the ``finanzanalyse`` server in mcp.json; other servers stay untouched."""
    config = config or state_dir() / "mcp.json"
    data: dict = {}
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError as exc:
            raise ContractError(f"{config} ist kein gültiges JSON; bitte zuerst reparieren.") from exc
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            raise ContractError(f"{config} hat kein mcpServers-Objekt; bitte zuerst reparieren.")
    servers = {**data.get("mcpServers", {}), SERVER: server_entry(root)}
    config.parent.mkdir(parents=True, exist_ok=True)
    temporary = config.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({**data, "mcpServers": servers}, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(config)
    return config


def summary(bundle: Path, config: Path | None) -> str:
    lines = [f"Persona-Ordner: {bundle}"]
    if config:
        lines.append(f"MCP-Server '{SERVER}' eingetragen in: {config}")
    else:
        lines.append(f"MCP-Server nicht eingetragen. Eintrag für mcp.json unter mcpServers.{SERVER}:")
        lines.append(json.dumps(server_entry(), ensure_ascii=False, indent=2))
    lines += ["", "In OpenWorker: Coworker > Installieren > aus Ordner, diesen Persona-Ordner wählen und",
              "freigeben. Danach eine Sitzung mit dem Mandantenordner starten (zahlen.csv, optional hinweise.md)."]
    return "\n".join(lines)
