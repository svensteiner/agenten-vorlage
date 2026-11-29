"""Kanzlei-Edition: one folder of receipts in, a checked BMD import file out.

The firm drops receipts (PDF with text, photo, or text file) into ``<Mandant>\\Belege``.
This module turns each receipt into plain text, runs the ``bmd-buchungsvorschlag`` plugin
in a fresh result folder and checks the import file once more without a model. The worker
may write exactly two files there: ``buchungen.csv`` and ``pruefliste.md``.
"""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

from . import bmd, plugins
from .backends import subprocess_environment
from .contracts import ContractError

PLUGIN = "bmd-buchungsvorschlag"
# Passed both BMD evals on 2026-11-29; the cheaper Haiku default is not yet qualified for booking.
DEFAULT_MODEL = "claude-sonnet-5-5"
JOB = "belege"
OUTPUTS = ("buchungen.csv", "pruefliste.md")
BELEGE = "Belege"
VORGABEN = "kanzleivorgaben.md"
RESULTS = "Ergebnis"
UNREADABLE = "nicht-lesbar.md"
PROTOCOL = ".protokoll"
MAX_BELEG_BYTES = 2 * 1024 * 1024
_TEXT = {".txt", ".md"}
_PDF = {".pdf"}
_IMAGE = {".png", ".jpg", ".jpeg"}
_COCKPIT = Path(__file__).resolve().parents[1] / "cockpit"


def last_month(today: date | None = None) -> str:
    today = today or date.today()
    year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return f"{year}-{month:02d}"


def _extract(script: str, name: str, data: bytes) -> str:
    """Parse untrusted documents in a bounded child process, as the cockpit does."""
    path = _COCKPIT / script
    if not path.is_file():
        raise ContractError(f"{script} fehlt in der Installation.")
    payload = json.dumps({"name": name, "content_base64": base64.b64encode(data).decode("ascii")})
    try:
        done = subprocess.run([sys.executable, "-P", str(path)], input=payload, capture_output=True,
                              text=True, encoding="utf-8", timeout=30, check=False,
                              env=subprocess_environment())
        text = json.loads(done.stdout).get("text") if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        text = None
    if not isinstance(text, str) or not text.strip():
        raise ContractError("kein lesbarer Text")
    return text


def _beleg_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if path.stat().st_size > MAX_BELEG_BYTES:
        raise ContractError("größer als 2 MB")
    data = path.read_bytes()
    if suffix in _TEXT:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("cp1252", errors="replace")
    if suffix in _PDF:
        return _extract("document_extract.py", path.name, data)
    if suffix in _IMAGE:
        return _extract("image_extract.py", path.name, data)
    raise ContractError("Format nicht unterstützt (PDF, JPG, PNG, TXT, MD)")


def prepare(mandant_dir: Path, workspace: Path) -> dict:
    """Copy the firm's rules and every readable receipt as text into the run workspace."""
    source = mandant_dir / BELEGE
    if not source.is_dir():
        raise ContractError(f"Ordner fehlt: {source}. Belege dort ablegen.")
    # Links could pull files from outside the client folder into the model request.
    files = sorted(p for p in source.iterdir() if p.is_file() and not p.is_symlink()
                   and not getattr(p, "is_junction", lambda: False)() and not p.name.startswith("~$"))
    if not files:
        raise ContractError(f"Keine Belege in {source}.")
    target = workspace / "belege"
    target.mkdir(parents=True)
    read, unreadable = [], []
    for path in files:
        try:
            text = _beleg_text(path)
        except (ContractError, OSError, ValueError) as exc:
            unreadable.append({"datei": path.name, "grund": str(exc)})
            continue
        (target / f"{path.name}.md").write_text(f"Quelle: {path.name}\n\n{text}\n", encoding="utf-8")
        read.append(path.name)
    vorgaben = mandant_dir / VORGABEN
    if vorgaben.is_file():
        shutil.copyfile(vorgaben, workspace / VORGABEN)
    if unreadable:
        lines = ["# Nicht gelesene Belege", "",
                 "Diese Dateien hat der Agent nicht gesehen. Bitte als Text-PDF oder Foto nachreichen.", ""]
        lines += [f"- {item['datei']}: {item['grund']}" for item in unreadable]
        (workspace / UNREADABLE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"gelesen": read, "nicht_lesbar": unreadable, "kanzleivorgaben": vorgaben.is_file()}


def run(mandant_dir: Path, mandant: str, periode: str, backend, *, now: datetime | None = None) -> dict:
    """Prepare, run the booking worker, then check its import file without a model."""
    from .engine import Engine
    from .write_policy import WritePolicy

    mandant_dir = mandant_dir.resolve()
    if not mandant.strip():
        raise ContractError("Mandant fehlt.")
    try:
        valid = periode.isascii() and len(periode) == 7 and bool(datetime.strptime(periode, "%Y-%m"))
    except ValueError:
        valid = False
    if not valid:
        raise ContractError("Periode als JJJJ-MM angeben, z. B. 2026-10.")
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    workspace = mandant_dir / RESULTS / f"{periode}_{stamp}"
    workspace.mkdir(parents=True)
    prepared = prepare(mandant_dir, workspace)
    if not prepared["gelesen"]:
        raise ContractError(f"Kein Beleg lesbar; siehe {workspace / UNREADABLE}.")
    plugin = plugins.resolve(PLUGIN)
    # Run checkpoints hold receipt text: keep them in this client's folder, not in the profile.
    agent = plugins.materialize(plugin, mandant_dir / RESULTS / PROTOCOL)
    engine = Engine(agent, workspace, backend, require_approvals=False,
                    write_policy=WritePolicy(list(OUTPUTS)))
    result = engine.run(plugin.task(JOB, {"mandant": mandant, "periode": periode}))
    csv = workspace / OUTPUTS[0]
    check = bmd.check_import(csv.read_text(encoding="utf-8-sig")) if csv.is_file() else None
    return {"ordner": str(workspace), "status": result.get("status"), **prepared,
            "importdatei": {"vorhanden": check is not None,
                            "bestanden": bool(check) and not check["problems"],
                            **(check or {})}}


def summary(report: dict) -> str:
    """Plain German result for the person at the desk."""
    file = report["importdatei"]
    lines = [f"Ergebnis: {report['ordner']}",
             f"Belege gelesen: {len(report['gelesen'])}, nicht lesbar: {len(report['nicht_lesbar'])}"]
    if not report["kanzleivorgaben"]:
        lines.append(f"Hinweis: {VORGABEN} fehlt im Mandantenordner; Kontenplan wird erfragt, nicht geraten.")
    if not file["vorhanden"]:
        lines.append("Keine Importdatei erstellt. Bitte pruefliste.md lesen.")
    elif file["bestanden"]:
        lines.append(f"buchungen.csv geprüft: {file['rows']} Buchungen, Summe brutto {file['betrag_summe']} EUR.")
    else:
        lines.append("buchungen.csv NICHT importieren, Prüfung fehlgeschlagen:")
        lines += [f"  - {problem}" for problem in file["problems"]]
    lines.append("Offene Belege und Rückfragen stehen in pruefliste.md.")
    return "\n".join(lines)
