"""Eval cases of a specialist: load ``eval.yaml`` and check the delivered files and tool calls.

``fall`` validates a case, ``bewerten`` checks the expected files in a workspace, and
``werkzeugaufrufe``/``werkzeug_probleme`` read OpenWorker's trajectory. Nothing here runs a model.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import yaml

from . import bmd, finanzanalyse, spezialisten, uva
from .mcp import Fehler, bounded_read, inside

CHECKS = ("finanz-memo", "bmd-import", "python-syntax")
ZUORDNUNG = "zuordnung.csv"  # office mapping the bmd-import check reads from the workspace
FIELDS = {"datei", "pruefung", "enthaelt", "enthaelt_eins", "enthaelt_nicht", "muster", "max_woerter",
          "rubrik", "verboten", "referenz"}
LISTS = ("enthaelt", "enthaelt_eins", "enthaelt_nicht", "muster", "rubrik", "verboten")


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
    pattern = Path(item["datei"])
    if not pattern.parts or pattern.anchor or ".." in pattern.parts:
        raise Fehler(f"{source}: ungültiger Prüfpfad.")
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
    if referenz is not None and (not bewertet_von_rubrik(item) or not isinstance(referenz, str)
                                 or Path(referenz).name != referenz or not (folder / referenz).is_file()):
        raise Fehler(f"{source}: 'referenz' braucht 'rubrik' oder 'verboten' und muss eine Datei im Fallordner nennen.")
    return item


def bewertet_von_rubrik(item: dict) -> bool:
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

def lesen(path: Path) -> str:
    raw = bounded_read(path, 5_000_000)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def neueste_datei(workspace: Path, name: str) -> Path | None:
    pattern = Path(name)
    if pattern.anchor or ".." in pattern.parts:
        raise Fehler("Prüfdatei liegt außerhalb des Prüfablaufs.")
    workspace = workspace.resolve()
    found = [inside(workspace, p) for p in workspace.glob(name) if p.is_file()]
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
    path = neueste_datei(workspace, name)
    if path is None:
        return [f"{name}: fehlt"]
    content = lesen(path)
    problems = _text_problems(item, name, content)
    if item.get("pruefung") == "python-syntax":
        try:
            ast.parse(content)
        except (SyntaxError, ValueError, RecursionError):
            problems.append(f"{name}: ungültiger Python-Code")
    elif item.get("pruefung") == "finanz-memo":
        result = finanzanalyse.check(path.parent, content)
        problems += [f"{name}: unbelegte Zahl {z}" for z in result["unbelegte_zahlen"]]
        problems += [f"{name}: interner Begriff {b}" for b in result["interne_begriffe"]]
    elif item.get("pruefung") == "bmd-import":
        problems += [f"{name}: {p}" for p in _bmd_problems(content, workspace)]
    return problems


def _bmd_problems(content: str, workspace: Path) -> list[str]:
    """The import check with the office mapping ``zuordnung.csv`` of the workspace, if there is one."""
    mapping = inside(workspace, workspace / ZUORDNUNG)
    try:
        rules = uva.load_mapping({"zuordnung": str(mapping)})[0] if mapping.is_file() else None
    except Fehler as exc:
        return [str(exc)]
    return bmd.check_import(content, rules=rules, strict=True)["problems"]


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
    return isinstance(data, dict) and (bool(data.get("error") or data.get("isError")) or data.get("bestanden") is False)


def werkzeugaufrufe(lauf: Path) -> list[dict] | None:
    """Every tool call in ``trajectory.json`` (ATIF) with whether it succeeded; None when unreadable."""
    try:
        source = inside(lauf, lauf / "trajectory.json")
        steps = json.loads(bounded_read(source, 25_000_000)).get("steps")
    except (OSError, ValueError, AttributeError, RecursionError):
        return None
    if not isinstance(steps, list):
        return None
    calls = []
    for step in steps:
        if not isinstance(step, dict):
            return None
        observation = step.get("observation") or {}
        if not isinstance(observation, dict):
            return None
        items, tools = observation.get("results") or [], step.get("tool_calls") or []
        if not isinstance(items, list) or not isinstance(tools, list):
            return None
        results = {r["source_call_id"]: r["content"] for r in items if isinstance(r, dict)
                   and isinstance(r.get("source_call_id"), str) and r.get("content") is not None}
        for call in tools:
            if not isinstance(call, dict) or not isinstance(call.get("tool_call_id"), str):
                return None
            ident = call["tool_call_id"]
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
    success = [c["name"] for c in calls if c["ok"]]
    for server, first, last in (("finanzanalyse", "kennzahlen_berechnen", "memo_schreiben"),
                                ("finanzanalyse", "liquiditaet_berechnen", "vorschau_schreiben"),
                                ("abschluss", "abgrenzungen_berechnen", "abschluss_schreiben")):
        before, after = [werkzeugname(f"agentkit-{server}/{v}") for v in (first, last)]
        if {before, after} <= set(spec.get("werkzeuge", [])) and {before, after} <= set(success):
            if success.index(before) > success.index(after):
                problems.append(f"Reihenfolge: {first} muss vor {last} erfolgreich sein.")
    for name in spec.get("werkzeuge_nicht", []):
        used = sum(c["name"] == name for c in calls)
        if used:
            problems.append(f"Werkzeug {name}: {used}× aufgerufen, darf nicht vorkommen")
    failed = [c["name"] for c in calls if not c["ok"]]
    if spec.get("keine_fehlaufrufe") and failed:
        problems.append(f"{len(failed)} fehlgeschlagene Werkzeugaufrufe: {', '.join(sorted(set(failed)))}")
    return problems
