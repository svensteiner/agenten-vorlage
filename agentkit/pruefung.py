"""Run specialists autonomously in OpenWorker and check what they deliver.

``pruefen`` runs every eval case of a specialist headless and isolated: the case's files are
copied into a fresh workspace, the persona and its skills are seeded into a private OpenWorker
state, approvals are bypassed and questions auto-answered, and afterwards the expected files
are checked. ``lauf`` does the same on real data with the user's own OpenWorker settings.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from . import bmd, finanzanalyse, spezialisten
from .mcp import Fehler

STANDARD_MODELL = "anthropic:claude-sonnet-5-5"
TIMEOUT_SECONDS = 900
CHECKS = ("finanz-memo", "bmd-import")
FIELDS = {"datei", "pruefung", "enthaelt", "enthaelt_nicht", "max_woerter"}
# USD per million tokens (input, output, cache read, cache write 5 min); checked 2026-12-06 on
# claude.com/pricing. OpenWorker's own table lacks the 5.5 models and then reports no cost.
PRICES = {
    "anthropic:claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "anthropic:claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.50),
    "anthropic:claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}


def faelle(spezialist: str) -> list[Path]:
    spezialisten.manifest(spezialist)
    root = spezialisten.CATALOG / spezialist / "evals"
    return sorted(p for p in root.iterdir() if (p / "eval.yaml").is_file()) if root.is_dir() else []


def fall(folder: Path) -> dict:
    """The validated eval.yaml of a case; errors name the file."""
    source = folder / "eval.yaml"
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    auftrag, erwartet = data.get("auftrag"), data.get("erwartet")
    if not isinstance(auftrag, str) or not auftrag.strip() or not isinstance(erwartet, list) or not erwartet:
        raise Fehler(f"{source}: 'auftrag' (Text) und 'erwartet' (Liste) sind Pflicht.")
    for item in erwartet:
        if not isinstance(item, dict) or not isinstance(item.get("datei"), str) or set(item) - FIELDS:
            raise Fehler(f"{source}: jeder Eintrag in 'erwartet' braucht 'datei' und nur {sorted(FIELDS)}.")
        if item.get("pruefung") not in (None, *CHECKS):
            raise Fehler(f"{source}: unbekannte pruefung {item['pruefung']!r}; vorhanden: {', '.join(CHECKS)}")
    return {"auftrag": auftrag.strip(), "erwartet": erwartet}


def _read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def _check_file(item: dict, workspace: Path) -> list[str]:
    name = item["datei"]
    found = sorted(workspace.glob(name))
    if not found:
        return [f"{name}: fehlt"]
    path = found[-1]
    content = _read(path)
    problems = [f"{name}: '{w}' fehlt" for w in item.get("enthaelt", []) if str(w) not in content]
    problems += [f"{name}: '{w}' darf nicht vorkommen" for w in item.get("enthaelt_nicht", []) if str(w) in content]
    limit = item.get("max_woerter")
    if limit and len(content.split()) > limit:
        problems.append(f"{name}: {len(content.split())} Wörter, erlaubt {limit}")
    if item.get("pruefung") == "finanz-memo":
        result = finanzanalyse.check(path.parent, content)
        problems += [f"{name}: unbelegte Zahl {z}" for z in result["unbelegte_zahlen"]]
        problems += [f"{name}: interner Begriff {b}" for b in result["interne_begriffe"]]
    elif item.get("pruefung") == "bmd-import":
        problems += [f"{name}: {p}" for p in bmd.check_import(content)["problems"]]
    return problems


def bewerten(erwartet: list[dict], workspace: Path) -> list[str]:
    """Every deviation from the expectations; empty means the case passed."""
    return [problem for item in erwartet for problem in _check_file(item, workspace)]


def openworker() -> Path:
    """The ``openworker`` command: OPENWORKER_EXE, then PATH, then the checkout beside this repo."""
    configured = os.environ.get("OPENWORKER_EXE", "").strip()
    candidates = [Path(configured)] if configured else []
    found = shutil.which("openworker")
    candidates += [Path(found)] if found else []
    venv = spezialisten.PACKAGE_ROOT.parent / "openworker" / ".venv"
    candidates += [venv / "Scripts" / "openworker.exe", venv / "bin" / "openworker"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise Fehler("OpenWorker nicht gefunden. Installieren (docs/OPENWORKER.md) oder OPENWORKER_EXE setzen.")


def kosten(model: str, tokens: dict) -> float | None:
    price = PRICES.get(model)
    if not price or not tokens:
        return None
    keys = ("input", "output", "cache_read", "cache_write")
    return round(sum(float(tokens.get(k) or 0) * p for k, p in zip(keys, price)) / 1_000_000, 4)


def _mcp_config(spezialist: str, out: Path, workspace: Path) -> Path | None:
    """Only the servers this specialist needs, each limited to the workspace."""
    names = spezialisten.servers([spezialist])
    if not names:
        return None
    config = out / "mcp.json"
    entries = {spezialisten.SERVER_PREFIX + s: spezialisten.server_entry(s, workspace) for s in names}
    config.write_text(json.dumps({"mcpServers": entries}, indent=2), encoding="utf-8")
    return config


def _seed(spezialist: str, out: Path) -> None:
    """Private OpenWorker state with the persona and its skills."""
    state = out / "state"
    bundle = spezialisten.export(spezialist, state / "personas-installed")
    if (bundle / "skills").is_dir():  # headless runs read skills from the state's skill folder
        shutil.copytree(bundle / "skills", state / "skills", dirs_exist_ok=True)


def ausfuehren(spezialist: str, workspace: Path, auftrag: str, out: Path, *, modell: str = STANDARD_MODELL,
               isoliert: bool = True, timeout: int = TIMEOUT_SECONDS) -> dict:
    """One autonomous OpenWorker run; returns its summary plus our cost estimate."""
    out.mkdir(parents=True, exist_ok=True)
    command = [str(openworker()), "run", "--workspace", str(workspace), "--coworker", spezialist,
               "--model", modell, "--approval-mode", "bypass-approvals", "--auto-answer", "--no-web-tools",
               "--timeout-seconds", str(timeout), "--out", str(out), "--prompt", auftrag]
    if isoliert:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise Fehler("Für isolierte Läufe ANTHROPIC_API_KEY in dieser Konsole setzen.")
        _seed(spezialist, out)
        command.append("--isolated")
    config = _mcp_config(spezialist, out, workspace)
    if config:
        command += ["--mcp-config", str(config)]
    env = {**os.environ, "PYTHONUTF8": "1"}
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env, timeout=timeout + 120, check=False)
    summary_file = out / "summary.json"
    if not summary_file.is_file():
        raise Fehler(f"OpenWorker-Lauf ohne Ergebnis (Exit {done.returncode}): {done.stderr[-800:].strip()}")
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    return {**summary, "kosten_usd": summary.get("cost_usd") or kosten(modell, summary.get("tokens") or {})}


def _new_folder(root: Path, name: str) -> Path:
    """A fresh run folder; two runs in the same second never share one."""
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{name}-{datetime.now():%Y%m%d-%H%M%S}-", dir=root))


def pruefen(spezialist: str, nur: str | None = None, *, modell: str = STANDARD_MODELL,
            ziel: Path | None = None) -> list[dict]:
    """Run the eval cases of a specialist and check them; one result per case."""
    cases = [c for c in faelle(spezialist) if nur in (None, c.name)]
    if not cases:
        raise Fehler(f"Kein Prüffall {nur or ''} für {spezialist}.".replace("  ", " "))
    root = ziel or Path(tempfile.gettempdir()) / "agentkit-pruefung"
    results = []
    for case in cases:
        spec = fall(case)
        out = _new_folder(root, f"{spezialist}-{case.name}")
        workspace = out / "workspace"
        shutil.copytree(case, workspace, ignore=shutil.ignore_patterns("eval.yaml"))
        summary = ausfuehren(spezialist, workspace, spec["auftrag"].replace("{ordner}", str(workspace)),
                             out / "lauf", modell=modell)
        problems = [] if summary.get("outcome") == "completed" else [f"Lauf: {summary.get('outcome')} "
                                                                     f"{summary.get('error') or ''}".strip()]
        problems += bewerten(spec["erwartet"], workspace)
        results.append({"spezialist": spezialist, "fall": case.name, "bestanden": not problems,
                        "probleme": problems, "sekunden": summary.get("wall_seconds"),
                        "kosten_usd": summary.get("kosten_usd"), "ordner": str(out)})
    return results


def lauf(spezialist: str, ordner: Path, auftrag: str, *, modell: str = STANDARD_MODELL) -> dict:
    """Autonomous run on real data with this computer's OpenWorker (key, persona, MCP servers)."""
    ordner = ordner.resolve()
    if not ordner.is_dir():
        raise Fehler(f"Ordner fehlt: {ordner}")
    out = _new_folder(spezialisten.state_dir() / "agentkit-laeufe", spezialist)
    summary = ausfuehren(spezialist, ordner, auftrag.replace("{ordner}", str(ordner)), out, modell=modell,
                         isoliert=False)
    return {"ergebnis": summary.get("outcome"), "fehler": summary.get("error"), "protokoll": str(out),
            "sekunden": summary.get("wall_seconds"), "kosten_usd": summary.get("kosten_usd")}
