"""Code review: a read-only second look at a diff before anyone takes it over.

The worker never sees the repository. The host copies the diff and the current version of
each changed file into a temporary folder and lets the worker write exactly ``review.md``
there. Afterwards the host checks that every finding names a changed file and an existing
line. Files that look like secrets, by name, folder or content, are left out and listed.
"""
from __future__ import annotations

import fnmatch
import os
import re
import tempfile
from pathlib import Path

from . import plugins, usage
from .coding import _git, changed_files
from .contracts import ContractError

PLUGIN = "code-review"
DEFAULT_MODEL = "claude-sonnet-5-5"
JOB = "pruefen"
DIFF = "aenderungen.txt"
FILES = "dateien"
OUTPUT = "review.md"
MAX_DIFF_CHARS = 200_000
MAX_FILE_BYTES = 300_000
MAX_PATH_CHARS = 240  # Windows: longer target paths cannot be written to the copy
SECRET_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.p8", "id_rsa*", "id_ed25519*",
                   "id_ecdsa*", "credentials", "credentials.*", "credentials*.json", "*secret*", ".npmrc",
                   ".pypirc", ".netrc", "_netrc", ".pgpass", ".git-credentials", "*.tfvars", "*.tfstate",
                   "*.kdbx", "*.keystore", "*.jks", "kubeconfig", "*.ovpn")
SECRET_FOLDERS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", "secrets"}
_SECRET_CONTENT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:sk-(?:ant-)?[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,})"
    r"|(?i:\b(?:api[_-]?key|secret|token|passwor[dt]|passwd)\w*[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"'])"
    r"|(?m:^[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*=[^\s$]{8,})")
SEVERITIES = ("hoch", "mittel", "niedrig")
# "- [hoch] a.py:3", "* **[Hoch]** `a.py:3`", "1. [hoch] a.py:3" are all the same finding.
_FINDING = re.compile(r"^[ \t]*(?:[-*+]|\d+\.)[ \t]*\**\[(hoch|mittel|niedrig)\]\**\s*`?([^\s`:]+):(\d+)\b",
                      re.MULTILINE | re.IGNORECASE)
_SEVERITY_LINE = re.compile(r"^.*\[(?:hoch|mittel|niedrig)\].*$", re.MULTILINE | re.IGNORECASE)


def _is_secret(path: str) -> bool:
    parts = path.casefold().split("/")
    return (any(part in SECRET_FOLDERS for part in parts[:-1])
            or any(fnmatch.fnmatch(parts[-1], pattern) for pattern in SECRET_PATTERNS))


def _file_diffs(diff: str) -> dict[str, str]:
    """The combined diff split per file, keyed by the path after ``b/``."""
    chunks = {}
    for chunk in re.split(r"(?m)^(?=diff --git )", diff):
        header = re.match(r"diff --git a/.+? b/(.+)$", chunk, re.MULTILINE)
        if header:
            chunks[header.group(1)] = chunk
    return chunks


def _readable(source: Path) -> bool:
    """A regular file small enough to copy; deleted, linked or oversized ones show in the diff only."""
    return source.is_file() and not source.is_symlink() and source.stat().st_size <= MAX_FILE_BYTES


def _has_secret_content(repo: Path, path: str, diff: str) -> bool:
    source = repo / path
    if _readable(source) and _SECRET_CONTENT.search(source.read_bytes().decode("utf-8", errors="replace")):
        return True
    return bool(_SECRET_CONTENT.search(diff))  # also catches secrets in removed lines


def _repo_root(repo: Path) -> Path:
    repo = repo.resolve()
    if not repo.is_dir():
        raise ContractError(f"Ordner fehlt: {repo}")
    top = Path(_git(repo, "rev-parse", "--show-toplevel").strip())
    if not os.path.samefile(top, repo):
        raise ContractError(f"Bitte den Repository-Ordner angeben: {top}")
    return repo


def collect(repo: Path, basis: str = "HEAD") -> dict:
    """Diff of tracked files against ``basis`` plus untracked files, without secret files."""
    if not re.fullmatch(r"[A-Za-z0-9._/@~^-]{1,200}", basis) or basis.startswith("-"):
        raise ContractError(f"Ungültige Basis: {basis!r}")
    repo = _repo_root(repo)
    _git(repo, "rev-parse", "--verify", "--quiet", basis + "^{commit}")
    names = _git(repo, "diff", "--name-only", "-z", "--no-ext-diff", basis, "--").split("\0")
    paths = sorted({p for p in names if p} | set(changed_files(repo)))
    skipped = [p for p in paths if _is_secret(p)]
    paths = [p for p in paths if p not in skipped]
    if paths:
        per_file = _file_diffs(_git(repo, "diff", "--no-ext-diff", "--no-textconv", basis, "--", *paths))
        by_content = [p for p in paths if _has_secret_content(repo, p, per_file.get(p, ""))]
        skipped += by_content
        paths = [p for p in paths if p not in by_content]
    if not paths:
        raise ContractError(f"Keine Änderungen gegenüber {basis}" + (" (nur Geheimnis-Dateien)." if skipped else "."))
    diff = _git(repo, "diff", "--no-ext-diff", "--no-textconv", basis, "--", *paths)
    tracked = set(_git(repo, "ls-files", "-z", "--", *paths).split("\0"))
    new = [p for p in paths if p not in tracked]
    if new:
        diff += "\nNeue, noch nicht versionierte Dateien (vollständig unter dateien/): " + ", ".join(new) + "\n"
    if len(diff) > MAX_DIFF_CHARS:
        raise ContractError(f"Diff zu groß ({len(diff)} Zeichen). Kleinere Änderung oder engere --basis prüfen.")
    return {"repo": repo, "basis": basis, "dateien": paths, "ausgelassen": skipped, "diff": diff}


def prepare(change: dict, workspace: Path) -> dict[str, int]:
    """Write the diff and each changed file's current text; returns line counts per path."""
    (workspace / DIFF).write_text(change["diff"], encoding="utf-8")
    lines = {}
    for path in change["dateien"]:
        source = change["repo"] / path
        if not _readable(source):
            continue
        data = source.read_bytes()
        if b"\0" in data[:8192]:
            continue
        text = data.decode("utf-8", errors="replace")
        target = workspace / FILES / path
        if len(str(target)) > MAX_PATH_CHARS:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        lines[path] = len(text.splitlines())
    return lines


def check(text: str, lines: dict[str, int], changed: list[str]) -> dict:
    """Findings per severity and every finding whose file or line does not exist."""
    findings, invalid = [], []
    for severity, path, line in _FINDING.findall(text):
        path = path.removeprefix(f"{FILES}/").removesuffix(".txt") if path not in changed else path
        finding = {"schwere": severity.casefold(), "datei": path, "zeile": int(line)}
        known = path in changed and (path not in lines or 1 <= int(line) <= lines[path])
        (findings if known else invalid).append(finding)
    parsed = {match.start() for match in _FINDING.finditer(text)}
    for match in _SEVERITY_LINE.finditer(text):  # a finding the host cannot locate is not a pass
        if match.start() not in parsed:
            invalid.append({"schwere": "?", "datei": match.group(0).strip()[:120], "zeile": 0})
    counts = {severity: sum(f["schwere"] == severity for f in findings) for severity in SEVERITIES}
    return {"befunde": findings, "anzahl": counts, "nicht_nachvollziehbar": invalid,
            "keine_befunde": not findings and not invalid and "keine befunde" in text.casefold()}


def run(repo: Path, ziel: str, backend, basis: str = "HEAD") -> dict:
    """Collect the change, let the worker review a copy, then check the findings' locations."""
    from .engine import Engine
    from .write_policy import WritePolicy

    change = collect(repo, basis)
    plugin = plugins.resolve(PLUGIN)
    agent = plugins.materialize(plugin, plugins.home() / "agents" / PLUGIN)
    with tempfile.TemporaryDirectory(prefix="agentkit-review-") as folder:
        workspace = Path(folder)
        lines = prepare(change, workspace)
        engine = Engine(agent, workspace, backend, require_approvals=False, write_policy=WritePolicy([OUTPUT]))
        usage.reset(backend)
        try:
            result = engine.run(plugin.task(JOB, {"ziel": ziel.strip() or "nicht angegeben"}))
        except Exception as exc:  # the review is advisory; report the failure instead of crashing
            result = {"status": "error", "summary": f"{type(exc).__name__}: {exc}"}
        output = workspace / OUTPUT
        text = output.read_text(encoding="utf-8", errors="replace") if output.is_file() else ""
    checked = check(text, lines, change["dateien"])
    # Clean only with a real verdict: located findings or an explicit "Keine Befunde".
    verdict = bool(checked["befunde"]) or checked["keine_befunde"]
    done = result.get("status") == "completed" and verdict
    return {"repo": str(change["repo"]), "basis": basis, "status": result.get("status"),
            "dateien": change["dateien"], "ausgelassen": change["ausgelassen"], "review": text,
            "verbrauch": usage.snapshot(backend),
            **checked, "sauber": done and not checked["anzahl"]["hoch"] and not checked["nicht_nachvollziehbar"]}


def summary(report: dict) -> str:
    """Plain German result: the review text plus what the host verified."""
    counts = report["anzahl"]
    lines = [f"Repository: {report['repo']} (gegen {report['basis']})", f"Lauf: {report['status']}",
             "Geprüft: " + ", ".join(report["dateien"])]
    if report["ausgelassen"]:
        lines.append("Nicht an das Modell gegeben (sieht nach Geheimnis aus): " + ", ".join(report["ausgelassen"]))
    lines += ["", report["review"].strip() or "Kein Review erstellt.", "",
              f"Befunde: {counts['hoch']} hoch, {counts['mittel']} mittel, {counts['niedrig']} niedrig."]
    if report["nicht_nachvollziehbar"]:
        lines.append("ACHTUNG, Stelle existiert nicht: " + ", ".join(
            f"{f['datei']}:{f['zeile']}" if f["zeile"] else f"nicht lesbar: {f['datei']}"
            for f in report["nicht_nachvollziehbar"]))
    if report["sauber"]:
        lines.append("Keine schweren Befunde.")
    elif report["status"] != "completed" and not report["review"].strip():
        lines.append("Review nicht abgeschlossen; bitte erneut starten.")
    else:
        lines.append("Vor Übernahme die Befunde klären.")
    lines.append(usage.describe(report.get("verbrauch")))
    return "\n".join(lines)
