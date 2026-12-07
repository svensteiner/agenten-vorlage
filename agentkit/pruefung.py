"""Run synthetic specialist evaluations in OpenWorker.

``pruefen`` runs every eval case of a specialist headless and isolated: the case's files are
copied into a fresh workspace, the persona and its skills are seeded into a private OpenWorker
state, approvals are bypassed and questions auto-answered, and afterwards the expected files
are checked. Unattended runs on real data are not supported.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from . import bmd, finanzanalyse, spezialisten
from .mcp import Fehler, bounded_read, inside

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
    raw = bounded_read(path, 5_000_000)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def _check_file(item: dict, workspace: Path) -> list[str]:
    name = item["datei"]
    workspace = workspace.resolve()
    pattern = Path(name)
    if pattern.anchor or ".." in pattern.parts:
        raise Fehler("Prüfdatei liegt außerhalb des Prüfablaufs.")
    found = sorted(path for path in workspace.glob(name) if path.is_file())
    if not found:
        return [f"{name}: fehlt"]
    path = inside(workspace, found[-1])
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
        problems += [f"{name}: {p}" for p in bmd.check_import(content, strict=True)["problems"]]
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
            return candidate.resolve()
    raise Fehler("OpenWorker nicht gefunden. Installieren (docs/OPENWORKER.md) oder OPENWORKER_EXE setzen.")


def kosten(model: str, tokens: dict) -> float | None:
    price = PRICES.get(model)
    if not price or not tokens:
        return None
    keys = ("input", "output", "cache_read", "cache_write")
    if not isinstance(tokens, dict) or not {"input", "output"} <= tokens.keys():
        return None
    counts = [tokens.get(k, 0) for k in keys]
    if any(type(n) is not int or not 0 <= n <= 10**12 for n in counts):
        return None
    return round(sum(n * p for n, p in zip(counts, price)) / 1_000_000, 4)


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
    spezialisten.export(spezialist, state / "personas-installed")
    spezialisten.skills_global(spezialist, state)


def _eval_lauf(spezialist: str, workspace: Path, auftrag: str, out: Path, *, modell: str = STANDARD_MODELL,
               timeout: int = TIMEOUT_SECONDS) -> dict:
    """Run a repository fixture with private OpenWorker state, not a production sandbox."""
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    command = [str(openworker()), "run", "--workspace", str(workspace), "--coworker", spezialist,
               "--model", modell, "--approval-mode", "bypass-approvals", "--auto-answer", "--no-web-tools",
               "--timeout-seconds", str(timeout), "--max-iterations", "20", "--max-output-tokens", "4096",
               "--out", str(out), "--prompt", auftrag, "--isolated"]
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise Fehler("Für isolierte Läufe ANTHROPIC_API_KEY in dieser Konsole setzen.")
    _seed(spezialist, out)
    config = _mcp_config(spezialist, out, workspace)
    if config:
        command += ["--mcp-config", str(config)]
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "ANTHROPIC_API_KEY"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    home = (out / "runtime-home").resolve()
    home.mkdir()
    env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"), str(home)))
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**env, "PYTHONUTF8": "1"}, stdin=subprocess.DEVNULL,
                              timeout=timeout + 30, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Fehler("OpenWorker-Prüflauf wegen Zeitlimit beendet.") from exc
    summary_file = out / "summary.json"
    if not summary_file.is_file():
        raise Fehler(f"OpenWorker-Lauf ohne Ergebnis (Exit {done.returncode}).")
    try:
        summary = json.loads(bounded_read(inside(out, summary_file), 2_000_000))
    except ValueError as exc:
        raise Fehler("OpenWorker-Ergebnis ist kein gültiges JSON.") from exc
    if not isinstance(summary, dict) or done.returncode != 0 and summary.get("outcome") == "completed":
        raise Fehler(f"OpenWorker-Ergebnis ist widersprüchlich (Exit {done.returncode}).")
    cost = summary.get("cost_usd")
    if type(cost) not in (int, float) or not 0 <= cost <= 1e6 or not math.isfinite(cost):
        cost = kosten(modell, summary.get("tokens"))
    return {**summary, "kosten_usd": cost}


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
        summary = _eval_lauf(spezialist, workspace, spec["auftrag"].replace("{ordner}", str(workspace)),
                             out / "lauf", modell=modell)
        problems = [] if summary.get("outcome") == "completed" else [f"Lauf: {summary.get('outcome')} "
                                                                     f"{summary.get('error') or ''}".strip()]
        problems += bewerten(spec["erwartet"], workspace)
        results.append({"spezialist": spezialist, "fall": case.name, "bestanden": not problems,
                        "probleme": problems, "sekunden": summary.get("wall_seconds"),
                        "kosten_usd": summary.get("kosten_usd"), "ordner": str(out)})
    return results


def lauf(spezialist: str, ordner: Path, auftrag: str, *, modell: str = STANDARD_MODELL) -> dict:
    """Refuse the retired real-data entry point before reading inputs or starting a model."""
    raise Fehler("Unbeaufsichtigte Läufe auf echten Daten sind gesperrt. "
                 "OpenWorker mit Freigaben verwenden oder mit `agentkit pilot` lokal prüfen.")
