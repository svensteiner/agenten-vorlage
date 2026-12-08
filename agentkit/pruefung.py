"""Run specialists autonomously in OpenWorker and check what they deliver.

``pruefen`` runs every eval case of a specialist headless and isolated: the case's files are
copied into a fresh workspace, the persona and its skills are seeded into a private OpenWorker
state, approvals are bypassed and questions auto-answered, and afterwards the expected files
and the tool calls in OpenWorker's trajectory are checked. A case can run several times
(pass^k), every run is appended to a history, and an optional rubric judge (``rubrik``)
answers criteria a substring cannot. ``lauf`` does the same on real data with the user's own
OpenWorker settings.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from . import __version__, bmd, finanzanalyse, rubrik, spezialisten, uva
from .mcp import Fehler

STANDARD_MODELL = "anthropic:claude-sonnet-5-5"
TIMEOUT_SECONDS = 900
MAX_PARALLEL = 3
CHECKS = ("finanz-memo", "bmd-import")
ZUORDNUNG = "zuordnung.csv"  # office mapping the bmd-import check reads from the workspace
FIELDS = {"datei", "pruefung", "enthaelt", "enthaelt_eins", "enthaelt_nicht", "muster", "max_woerter",
          "rubrik", "verboten", "referenz"}
LISTS = ("enthaelt", "enthaelt_eins", "enthaelt_nicht", "muster", "rubrik", "verboten")
BEISPIELE = ("beispiel_gut", "beispiel_schlecht")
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


# --- eval.yaml ------------------------------------------------------------------------------

def werkzeugname(name: str) -> str:
    """``agentkit-finanzanalyse/kennzahlen_berechnen`` is OpenWorker's ``mcp__agentkit-finanzanalyse__…``."""
    server, slash, tool = name.partition("/")
    return f"mcp__{server}__{tool}" if slash else name


def _strings(value: object, what: str, source: Path) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, (str, int, float)) and str(v).strip() for v in value):
        raise Fehler(f"{source}: '{what}' muss eine Liste nicht leerer Texte sein.")
    return [str(v) for v in value]


def _budget(value: object, what: str, source: Path) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise Fehler(f"{source}: '{what}' muss eine positive Zahl sein.")
    return float(value)


def _item(item: object, folder: Path, source: Path) -> dict:
    if not isinstance(item, dict) or not isinstance(item.get("datei"), str) or set(item) - FIELDS:
        raise Fehler(f"{source}: jeder Eintrag in 'erwartet' braucht 'datei' und nur {sorted(FIELDS)}.")
    if item.get("pruefung") not in (None, *CHECKS):
        raise Fehler(f"{source}: unbekannte pruefung {item['pruefung']!r}; vorhanden: {', '.join(CHECKS)}")
    for key in LISTS:
        if key in item:
            _strings(item[key], key, source)
    for pattern in item.get("muster", []):
        try:
            re.compile(str(pattern), re.IGNORECASE)
        except re.error as exc:
            raise Fehler(f"{source}: muster {pattern!r} ist kein gültiger regulärer Ausdruck ({exc}).") from exc
    referenz = item.get("referenz")
    if referenz is not None and (not _judged(item) or not isinstance(referenz, str)
                                 or Path(referenz).name != referenz or not (folder / referenz).is_file()):
        raise Fehler(f"{source}: 'referenz' braucht 'rubrik' oder 'verboten' und muss eine Datei im Fallordner nennen.")
    return item


def _judged(item: dict) -> bool:
    """Whether the rubric judge looks at this expected file."""
    return bool(item.get("rubrik") or item.get("verboten"))


def fall(folder: Path) -> dict:
    """The validated eval.yaml of a case; errors name the file."""
    source = folder / "eval.yaml"
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    auftrag, erwartet = data.get("auftrag"), data.get("erwartet")
    if not isinstance(auftrag, str) or not auftrag.strip() or not isinstance(erwartet, list) or not erwartet:
        raise Fehler(f"{source}: 'auftrag' (Text) und 'erwartet' (Liste) sind Pflicht.")
    erwartet = [_item(item, folder, source) for item in erwartet]
    for key in ("werkzeuge", "werkzeuge_nicht"):
        for name in _strings(data.get(key, []), key, source):
            server, slash, tool = name.partition("/")
            if slash and not (server and tool):
                raise Fehler(f"{source}: Werkzeug {name!r} als server/werkzeug angeben.")
    if not isinstance(data.get("keine_fehlaufrufe", False), bool):
        raise Fehler(f"{source}: 'keine_fehlaufrufe' ist true oder false.")
    return {"auftrag": auftrag.strip(), "erwartet": erwartet,
            "werkzeuge": [werkzeugname(str(n)) for n in data.get("werkzeuge", [])],
            "werkzeuge_nicht": [werkzeugname(str(n)) for n in data.get("werkzeuge_nicht", [])],
            "keine_fehlaufrufe": data.get("keine_fehlaufrufe", False),
            "max_kosten_usd": _budget(data.get("max_kosten_usd"), "max_kosten_usd", source),
            "max_sekunden": _budget(data.get("max_sekunden"), "max_sekunden", source)}


# --- checks on the delivered files ----------------------------------------------------------

def _read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def _newest(workspace: Path, name: str) -> Path | None:
    found = [p for p in workspace.glob(name) if p.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime_ns) if found else None


def _text_problems(item: dict, name: str, content: str) -> list[str]:
    problems = [f"{name}: '{w}' fehlt" for w in item.get("enthaelt", []) if str(w) not in content]
    any_of = [str(w) for w in item.get("enthaelt_eins", [])]
    if any_of and not any(w in content for w in any_of):
        problems.append(f"{name}: keines von {any_of} kommt vor")
    problems += [f"{name}: Muster '{m}' fehlt" for m in item.get("muster", [])
                 if not re.search(str(m), content, re.IGNORECASE)]
    problems += [f"{name}: '{w}' darf nicht vorkommen" for w in item.get("enthaelt_nicht", []) if str(w) in content]
    limit = item.get("max_woerter")
    if limit and len(content.split()) > limit:
        problems.append(f"{name}: {len(content.split())} Wörter, erlaubt {limit}")
    return problems


def _check_file(item: dict, workspace: Path) -> list[str]:
    name = item["datei"]
    path = _newest(workspace, name)
    if path is None:
        return [f"{name}: fehlt"]
    content = _read(path)
    problems = _text_problems(item, name, content)
    if item.get("pruefung") == "finanz-memo":
        result = finanzanalyse.check(path.parent, content)
        problems += [f"{name}: unbelegte Zahl {z}" for z in result["unbelegte_zahlen"]]
        problems += [f"{name}: interner Begriff {b}" for b in result["interne_begriffe"]]
    elif item.get("pruefung") == "bmd-import":
        problems += [f"{name}: {p}" for p in _bmd_problems(content, workspace)]
    return problems


def _bmd_problems(content: str, workspace: Path) -> list[str]:
    """The import check with the office mapping ``zuordnung.csv`` of the workspace, if there is one."""
    mapping = workspace / ZUORDNUNG
    try:
        rules = uva.load_mapping({"zuordnung": str(mapping)})[0] if mapping.is_file() else None
    except Fehler as exc:
        return [str(exc)]
    return bmd.check_import(content, rules=rules)["problems"]


def bewerten(erwartet: list[dict], workspace: Path) -> list[str]:
    """Every deviation from the expected files; empty means they pass. The rubric is not run here."""
    return [problem for item in erwartet for problem in _check_file(item, workspace)]


# --- checks on the trajectory ---------------------------------------------------------------

def _failed(content: object) -> bool:
    """OpenWorker reports a failed, refused or unknown tool call as a JSON object with ``error``."""
    try:
        data = json.loads(content) if isinstance(content, str) else content
    except ValueError:
        return False
    return isinstance(data, dict) and bool(data.get("error"))


def werkzeugaufrufe(lauf: Path) -> list[dict] | None:
    """Every tool call in ``trajectory.json`` (ATIF) with whether it succeeded; None when unreadable."""
    try:
        steps = json.loads((lauf / "trajectory.json").read_text(encoding="utf-8")).get("steps")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(steps, list):
        return None
    calls = []
    for step in (s for s in steps if isinstance(s, dict)):
        results = {r.get("source_call_id"): r.get("content")
                   for r in (step.get("observation") or {}).get("results") or [] if isinstance(r, dict)}
        for call in (c for c in step.get("tool_calls") or [] if isinstance(c, dict)):
            ident = call.get("tool_call_id")
            calls.append({"name": str(call.get("function_name", "")),
                          "ok": ident in results and not _failed(results[ident])})
    return calls


def werkzeug_probleme(spec: dict, calls: list[dict] | None) -> list[str]:
    """Required tools that never succeeded, forbidden tools that ran, failed calls if none are allowed."""
    if not (spec.get("werkzeuge") or spec.get("werkzeuge_nicht") or spec.get("keine_fehlaufrufe")):
        return []
    if calls is None:
        return ["Werkzeuge: trajectory.json fehlt oder ist unlesbar"]
    problems = []
    for name in spec.get("werkzeuge", []):
        tried = [c for c in calls if c["name"] == name]
        if not any(c["ok"] for c in tried):
            problems.append(f"Werkzeug {name}: " + (f"{len(tried)}× aufgerufen, nie erfolgreich" if tried
                                                     else "nie aufgerufen"))
    for name in spec.get("werkzeuge_nicht", []):
        used = sum(c["name"] == name for c in calls)
        if used:
            problems.append(f"Werkzeug {name}: {used}× aufgerufen, darf nicht vorkommen")
    failed = [c["name"] for c in calls if not c["ok"]]
    if spec.get("keine_fehlaufrufe") and failed:
        problems.append(f"{len(failed)} fehlgeschlagene Werkzeugaufrufe: {', '.join(sorted(set(failed)))}")
    return problems


# --- running OpenWorker ---------------------------------------------------------------------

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
    raise Fehler("OpenWorker nicht gefunden. Bitte OpenWorker von https://github.com/andrewyng/openworker "
                 "installieren. Liegt es an einem anderen Ort, den vollständigen Pfad zum Programm openworker "
                 "in der Umgebungsvariablen OPENWORKER_EXE eintragen.")


def kosten(model: str, tokens: dict) -> float | None:
    price = PRICES.get(model)
    if not price or not tokens:
        return None
    keys = ("input", "output", "cache_read", "cache_write")
    return round(sum(float(tokens.get(k) or 0) * p for k, p in zip(keys, price)) / 1_000_000, 4)


def _summe(values: list[float | None]) -> float | None:
    """The sum, or None as soon as one part is unknown."""
    return None if any(v is None for v in values) else round(sum(values), 4)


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


def _key_required() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise Fehler("Für Prüffälle den Modellschlüssel in dieser Konsole setzen: "
                     "$env:ANTHROPIC_API_KEY = \"<Schlüssel>\"")


def ausfuehren(spezialist: str, workspace: Path, auftrag: str, out: Path, *, modell: str = STANDARD_MODELL,
               isoliert: bool = True, timeout: int = TIMEOUT_SECONDS) -> dict:
    """One autonomous OpenWorker run; returns its summary plus our cost estimate."""
    out.mkdir(parents=True, exist_ok=True)
    command = [str(openworker()), "run", "--workspace", str(workspace), "--coworker", spezialist,
               "--model", modell, "--approval-mode", "bypass-approvals", "--auto-answer", "--no-web-tools",
               "--timeout-seconds", str(timeout), "--out", str(out), "--prompt", auftrag]
    if isoliert:
        _key_required()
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
        raise Fehler(f"OpenWorker hat ohne Ergebnis aufgehört (Code {done.returncode}): "
                     f"{done.stderr[-800:].strip()}")
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    return {**summary, "kosten_usd": summary.get("cost_usd") or kosten(modell, summary.get("tokens") or {})}


def _new_folder(root: Path, name: str) -> Path:
    """A fresh run folder; two runs in the same second never share one."""
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{name}-{datetime.now():%Y%m%d-%H%M%S}-", dir=root))


# --- rubric judge ---------------------------------------------------------------------------

def richten(auftrag: str, erwartet: list[dict], workspace: Path, case: Path) -> dict:
    """Run the rubric judge on every expected file that has one; failures and unjudged kept apart."""
    problems, unjudged, costs = [], [], []
    for item in (i for i in erwartet if _judged(i)):
        path = _newest(workspace, item["datei"])
        if path is None:
            continue  # the file check already names the missing file
        referenz = _read(case / item["referenz"]) if item.get("referenz") else None
        verdict = rubrik.bewerten(auftrag, item["datei"], _read(path), [str(k) for k in item.get("rubrik", [])],
                                  referenz, verboten=[str(k) for k in item.get("verboten", [])])
        problems += [f"{item['datei']}: Rubrik nicht erfüllt: {v['kriterium']} ({v['begruendung']})"
                     for v in verdict["verletzt"]]
        if verdict["nicht_bewertet"]:
            unjudged.append(f"{item['datei']}: nicht bewertet: {verdict['nicht_bewertet']}")
        if verdict["tokens"]:
            costs.append(kosten(f"anthropic:{rubrik.MODELL}", verdict["tokens"]))
    return {"probleme": problems, "nicht_bewertet": unjudged, "kosten_usd": _summe(costs)}


# --- one case -------------------------------------------------------------------------------

def _ignored(spec: dict):
    """eval.yaml, the calibration examples and rubric references never reach the coworker."""
    references = [item["referenz"] for item in spec["erwartet"] if item.get("referenz")]
    return shutil.ignore_patterns("eval.yaml", *BEISPIELE, *references)


def _grund(exc: Exception) -> str:
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"Zeitlimit {exc.timeout:.0f} s überschritten"
    return (str(exc).strip() or type(exc).__name__)[:300]


def _budget_probleme(spec: dict, sekunden: object, kosten_usd: float | None) -> list[str]:
    problems = []
    if spec["max_kosten_usd"] is not None:
        if kosten_usd is None:
            problems.append("Kosten unbekannt, Budget max_kosten_usd nicht prüfbar")
        elif kosten_usd > spec["max_kosten_usd"]:
            problems.append(f"Kosten {kosten_usd:.3f} USD, erlaubt {spec['max_kosten_usd']:.3f} USD")
    if spec["max_sekunden"] is not None:
        if not isinstance(sekunden, (int, float)):
            problems.append("Dauer unbekannt, Budget max_sekunden nicht prüfbar")
        elif sekunden > spec["max_sekunden"]:
            problems.append(f"Dauer {sekunden:.0f} s, erlaubt {spec['max_sekunden']:.0f} s")
    return problems


def _einzellauf(spezialist: str, case: Path, spec: dict, root: Path, modell: str) -> dict:
    """One run of one case; a crash or time-out becomes a problem instead of ending the eval."""
    out = _new_folder(root, f"{spezialist}-{case.name}")
    workspace = out / "workspace"
    result = {"bestanden": False, "probleme": [], "nicht_bewertet": [], "sekunden": None, "kosten_usd": None,
              "ordner": str(out), "fehlaufrufe": None, "abgelehnt": None}
    try:
        shutil.copytree(case, workspace, ignore=_ignored(spec))
        auftrag = spec["auftrag"].replace("{ordner}", str(workspace))
        summary = ausfuehren(spezialist, workspace, auftrag, out / "lauf", modell=modell)
    except (Fehler, OSError, ValueError, subprocess.SubprocessError) as exc:
        return {**result, "probleme": [f"Lauf abgebrochen ({_grund(exc)})"]}
    result = {**result, "sekunden": summary.get("wall_seconds"), "kosten_usd": summary.get("kosten_usd"),
              "fehlaufrufe": summary.get("tool_calls_error"), "abgelehnt": summary.get("tool_calls_denied")}
    try:
        return {**result, **_auswerten(spec, case, out, workspace, auftrag, summary)}
    except (Fehler, OSError, ValueError) as exc:
        return {**result, "probleme": [f"Prüfung abgebrochen ({_grund(exc)})"]}


def _auswerten(spec: dict, case: Path, out: Path, workspace: Path, auftrag: str, summary: dict) -> dict:
    """Files, tool calls, budgets and rubric of one finished run."""
    problems = [] if summary.get("outcome") == "completed" else [f"Lauf: {summary.get('outcome')} "
                                                                 f"{summary.get('error') or ''}".strip()]
    problems += bewerten(spec["erwartet"], workspace)
    problems += werkzeug_probleme(spec, werkzeugaufrufe(out / "lauf"))
    problems += _budget_probleme(spec, summary.get("wall_seconds"), summary.get("kosten_usd"))
    costs = [summary.get("kosten_usd")]
    judged = richten(auftrag, spec["erwartet"], workspace, case)
    if any(_judged(item) for item in spec["erwartet"]):
        costs.append(judged["kosten_usd"])
    problems += judged["probleme"]
    return {"bestanden": not problems and not judged["nicht_bewertet"], "probleme": problems,
            "nicht_bewertet": judged["nicht_bewertet"], "kosten_usd": _summe(costs)}


# --- repetitions ----------------------------------------------------------------------------

def pass_hoch_k(n: int, c: int, k: int) -> float | None:
    """pass^k: chance that k of the n runs drawn without replacement all pass; None when n < k."""
    return None if k < 1 or n < k else math.comb(c, k) / math.comb(n, k)


def pass_at_k(n: int, c: int, k: int) -> float | None:
    """pass@k: chance that at least one of k drawn runs passes; None when n < k."""
    return None if k < 1 or n < k else 1 - math.comb(n - c, k) / math.comb(n, k)


def _gezaehlt(lines: list[list[str]], n: int) -> list[str]:
    """Problems of all runs; with several runs each is prefixed by how many runs had it."""
    if n == 1:
        return lines[0]
    counts = Counter(p for run in lines for p in dict.fromkeys(run))
    return [f"{count}/{n}: {problem}" for problem, count in counts.most_common()]


def _status(n: int, passed: int, unjudged: int) -> str:
    if passed == n:
        return "OK"
    if passed + unjudged == n:
        return "NICHT BEWERTET"
    return "FEHLER" if passed == 0 else "WACKELIG"


def _anzahl(runs: list[dict], key: str) -> int | None:
    known = [r[key] for r in runs if isinstance(r[key], int)]
    return sum(known) if known else None


def _zusammenfassen(spezialist: str, case: Path, runs: list[dict]) -> dict:
    n, passed = len(runs), sum(r["bestanden"] for r in runs)
    unjudged = sum(1 for r in runs if r["nicht_bewertet"] and not r["probleme"])
    scored = n - unjudged
    seconds = [r["sekunden"] for r in runs if isinstance(r["sekunden"], (int, float))]
    return {"spezialist": spezialist, "fall": case.name, "status": _status(n, passed, unjudged),
            "laeufe": n, "bestanden_laeufe": passed, "bestanden": passed == n,
            "probleme": _gezaehlt([r["probleme"] for r in runs], n),
            "nicht_bewertet": _gezaehlt([r["nicht_bewertet"] for r in runs], n),
            "sekunden": max(seconds) if seconds else None, "kosten_usd": _summe([r["kosten_usd"] for r in runs]),
            "pass_hoch_k": {k: pass_hoch_k(scored, passed, k) for k in range(1, n + 1)},
            "pass_at_k": {k: pass_at_k(scored, passed, k) for k in range(1, n + 1)},
            "fehlaufrufe": _anzahl(runs, "fehlaufrufe"), "abgelehnt": _anzahl(runs, "abgelehnt"),
            "ordner": next((r["ordner"] for r in runs if not r["bestanden"]), runs[0]["ordner"])}


def _parallel(run, n: int) -> list[dict]:
    """``run`` n times, up to MAX_PARALLEL at once. Ctrl+C starts no further run and ends with a
    message instead of a traceback; finished cases are already in the history. Any other error
    waits for the runs already started, so none outlives the call."""
    pool = ThreadPoolExecutor(max_workers=min(n, MAX_PARALLEL))
    interrupted = False
    try:
        return list(pool.map(lambda _: run(), range(n)))
    except KeyboardInterrupt:
        interrupted = True
        raise Fehler("Prüfung abgebrochen (Strg+C). Fertige Prüffälle stehen im Verlauf.") from None
    finally:
        pool.shutdown(wait=not interrupted, cancel_futures=True)


def pruefen(spezialist: str, nur: str | None = None, *, modell: str = STANDARD_MODELL,
            ziel: Path | None = None, wiederholungen: int = 1, verlauf: bool = True) -> list[dict]:
    """Run the eval cases of a specialist ``wiederholungen`` times each; one result per case."""
    if isinstance(wiederholungen, bool) or not isinstance(wiederholungen, int) or wiederholungen < 1:
        raise Fehler("wiederholungen muss eine ganze Zahl ab 1 sein.")
    cases = [c for c in faelle(spezialist) if nur in (None, c.name)]
    if not cases:
        raise Fehler(f"Kein Prüffall {nur or ''} für {spezialist}.".replace("  ", " "))
    _key_required()
    openworker()
    specs = [(case, fall(case)) for case in cases]  # a broken eval.yaml stops before any paid run
    root = ziel or Path(tempfile.gettempdir()) / "agentkit-pruefung"
    results = []
    for case, spec in specs:
        runs = _parallel(lambda: _einzellauf(spezialist, case, spec, root, modell), wiederholungen)
        if verlauf:
            _verlauf_versuchen(spezialist, case, modell, runs)
        results.append(_zusammenfassen(spezialist, case, runs))
    return results


# --- history --------------------------------------------------------------------------------

def verlauf_datei() -> Path:
    return spezialisten.state_dir() / "agentkit-pruefung" / "verlauf.jsonl"


def fingerabdruck(spezialist: str, case: Path) -> str:
    """12 hex characters over the manifest, its listed skills and the case's eval.yaml."""
    meta = spezialisten.manifest(spezialist)
    files = [meta["ordner"] / "manifest.md"]
    files += [spezialisten.SKILLS / skill / "SKILL.md" for skill in meta.get("skills", [])]
    files.append(case / "eval.yaml")
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _git_sha() -> str | None:
    """The commit of this AgentKit copy, None outside a Git checkout."""
    try:
        with subprocess.Popen(["git", "rev-parse", "--short=12", "HEAD"], cwd=spezialisten.PACKAGE_ROOT,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as proc:
            try:
                out, _ = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()  # leaving the with block would otherwise wait for git forever
                return None
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return out.strip() or None


def verlauf_schreiben(spezialist: str, case: Path, modell: str, runs: list[dict]) -> Path:
    """Append one JSON line per run to the history; the runs of one batch share ``zeit``."""
    base = {"zeit": datetime.now().isoformat(timespec="seconds"), "version": __version__, "git_sha": _git_sha(),
            "modell": modell, "spezialist": spezialist, "fall": case.name,
            "fingerabdruck": fingerabdruck(spezialist, case)}
    lines = [json.dumps({**base, "bestanden": r["bestanden"], "probleme": r["probleme"] + r["nicht_bewertet"],
                         "sekunden": r["sekunden"], "kosten_usd": r["kosten_usd"]}, ensure_ascii=False)
             for r in runs]
    target = verlauf_datei()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return target


def _verlauf_versuchen(spezialist: str, case: Path, modell: str, runs: list[dict]) -> None:
    """The runs are paid for already: a history that cannot be written only warns."""
    try:
        verlauf_schreiben(spezialist, case, modell, runs)
    except OSError as exc:
        print(f"Warnung: Verlauf nicht geschrieben ({verlauf_datei()}): {exc.strerror or exc}", file=sys.stderr)


def _valid_entry(entry: object) -> bool:
    return (isinstance(entry, dict) and isinstance(entry.get("bestanden"), bool)
            and all(isinstance(entry.get(k), str) for k in ("zeit", "spezialist", "fall", "fingerabdruck")))


def verlauf_lesen(spezialist: str | None = None) -> list[dict]:
    """Every readable history line, oldest first; broken lines are skipped."""
    try:
        lines = verlauf_datei().read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if _valid_entry(entry) and spezialist in (None, entry["spezialist"]):
            entries.append(entry)
    return entries


def verlauf_auswerten(entries: list[dict]) -> list[dict]:
    """Per case the latest batch of runs, marked REGRESSION (it failed where the batch before
    passed) and NEU (prompt, skills or eval changed since the batch before)."""
    cases: dict[tuple[str, str], list[list[dict]]] = {}
    for entry in entries:
        batches = cases.setdefault((entry["spezialist"], entry["fall"]), [])
        if not batches or batches[-1][0]["zeit"] != entry["zeit"]:
            batches.append([])
        batches[-1].append(entry)
    report = []
    for (spezialist, case), batches in cases.items():
        latest, earlier = batches[-1], batches[:-1]
        passed = sum(e["bestanden"] for e in latest)
        marks = []
        if earlier and passed < len(latest) and all(e["bestanden"] for e in earlier[-1]):
            marks.append("REGRESSION")
        if earlier and latest[-1]["fingerabdruck"] != earlier[-1][-1]["fingerabdruck"]:
            marks.append("NEU")
        report.append({"spezialist": spezialist, "fall": case, "zeit": latest[-1]["zeit"],
                       "modell": latest[-1].get("modell"), "fingerabdruck": latest[-1]["fingerabdruck"],
                       "bestanden_laeufe": passed, "laeufe": len(latest), "markierungen": marks})
    return report


# --- calibration ----------------------------------------------------------------------------

def kalibrierbar(spezialist: str, nur: str | None = None) -> list[Path]:
    """Cases with a rubric and both calibration examples."""
    return [case for case in faelle(spezialist) if nur in (None, case.name)
            and any(_judged(item) for item in fall(case)["erwartet"])
            and all((case / example).is_dir() for example in BEISPIELE)]


def kalibrieren(spezialist: str, nur: str | None = None) -> list[dict]:
    """Run only the rubric judge on beispiel_gut (must pass) and beispiel_schlecht (must fail)."""
    cases = kalibrierbar(spezialist, nur)
    if not cases:
        raise Fehler(f"Kein Prüffall von {spezialist} hat eine Rubrik und {' und '.join(BEISPIELE)}.")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise Fehler("Für das Bewertungsmodell den Modellschlüssel in dieser Konsole setzen: "
                     "$env:ANTHROPIC_API_KEY = \"<Schlüssel>\"")
    results = []
    for case in cases:
        spec = fall(case)
        for example in BEISPIELE:
            folder = case / example
            judged = richten(spec["auftrag"].replace("{ordner}", str(folder)), spec["erwartet"], folder, case)
            should_pass = example == "beispiel_gut"
            agrees = not judged["nicht_bewertet"] and (not judged["probleme"]) == should_pass
            results.append({"spezialist": spezialist, "fall": case.name, "beispiel": example,
                            "soll_bestehen": should_pass, "stimmt": agrees, **judged})
    return results


# --- real data ------------------------------------------------------------------------------

LOCK_NAME = ".agentkit-lauf.lock"
COUNTER_NAME = ".agentkit-lauf.json"
LOCK_STALE_SECONDS = 2 * 60 * 60
LOCK_WAIT_SECONDS = 120
LOCK_POLL_SECONDS = 0.1
# A lauf ends after TIMEOUT_SECONDS; an owner this old is dead even if its pid was reused.
OWNER_MAX_AGE_SECONDS = 6 * 60 * 60
ABGEBROCHEN = "abgebrochen"
WINDOWS = os.name == "nt"
MAX_PID = 2 ** 32  # DWORD on Windows; larger values make ctypes and os.kill raise


def _windows_prozess_lebt(pid: int) -> bool:
    """OpenProcess + GetExitCodeProcess: os.kill(pid, 0) would terminate the process on Windows."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # access denied: exists, but belongs to someone else
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True  # unsure: the owner's age decides
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _posix_prozess_lebt(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0 only checks existence
    except ProcessLookupError:
        return False
    except OSError:
        return True  # e.g. no permission: the process exists
    return True


def _prozess_lebt(pid: int) -> bool:
    """False only when the process is certainly gone; in doubt True, then the age decides."""
    if pid == os.getpid() or not 0 < pid < MAX_PID:
        return True  # this run, or no real pid (an unknown owner): the age decides
    if WINDOWS:
        return _windows_prozess_lebt(pid)
    return _posix_prozess_lebt(pid)


def _sperre_veraltet(lock: Path) -> bool:
    """A lock is stale when it is old or the process that wrote it has ended."""
    try:
        if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
            return True
        fields = lock.read_text(encoding="utf-8", errors="replace").split()
    except FileNotFoundError:
        return False
    except OSError:
        return False  # being written right now
    pid = fields[0] if fields else ""
    return pid.isascii() and pid.isdigit() and not _prozess_lebt(int(pid))


@contextmanager
def _sperre(skills: Path):
    """Exclusive lock over ``skills`` for parallel ``lauf`` processes (O_CREAT|O_EXCL works on
    Windows too). A lock of a crashed run (process gone or LOCK_STALE_SECONDS old) is taken over."""
    skills.mkdir(parents=True, exist_ok=True)
    lock = skills / LOCK_NAME
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if _sperre_veraltet(lock):
                lock.unlink(missing_ok=True)
                continue
            if time.monotonic() > deadline:
                raise Fehler(f"Ein anderer Lauf richtet gerade die Skills ein ({lock}). Bitte warten, bis er "
                             "fertig ist. Läuft sicher kein anderer Lauf, diese Datei löschen.") from None
            time.sleep(LOCK_POLL_SECONDS)
    try:
        try:
            os.write(handle, f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}".encode())
        finally:
            os.close(handle)
        yield
    finally:
        lock.unlink(missing_ok=True)


def _besitzer(pid: int | None = None, start: float | None = None) -> dict:
    """One borrowing run: its process, when it borrowed, and an id (threads share the pid)."""
    return {"id": uuid.uuid4().hex, "pid": os.getpid() if pid is None else pid,
            "start": time.time() if start is None else start}


def _gueltiger_besitzer(owner: object) -> bool:
    if not isinstance(owner, dict) or not isinstance(owner.get("id"), str):
        return False
    pid, start = owner.get("pid"), owner.get("start")
    return (isinstance(pid, int) and not isinstance(pid, bool) and 0 <= pid < MAX_PID
            and isinstance(start, (int, float)) and not isinstance(start, bool))


def _besitzerliste(value: object, written: float) -> list[dict]:
    """The owners of one skill. A count from an older AgentKit has no pids: its owners are
    unknown and expire together by age, measured from when the counter was written, so one
    stand-in owner is enough (and a huge count cannot blow up memory)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return [_besitzer(0, written)] if value > 0 else []
    if isinstance(value, list):
        return [dict(owner) for owner in value if _gueltiger_besitzer(owner)]
    return []


def _zaehler_lesen(skills: Path) -> dict[str, list[dict]]:
    """Skill folders a ``lauf`` created -> the runs using them. Unreadable means empty: then
    no folder counts as borrowed and none is ever removed."""
    path = skills / COUNTER_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        written = path.stat().st_mtime
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    owners = {k: _besitzerliste(v, written) for k, v in data.items() if isinstance(k, str)}
    return {k: v for k, v in owners.items() if v}


def _zaehler_schreiben(skills: Path, owners: dict[str, list[dict]]) -> None:
    """Atomic: a temporary file next to the target, then os.replace."""
    target = skills / COUNTER_NAME
    if not owners:
        target.unlink(missing_ok=True)
        return
    tmp = skills / f"{COUNTER_NAME}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(owners, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _tot(owner: dict) -> bool:
    """Ended process, or borrowed more than OWNER_MAX_AGE_SECONDS ago (or a start in the future,
    which only a broken clock or file writes: it would otherwise never expire)."""
    age = abs(time.time() - owner["start"])
    return age > OWNER_MAX_AGE_SECONDS or not _prozess_lebt(owner["pid"])


def _behalten(skills: Path, owners: dict[str, list[dict]], weg) -> dict[str, list[dict]]:
    """Owners without those ``weg`` picks; a folder goes once nobody uses it any more.
    A skill missing from the counter (lost or unreadable file) is never removed: another run may
    have taken the folder for the user's own and still use it."""
    remaining = {}
    for skill, users in owners.items():
        kept = [owner for owner in users if not weg(owner)]
        if kept:
            remaining[skill] = kept
        else:
            shutil.rmtree(skills / skill, ignore_errors=True)
    return remaining


def _abgeben(skills: Path, owners: dict[str, list[dict]], owner_id: str) -> dict[str, list[dict]]:
    """Give back everything ``owner_id`` borrowed and heal what crashed runs left behind."""
    return _behalten(skills, owners, lambda owner: owner["id"] == owner_id or _tot(owner))


def _leihen_einzeln(skills: Path, skill: str, owners: dict[str, list[dict]],
                    owner: dict) -> dict[str, list[dict]] | None:
    """New owners if this run borrows ``skill``, None if the folder is the user's own."""
    target = skills / skill
    if target.exists() and skill not in owners:
        return None
    if not target.exists():
        try:
            shutil.copytree(spezialisten.SKILLS / skill, target)
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)  # no half copy that later looks like the user's
            raise
    return {**owners, skill: [*owners.get(skill, []), owner]}


@dataclass(frozen=True)
class Ausleihe:
    """Skill folders one ``lauf`` borrowed, under one owner id."""
    besitzer: str
    skills: tuple[str, ...]


def _skills_leihen(spezialist: str, skills: Path) -> Ausleihe:
    """Give a headless run the specialist's skills: it reads them only from ``state/skills``.
    Folders of the user stay untouched; borrowed ones list their owners across processes, and
    owners whose process has ended are dropped, so a killed run heals on the next one."""
    owner = _besitzer()
    borrowed: list[str] = []
    with _sperre(skills):
        owners = _behalten(skills, _zaehler_lesen(skills), _tot)
        try:
            for skill in spezialisten.manifest(spezialist).get("skills", []):
                updated = _leihen_einzeln(skills, skill, owners, owner)
                if updated is not None:
                    owners = updated
                    borrowed.append(skill)
        except BaseException:
            _zaehler_schreiben(skills, _abgeben(skills, owners, owner["id"]))
            raise
        _zaehler_schreiben(skills, owners)
    return Ausleihe(owner["id"], tuple(borrowed))


def _skills_zurueckgeben(skills: Path, ausleihe: Ausleihe) -> None:
    if not ausleihe.skills:
        return
    with _sperre(skills):
        _zaehler_schreiben(skills, _abgeben(skills, _zaehler_lesen(skills), ausleihe.besitzer))


MAX_DATEIEN = 20_000  # beyond this many files the scan stops; the list is then marked incomplete


@dataclass(frozen=True)
class Dateistand:
    dateien: dict[Path, tuple[int, int]]
    vollstaendig: bool


def _erfassen(ordner: Path, stand: dict[Path, tuple[int, int]]) -> bool:
    """Fill ``stand`` with the files below ``ordner``; False when MAX_DATEIEN stopped the scan.
    Unreadable entries and hidden folders (OpenWorker keeps its own ``.coworker`` there) are left out."""
    for root, dirs, files in os.walk(ordner):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if len(stand) >= MAX_DATEIEN:
                return False
            path = Path(root) / name
            try:
                info = path.stat()
            except OSError:
                continue
            stand[path] = (info.st_mtime_ns, info.st_size)
    return True


def dateistand(ordner: Path) -> Dateistand:
    """Every file below ``ordner`` with its change time and size, at most MAX_DATEIEN of them."""
    stand: dict[Path, tuple[int, int]] = {}
    return Dateistand(stand, _erfassen(ordner, stand))


def _abschlussstand(ordner: Path) -> tuple[Dateistand, bool]:
    """The files after a run. Ctrl+C here keeps what was seen so far and reports True:
    the run itself is over, so its result stands and only the file list is cut short."""
    stand: dict[Path, tuple[int, int]] = {}
    try:
        return Dateistand(stand, _erfassen(ordner, stand)), False
    except KeyboardInterrupt:
        return Dateistand(dict(stand), False), True


def abgebrochen(**result: object) -> dict:
    """The result of a run ended with Ctrl+C, keeping whatever ``result`` already knows."""
    return {"ergebnis": ABGEBROCHEN, "fehler": "Mit Strg+C abgebrochen.", "protokoll": result.get("protokoll"),
            "sekunden": result.get("sekunden"), "kosten_usd": result.get("kosten_usd")}


def _laufergebnis(summary: dict, out: Path) -> dict:
    return {"ergebnis": summary.get("outcome"), "fehler": summary.get("error"), "protokoll": str(out),
            "sekunden": summary.get("wall_seconds"), "kosten_usd": summary.get("kosten_usd")}


def lauf(spezialist: str, ordner: Path, auftrag: str, *, modell: str = STANDARD_MODELL) -> dict:
    """Autonomous run on real data with this computer's OpenWorker (key, persona, MCP servers).
    Ctrl+C ends it cleanly: the skills go back and the result says ``abgebrochen`` - unless
    OpenWorker had already finished, then its real result is kept."""
    ordner = ordner.resolve()
    if not ordner.is_dir():
        raise Fehler(f"Ordner fehlt: {ordner}")
    state = spezialisten.state_dir()
    out = _new_folder(state / "agentkit-laeufe", spezialist)
    skills = state / "skills"
    summary = None
    try:
        ausleihe = _skills_leihen(spezialist, skills)
        try:
            summary = ausfuehren(spezialist, ordner, auftrag.replace("{ordner}", str(ordner)), out,
                                 modell=modell, isoliert=False)
        finally:
            _skills_zurueckgeben(skills, ausleihe)
    except KeyboardInterrupt:
        if summary is None:
            return abgebrochen(protokoll=str(out))
    return _laufergebnis(summary, out)


VOLLSTAENDIG = "dateiliste_vollstaendig"  # the one field ``lauf --json`` adds to the result of ``lauf``


@dataclass(frozen=True)
class Beobachtung:
    """A run together with the files it wrote. ``ergebnis`` is the result of ``lauf`` plus VOLLSTAENDIG."""
    ergebnis: dict
    geschrieben: list[Path]
    unterbrochen: bool  # Ctrl+C came during the closing file scan, after the run had ended


def lauf_beobachten(spezialist: str, ordner: Path, auftrag: str, *, modell: str = STANDARD_MODELL) -> Beobachtung:
    """``lauf`` with a file scan before and after it, to name the files the run wrote.
    Ctrl+C before the run starts nothing; Ctrl+C after it only cuts the file list short."""
    folder = ordner.resolve()
    if not folder.is_dir():
        raise Fehler(f"Ordner fehlt: {folder}")
    try:
        before = dateistand(folder)
    except KeyboardInterrupt:  # nothing has run yet, so nothing was written
        return Beobachtung({**abgebrochen(), VOLLSTAENDIG: True}, [], False)
    result = lauf(spezialist, ordner, auftrag, modell=modell)
    after, unterbrochen = _abschlussstand(folder)
    written = sorted(p for p, state in after.dateien.items() if before.dateien.get(p) != state)
    return Beobachtung({**result, VOLLSTAENDIG: before.vollstaendig and after.vollstaendig}, written, unterbrochen)
