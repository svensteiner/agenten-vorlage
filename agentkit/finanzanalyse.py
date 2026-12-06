"""Finanzanalyse: balance sheet and income statement in, a checked management memo out.

The client folder holds ``zahlen.csv`` (see ``kennzahlen``) and optionally ``hinweise.md``
with the CFO's notes. The program computes every ratio itself and writes ``kennzahlen.md``
into a fresh result folder; the worker may write exactly one file there, ``memo.md``.
Afterwards every number in the memo is compared against the data again (see ``memo_check``).
"""
from __future__ import annotations

import shutil
from datetime import date, datetime
from pathlib import Path

from . import kennzahlen, memo_check, plugins, usage
from .contracts import ContractError

PLUGIN = "finanzanalyse"
# Same default as the Kanzlei-Edition: figures for management need the stronger model.
DEFAULT_MODEL = "claude-sonnet-5-5"
JOB = "memo"
ZAHLEN = "zahlen.csv"
HINWEISE = "hinweise.md"
TABLE = "kennzahlen.md"
MEMO = "memo.md"
RESULTS = "Analyse"
PROTOCOL = ".protokoll"
LOCK = ".agentkit.lock"
# Working files of the agent; a memo for management must not mention them.
INTERNAL = ("STATUS.md", "SOUL.md", "AGENTS.md", "check_finanz_memo", ".protokoll")


def last_year(today: date | None = None) -> str:
    return str((today or date.today()).year - 1)


def compute(folder: Path, unternehmen: str, jahr: str) -> tuple[dict, str]:
    """Ratios and the Markdown table, or a ContractError listing every input problem."""
    source = folder / ZAHLEN
    if not source.is_file():
        raise ContractError(f"{ZAHLEN} fehlt in {folder}. Vorlage: docs/FINANZANALYSE.md")
    result = kennzahlen.analyse(kennzahlen.decode_text(source.read_bytes()))
    if result["problems"]:
        raise ContractError(f"{ZAHLEN} prüfen:\n- " + "\n- ".join(result["problems"]))
    return result, kennzahlen.report(result, unternehmen, jahr)


def run(folder: Path, unternehmen: str, jahr: str, backend, *, now: datetime | None = None) -> dict:
    """Compute, run the memo worker with one writable file, then check the memo's numbers."""
    from .engine import Engine
    from .write_policy import WritePolicy

    folder = folder.resolve()
    if not unternehmen.strip():
        raise ContractError("Unternehmen fehlt.")
    if not (jahr.isascii() and jahr.isdigit() and len(jahr) == 4):
        raise ContractError("Geschäftsjahr als JJJJ angeben, z. B. 2026.")
    result, table = compute(folder, unternehmen, jahr)  # input errors cost no model call
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    workspace = folder / RESULTS / f"{jahr}_{stamp}"
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise ContractError(f"{workspace} gibt es schon; in einer Sekunde erneut starten.") from exc
    shutil.copyfile(folder / ZAHLEN, workspace / ZAHLEN)
    (workspace / TABLE).write_text(table, encoding="utf-8")
    notes = (folder / HINWEISE).is_file()
    if notes:
        shutil.copyfile(folder / HINWEISE, workspace / HINWEISE)
    plugin = plugins.resolve(PLUGIN)
    # Run checkpoints hold the client's figures: keep them in the client's folder.
    agent = plugins.materialize(plugin, folder / RESULTS / PROTOCOL)
    engine = Engine(agent, workspace, backend, require_approvals=False, write_policy=WritePolicy([MEMO]))
    usage.reset(backend)
    try:
        outcome = engine.run(plugin.task(JOB, {"unternehmen": unternehmen.strip(), "jahr": jahr}))
    except Exception as exc:  # kennzahlen.md is still useful; report instead of crashing
        outcome = {"status": "error", "summary": f"{type(exc).__name__}: {exc}"}
    (workspace / LOCK).unlink(missing_ok=True)  # the result folder holds only what the client reads
    memo = workspace / MEMO
    hint_text = kennzahlen.decode_text((workspace / HINWEISE).read_bytes()) if notes else ""
    text = memo.read_text(encoding="utf-8", errors="replace") if memo.is_file() else ""
    unknown = memo_check.check(text, result, hint_text) if text else []
    internal = [name for name in INTERNAL if name in text]
    now_ratios = result["kennzahlen"]["aktuell"]
    return {"ordner": str(workspace), "status": outcome.get("status"), "hinweise": notes,
            "bericht": str(outcome.get("summary") or "")[:1500],
            "eigenkapitalquote": kennzahlen.format_one(now_ratios["eigenkapitalquote"])
            if now_ratios["eigenkapitalquote"] is not None else None,
            "jahresergebnis": kennzahlen.format_eur(now_ratios["jahresergebnis"]),
            "urg_vermutung": result["urg"]["reorganisationsbedarf_vermutet"], "verbrauch": usage.snapshot(backend),
            "memo": {"vorhanden": memo.is_file(), "unbelegte_zahlen": unknown, "interna": internal,
                     "bestanden": memo.is_file() and not unknown and not internal}}


def summary(report: dict) -> str:
    """Plain German result for the CFO at the desk."""
    memo = report["memo"]
    lines = [f"Ergebnis: {report['ordner']}", f"Lauf: {report['status']}",
             f"Jahresergebnis {report['jahresergebnis']} EUR, Eigenkapitalquote "
             f"{report['eigenkapitalquote'] or '–'} %."]
    if report["urg_vermutung"]:
        lines.append("ACHTUNG: Vermutung eines Reorganisationsbedarfs nach § 22 URG (siehe kennzahlen.md).")
    if not report["hinweise"]:
        lines.append(f"Hinweis: {HINWEISE} fehlt; Ursachen stehen im Memo als offen.")
    if not memo["vorhanden"]:
        lines.append("Kein Memo erstellt. Kennzahlen stehen trotzdem in kennzahlen.md.")
    elif memo["bestanden"]:
        lines.append("memo.md geprüft: jede Zahl stammt aus den Daten. Vor Weitergabe lesen.")
    else:
        lines.append("memo.md NICHT weitergeben:")
        lines += [f"  - Zahl nicht aus den Daten belegt: {number}" for number in memo["unbelegte_zahlen"]]
        lines += [f"  - Interne Arbeitsdatei erwähnt: {name}" for name in memo["interna"]]
    lines.append(usage.describe(report.get("verbrauch")))
    return "\n".join(lines)
