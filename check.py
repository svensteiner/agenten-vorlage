"""check.py — Manifest-Validierung für die Agenten-Vorlage.

Prüft ob manifest.yaml, config.json und alle referenzierten Dateien
korrekt und konsistent sind. Schlägt fehl wenn kritische Fehler gefunden.

Verwendung:
    python check.py              # Alles prüfen
    python check.py --strict     # Auch Warnungen als Fehler behandeln
    python check.py --json       # Ausgabe als JSON (für CI/CD)

Exit-Codes:
    0 = alles ok
    1 = Fehler gefunden
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml
    _HAS_YAML = True
except ImportError:
    _HAS_YAML = False

ROOT = Path(__file__).parent

KNOWN_TOOLS = {"file", "web_search", "notify", "slack", "telegram"}
KNOWN_WORKER_TOOLS = {"file_read", "file_write", "file_list", "web_search", "notify"}
VALID_TRUST_LEVELS = {"low", "medium", "high"}
VALID_MODEL_KEYS = {"fast", "smart", "reasoning"}


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def info(self, msg: str) -> None:
        self.infos.append(msg)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
            "infos": self.infos,
        }


# ── Einzelne Prüfungen ────────────────────────────────────────────────────


def _check_yaml_loadable(result: CheckResult) -> dict | None:
    manifest_path = ROOT / "manifest.yaml"
    if not manifest_path.exists():
        result.warn("manifest.yaml fehlt — nur config.json wird verwendet")
        return None
    if not _HAS_YAML:
        result.warn("PyYAML nicht installiert — manifest.yaml kann nicht geprüft werden")
        result.info("Installieren mit: pip install pyyaml")
        return None
    try:
        with manifest_path.open(encoding="utf-8") as f:
            manifest = yaml.safe_load(f)
        result.info("manifest.yaml: YAML-Syntax ok")
        return manifest
    except Exception as exc:
        result.error(f"manifest.yaml: YAML-Parse-Fehler — {exc}")
        return None


def _check_config_json(result: CheckResult) -> dict | None:
    config_path = ROOT / "config.json"
    if not config_path.exists():
        result.warn("config.json fehlt — Defaults werden verwendet")
        return None
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        result.info("config.json: JSON-Syntax ok")
        return cfg
    except json.JSONDecodeError as exc:
        result.error(f"config.json: JSON-Parse-Fehler — {exc}")
        return None


def _check_manifest_fields(manifest: dict, result: CheckResult) -> None:
    """Pflichtfelder und bekannte Werte prüfen."""
    if not manifest.get("name") or manifest["name"].startswith("["):
        result.warn("manifest.yaml: 'name' ist noch ein Platzhalter")

    if not manifest.get("description") or manifest["description"].startswith("["):
        result.warn("manifest.yaml: 'description' ist noch ein Platzhalter")

    model = manifest.get("model", {})
    for key in ("fast", "smart"):
        if key not in model:
            result.warn(f"manifest.yaml: model.{key} fehlt")


def _check_workers(manifest: dict, result: CheckResult) -> None:
    workers = manifest.get("workers", {})
    if not workers:
        result.warn("manifest.yaml: Keine Worker definiert")
        return

    write_workers = []
    for name, cfg in workers.items():
        tools = cfg.get("tools", [])
        trust = cfg.get("trust_level", "")

        if trust not in VALID_TRUST_LEVELS:
            result.error(f"Worker '{name}': trust_level '{trust}' ungültig — erlaubt: {VALID_TRUST_LEVELS}")

        for t in tools:
            if t not in KNOWN_WORKER_TOOLS:
                result.warn(f"Worker '{name}': unbekanntes Tool '{t}' — bekannt: {KNOWN_WORKER_TOOLS}")

        if "file_write" in tools or "notify" in tools:
            write_workers.append(name)

    if len(write_workers) > 1:
        result.warn(
            f"Mehrere Worker mit Write-Zugriff: {write_workers}. "
            "Empfehlung: genau ein Write-Worker."
        )
    elif len(write_workers) == 0:
        result.info("Kein Worker mit Write-Zugriff — alle Workers sind read-only")
    else:
        result.info(f"Write-Worker: {write_workers[0]} ✓")


def _check_skills(manifest: dict, result: CheckResult) -> None:
    skills_cfg = manifest.get("skills", [])
    skills_dir = ROOT / "skills"

    if not skills_cfg and not skills_dir.exists():
        result.info("Keine Skills konfiguriert")
        return

    # Skill-Dateien aus manifest prüfen
    for entry in skills_cfg:
        skill_file = entry.get("file", "")
        path = ROOT / skill_file
        if not path.exists():
            result.error(f"Skill-Datei nicht gefunden: {skill_file}")
        else:
            result.info(f"Skill: {skill_file} ✓")

    # Skill-Dateien im skills/ Ordner ohne manifest-Eintrag
    if skills_dir.exists():
        configured = {e.get("file", "") for e in skills_cfg}
        for skill_path in skills_dir.glob("*.md"):
            rel = f"skills/{skill_path.name}"
            if rel not in configured:
                result.warn(f"Skill '{rel}' existiert, aber nicht in manifest.yaml eingetragen")


def _check_callable_agents(manifest: dict, result: CheckResult) -> None:
    agents = manifest.get("callable_agents", [])
    if not agents:
        result.warn("manifest.yaml: Keine callable_agents definiert")
        return

    handoff_allowlist = set(manifest.get("handoffs", {}).get("allowlist", []))

    for agent in agents:
        name = agent.get("name", "")
        file_path = agent.get("file", "")
        path = ROOT / file_path
        if not path.exists():
            result.error(f"Agent-Datei nicht gefunden: {file_path}")
        else:
            result.info(f"Agent '{name}': {file_path} ✓")

        if handoff_allowlist and name not in handoff_allowlist:
            result.warn(
                f"Agent '{name}' in callable_agents, aber nicht in handoffs.allowlist"
            )


def _check_handoffs(manifest: dict, result: CheckResult) -> None:
    hf = manifest.get("handoffs", {})
    if not hf:
        result.warn("manifest.yaml: handoffs nicht konfiguriert")
        return

    allowlist = hf.get("allowlist", [])
    if not allowlist:
        result.warn("manifest.yaml: handoffs.allowlist ist leer")
        return

    result.info(f"Handoff-Allowlist: {allowlist}")

    max_chars = hf.get("max_payload_chars", 2000)
    if max_chars < 100:
        result.warn(f"handoffs.max_payload_chars={max_chars} — sehr klein")


def _check_governance(manifest: dict, result: CheckResult) -> None:
    gov = manifest.get("governance", {})
    if not gov:
        result.warn("manifest.yaml: governance nicht konfiguriert")
        return

    cooldowns = gov.get("cooldowns", {})
    for action, rules in cooldowns.items():
        if action.startswith("["):
            result.warn(f"Governance-Cooldown '{action}' ist noch ein Platzhalter")
        minutes = rules.get("minutes", 0)
        hours = rules.get("hours", 0)
        if minutes == 0 and hours == 0:
            result.warn(f"Cooldown '{action}': kein Zeitlimit definiert")

    approvals = gov.get("require_approval_for", [])
    placeholder = [a for a in approvals if a.startswith("[")]
    if placeholder:
        result.warn(f"Approval-Trigger sind noch Platzhalter: {placeholder}")


def _check_soul_md(result: CheckResult) -> None:
    soul_path = ROOT / "SOUL.md"
    if not soul_path.exists():
        result.error("SOUL.md fehlt — Agenten-Identität nicht definiert")
        return
    content = soul_path.read_text(encoding="utf-8")
    placeholders = content.count("[AGENT_NAME]") + content.count("[PLATZHALTER]")
    if placeholders > 3:
        result.warn(f"SOUL.md enthält noch {placeholders} Platzhalter — bitte ausfüllen")
    else:
        result.info("SOUL.md: vorhanden ✓")


def _check_env(result: CheckResult) -> None:
    env_example = ROOT / ".env.example"
    env_file = ROOT / ".env"
    if env_example.exists():
        result.info(".env.example vorhanden ✓")
    if not env_file.exists():
        result.warn(".env fehlt — Credentials müssen gesetzt werden")


# ── Haupt-Routine ─────────────────────────────────────────────────────────


def run_checks(strict: bool = False) -> CheckResult:
    result = CheckResult()

    # 1. Dateien laden
    manifest = _check_yaml_loadable(result)
    _check_config_json(result)
    _check_soul_md(result)
    _check_env(result)

    # 2. Manifest-Inhalt prüfen (nur wenn geladen)
    if manifest:
        _check_manifest_fields(manifest, result)
        _check_workers(manifest, result)
        _check_skills(manifest, result)
        _check_callable_agents(manifest, result)
        _check_handoffs(manifest, result)
        _check_governance(manifest, result)

    # Im strict-Modus werden Warnungen zu Fehlern
    if strict:
        result.errors.extend(result.warnings)
        result.warnings.clear()

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Agenten-Vorlage Manifest-Validierung")
    parser.add_argument("--strict", action="store_true", help="Warnungen als Fehler behandeln")
    parser.add_argument("--json", action="store_true", dest="json_out", help="JSON-Ausgabe")
    args = parser.parse_args()

    result = run_checks(strict=args.strict)

    if args.json_out:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        sys.exit(0 if result.ok else 1)

    # Lesbare Ausgabe
    print("\n=== Agenten-Vorlage check.py ===\n")

    for msg in result.infos:
        print(f"  ✓  {msg}")
    for msg in result.warnings:
        print(f"  ⚠  {msg}")
    for msg in result.errors:
        print(f"  ✗  {msg}")

    print()
    if result.ok:
        print(f"Ergebnis: OK — {len(result.infos)} Checks bestanden, {len(result.warnings)} Warnungen")
    else:
        print(f"Ergebnis: FEHLER — {len(result.errors)} Fehler, {len(result.warnings)} Warnungen")

    sys.exit(0 if result.ok else 1)


if __name__ == "__main__":
    main()
