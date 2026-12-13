"""History of eval runs: one JSON line per run, read back to find regressions and changed cases."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from . import __version__, spezialisten


def verlauf_datei() -> Path:
    return spezialisten.state_dir() / "agentkit-pruefung" / "verlauf.jsonl"


def fingerabdruck(spezialist: str, case: Path) -> str:
    """Bind the result to the evaluator, tools, bundled inputs, examples and specialist."""
    meta = spezialisten.manifest(spezialist)
    files = [meta["ordner"] / "manifest.md", *spezialisten.PACKAGE.glob("*.py")]
    files += list((spezialisten.PACKAGE / "risiko").glob("*.py"))
    # Other cases and personas have no bearing on the current example. Shared rule tables do.
    files += [f for f in case.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    files += [f for f in spezialisten.SKILLS.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.as_posix()):
        content = path.read_bytes()
        if path.suffix in {".md", ".txt", ".yaml", ".py", ".csv", ".xml", ".json"}:
            content = content.replace(b"\r\n", b"\n")
        digest.update(path.relative_to(spezialisten.PACKAGE).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(content).digest())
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
    base = {"serie": uuid4().hex, "zeit": datetime.now().isoformat(timespec="seconds"), "version": __version__, "git_sha": _git_sha(),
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


def _serie(entry: dict) -> tuple:
    if not entry.get("serie"):
        return (entry["zeit"],)  # legacy entries can be displayed but cannot qualify for release
    return (entry["serie"], entry.get("modell"), entry["fingerabdruck"])


def verlauf_auswerten(entries: list[dict]) -> list[dict]:
    """Per case the latest batch of runs, marked REGRESSION (it failed where the batch before
    passed) and NEU (prompt, skills or eval changed since the batch before)."""
    cases: dict[tuple[str, str], list[list[dict]]] = {}
    for entry in entries:
        batches = cases.setdefault((entry["spezialist"], entry["fall"]), [])
        if not batches or _serie(batches[-1][0]) != _serie(entry):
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
                       "serie": latest[-1].get("serie"),
                       "modell": latest[-1].get("modell"), "fingerabdruck": latest[-1]["fingerabdruck"],
                       "bestanden_laeufe": passed, "laeufe": len(latest), "markierungen": marks})
    return report
