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

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import rubrik, spezialisten
from .mcp import Fehler, bounded_read, inside
from .pruefung_ausleihe import _skills_leihen, _skills_zurueckgeben
from .pruefung_fall import (bewerten, bewertet_von_rubrik, faelle, fall, lesen, neueste_datei, werkzeug_probleme,
                            werkzeugaufrufe)
from .pruefung_verlauf import verlauf_datei, verlauf_schreiben

# Re-exported: the CLI, the self-test and the eval tests reach these through ``pruefung``.
from .pruefung_fall import werkzeugname as werkzeugname
from .pruefung_verlauf import fingerabdruck as fingerabdruck, verlauf_auswerten as verlauf_auswerten
from .pruefung_verlauf import verlauf_lesen as verlauf_lesen

STANDARD_MODELL = "anthropic:claude-sonnet-5-5"
TIMEOUT_SECONDS = 900
MAX_PARALLEL = 3
BEISPIELE = ("beispiel_gut", "beispiel_schlecht")
# USD per million tokens (input, output, cache read, cache write 5 min); checked 2026-12-06 on
# claude.com/pricing. OpenWorker's own table lacks the 5.5 models and then reports no cost.
PRICES = {
    "anthropic:claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "anthropic:claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.50),
    "anthropic:claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}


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
            return candidate.resolve()
    raise Fehler("OpenWorker nicht gefunden. Bitte OpenWorker von https://github.com/andrewyng/openworker "
                 "installieren. Liegt es an einem anderen Ort, den vollständigen Pfad zum Programm openworker "
                 "in der Umgebungsvariablen OPENWORKER_EXE eintragen.")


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


def _key_required(modell: str) -> str:
    variable = "OPENAI_API_KEY" if modell.startswith("openai:") else "ANTHROPIC_API_KEY"
    if not os.environ.get(variable, "").strip():
        raise Fehler(f"Für Prüffälle {variable} in dieser Konsole setzen.")
    return variable


def ausfuehren(spezialist: str, workspace: Path, auftrag: str, out: Path, *, modell: str = STANDARD_MODELL,
               isoliert: bool = True, timeout: int = TIMEOUT_SECONDS) -> dict:
    """One autonomous OpenWorker run; returns its summary plus our cost estimate."""
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    command = [str(openworker()), "run", "--workspace", str(workspace), "--coworker", spezialist,
               "--model", modell, "--approval-mode", "bypass-approvals", "--auto-answer", "--no-web-tools",
               "--timeout-seconds", str(timeout), "--out", str(out), "--prompt", auftrag]
    if isoliert:
        _seed(spezialist, out)
        command += ["--isolated", "--max-iterations", "20", "--max-output-tokens", "8192"]
    config = _mcp_config(spezialist, out, workspace)
    if config:
        command += ["--mcp-config", str(config)]
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG"}
    if isoliert and not (spezialist == "coding-agent" and modell.startswith("ollama:")):
        allowed.add(_key_required(modell))
    if not isoliert:
        allowed.update({"ANTHROPIC_API_KEY", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "COWORKER_STATE_DIR",
                        "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "AZURE_OPENAI_API_KEY",
                        "MISTRAL_API_KEY", "DEEPSEEK_API_KEY", "XAI_API_KEY"})
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    if isoliert:
        home = out / "runtime-home"
        home.mkdir()
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"), str(home)))
    done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          env={**env, "PYTHONUTF8": "1"}, timeout=timeout + 30, check=False)
    summary_file = inside(out, out / "summary.json")
    if not summary_file.is_file():
        raise Fehler(f"OpenWorker hat ohne Ergebnis aufgehört (Code {done.returncode}).")
    try:
        summary = json.loads(bounded_read(summary_file, 2_000_000))
    except (ValueError, RecursionError) as exc:
        raise Fehler("OpenWorker-Ergebnis ist kein gültiges JSON.") from exc
    if not isinstance(summary, dict) or done.returncode != 0 and summary.get("outcome") == "completed":
        raise Fehler(f"OpenWorker-Ergebnis ist widersprüchlich (Code {done.returncode}).")
    for field in ("wall_seconds", "tool_calls_error", "tool_calls_denied", "cost_usd"):
        value = summary.get(field)
        valid = (int, float) if field in ("wall_seconds", "cost_usd") else (int,)
        if type(value) not in valid or not 0 <= value <= 1e9:
            summary[field] = None
    cost = summary["cost_usd"]
    if cost is None:
        cost = kosten(modell, summary.get("tokens"))
    return {**summary, "kosten_usd": cost, "modell": modell}


def _new_folder(root: Path, name: str) -> Path:
    """A fresh run folder; two runs in the same second never share one."""
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{name}-{datetime.now():%Y%m%d-%H%M%S}-", dir=root))


# --- rubric judge ---------------------------------------------------------------------------

def richten(auftrag: str, erwartet: list[dict], workspace: Path, case: Path, *, modell=STANDARD_MODELL) -> dict:
    """Run the rubric judge on every expected file that has one; failures and unjudged kept apart."""
    problems, unjudged, costs = [], [], []
    for item in (i for i in erwartet if bewertet_von_rubrik(i)):
        path = neueste_datei(workspace, item["datei"])
        if path is None:
            continue  # the file check already names the missing file
        referenz = lesen(case / item["referenz"]) if item.get("referenz") else None
        options = {"modell": rubrik.OPENAI_MODELL} if modell.startswith("openai:") else {}
        verdict = rubrik.bewerten(auftrag, item["datei"], lesen(path), [str(k) for k in item.get("rubrik", [])],
                                  referenz, verboten=[str(k) for k in item.get("verboten", [])], **options)
        problems += [f"{item['datei']}: Rubrik nicht erfüllt: {v['kriterium']} ({v['begruendung']})"
                     for v in verdict["verletzt"]]
        if verdict["nicht_bewertet"]:
            unjudged.append(f"{item['datei']}: nicht bewertet: {verdict['nicht_bewertet']}")
        if verdict["tokens"]:
            costs.append(kosten(options.get("modell", f"anthropic:{rubrik.MODELL}"), verdict["tokens"]))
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
    except (Fehler, OSError, ValueError, subprocess.SubprocessError) as exc:
        return {**result, "probleme": [f"Prüfung abgebrochen ({_grund(exc)})"]}


def _auswerten(spec: dict, case: Path, out: Path, workspace: Path, auftrag: str, summary: dict) -> dict:
    """Files, tool calls, budgets and rubric of one finished run."""
    problems = [] if summary.get("outcome") == "completed" else [f"Lauf: {summary.get('outcome')} "
                                                                 f"{summary.get('error') or ''}".strip()]
    problems += bewerten(spec["erwartet"], workspace)
    if not problems and case.parent.parent.name == "coding-agent":
        from .coding import muster_pruefen
        problems += muster_pruefen(case, workspace)
    problems += werkzeug_probleme(spec, werkzeugaufrufe(out / "lauf"))
    problems += _budget_probleme(spec, summary.get("wall_seconds"), summary.get("kosten_usd"))
    costs = [summary.get("kosten_usd")]
    judged = richten(auftrag, spec["erwartet"], workspace, case, modell=summary.get("modell", STANDARD_MODELL))
    if any(bewertet_von_rubrik(item) for item in spec["erwartet"]):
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
    _key_required(modell)
    openworker()
    if spezialist == "coding-agent":
        from .sandbox import check
        check()
    specs = [(case, fall(case)) for case in cases]  # a broken eval.yaml stops before any paid run
    root = ziel or Path(tempfile.gettempdir()) / "agentkit-pruefung"
    results = []
    for case, spec in specs:
        runs = _parallel(lambda: _einzellauf(spezialist, case, spec, root, modell), wiederholungen)
        if verlauf:
            _verlauf_versuchen(spezialist, case, modell, runs)
        results.append(_zusammenfassen(spezialist, case, runs))
    return results


def _verlauf_versuchen(spezialist: str, case: Path, modell: str, runs: list[dict]) -> None:
    """The runs are paid for already: a history that cannot be written only warns."""
    try:
        verlauf_schreiben(spezialist, case, modell, runs)
    except OSError as exc:
        print(f"Warnung: Verlauf nicht geschrieben ({verlauf_datei()}): {exc.strerror or exc}", file=sys.stderr)


# --- calibration ----------------------------------------------------------------------------

def kalibrierbar(spezialist: str, nur: str | None = None) -> list[Path]:
    """Cases with a rubric and both calibration examples."""
    return [case for case in faelle(spezialist) if nur in (None, case.name)
            and any(bewertet_von_rubrik(item) for item in fall(case)["erwartet"])
            and all((case / example).is_dir() for example in BEISPIELE)]


def kalibrieren(spezialist: str, nur: str | None = None, *, modell=STANDARD_MODELL) -> list[dict]:
    """Run only the rubric judge on beispiel_gut (must pass) and beispiel_schlecht (must fail)."""
    cases = kalibrierbar(spezialist, nur)
    if not cases:
        raise Fehler(f"Kein Prüffall von {spezialist} hat eine Rubrik und {' und '.join(BEISPIELE)}.")
    _key_required(modell)
    results = []
    for case in cases:
        spec = fall(case)
        for example in BEISPIELE:
            folder = case / example
            judged = richten(spec["auftrag"].replace("{ordner}", str(folder)), spec["erwartet"], folder, case, modell=modell)
            should_pass = example == "beispiel_gut"
            agrees = not judged["nicht_bewertet"] and (not judged["probleme"]) == should_pass
            results.append({"spezialist": spezialist, "fall": case.name, "beispiel": example,
                            "soll_bestehen": should_pass, "stimmt": agrees, **judged})
    return results


# --- real data ------------------------------------------------------------------------------

ABGEBROCHEN = "abgebrochen"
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


def _freigabe(ordner: Path) -> Path:
    folder = ordner.resolve()
    if not folder.is_dir():
        raise Fehler(f"Ordner fehlt: {folder}")
    allowed = Path(os.environ.get("AGENTKIT_LAUFORDNER", "").strip())
    if not allowed.is_absolute() or allowed.resolve() != folder or folder == folder.parent:
        raise Fehler("Unbeaufsichtigter Lauf gesperrt. OpenWorker mit Freigaben verwenden oder "
                     "AGENTKIT_LAUFORDNER auf genau diesen Testordner setzen.")
    if (folder / "STOP").exists() or (folder / "STOP").is_symlink():
        raise Fehler("Lauf gestoppt (STOP-Datei).")
    return folder


def lauf(spezialist: str, ordner: Path, auftrag: str, *, modell: str = STANDARD_MODELL) -> dict:
    return _freigegebener_lauf(spezialist, _freigabe(ordner), auftrag, modell=modell)


def _freigegebener_lauf(spezialist: str, ordner: Path, auftrag: str, *, modell: str = STANDARD_MODELL) -> dict:
    """Autonomous run on real data with this computer's OpenWorker (key, persona, MCP servers).
    Ctrl+C ends it cleanly: the skills go back and the result says ``abgebrochen`` - unless
    OpenWorker had already finished, then its real result is kept."""
    ordner = ordner.resolve()
    if not ordner.is_dir():
        raise Fehler(f"Ordner fehlt: {ordner}")
    spezialisten.manifest(spezialist)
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
    folder = _freigabe(ordner)
    try:
        before = dateistand(folder)
    except KeyboardInterrupt:  # nothing has run yet, so nothing was written
        return Beobachtung({**abgebrochen(), VOLLSTAENDIG: True}, [], False)
    result = lauf(spezialist, ordner, auftrag, modell=modell)
    after, unterbrochen = _abschlussstand(folder)
    written = sorted(p for p, state in after.dateien.items() if before.dateien.get(p) != state)
    return Beobachtung({**result, VOLLSTAENDIG: before.vollstaendig and after.vollstaendig}, written, unterbrochen)


def modellabnahme(modell: str) -> list[dict]:
    """Require the latest batch for each current case to pass three times on the selected model."""
    latest = {(r["spezialist"], r["fall"]): r for r in verlauf_auswerten(verlauf_lesen())}
    report = []
    for name in spezialisten.ids():
        cases = faelle(name)
        if not cases:
            raise Fehler(f"Kein Prüffall für {name}.")
        for case in cases:
            row = latest.get((name, case.name))
            if not row:
                status = "fehlt"
            elif row["modell"] != modell:
                status = "anderes Modell"
            elif not row["serie"] or row["fingerabdruck"] != fingerabdruck(name, case):
                status = "veraltet"
            elif row["bestanden_laeufe"] != row["laeufe"] or row["laeufe"] < 3:
                status = f"{row['bestanden_laeufe']}/{row['laeufe']} bestanden"
                if "REGRESSION" in row["markierungen"]:
                    status += " REGRESSION"
            else:
                status = "OK"
            report.append({"spezialist": name, "fall": case.name, "status": status})
    return report
