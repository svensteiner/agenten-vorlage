"""Coding agent: one task in a Git repository, only in the files the operator names.

The worker may write exactly the listed files and run pytest. Afterwards the host checks
without a model what Git sees as changed and runs the named tests itself. Nothing is
committed: the person reads ``git diff`` and decides.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

from . import plugins, usage
from .approvals import INTERNAL_WORKSPACE_SEGMENTS
from .backends import subprocess_environment
from .contracts import ContractError

PLUGIN = "code-aenderung"
# Same default as the Kanzlei-Edition; Haiku is not qualified for unattended edits.
DEFAULT_MODEL = "claude-sonnet-5-5"
JOB = "auftrag"
TEST_TIMEOUT = 900
OUTPUT_TAIL = 4000
LOCK = ".agentkit.lock"
GIT_TAMPERED = ".git (config, hooks oder attributes) verändert, git nicht mehr aufgerufen"


def _git(repo: Path, *args: str) -> str:
    try:
        # Test code may have rewritten .git/config; never let it run commands through Git.
        done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60, check=False,
                              env=subprocess_environment())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContractError(f"git nicht ausführbar: {exc}") from exc
    if done.returncode != 0:
        raise ContractError(f"git {args[0]} fehlgeschlagen: {done.stderr.strip()[:300]}")
    return done.stdout


def changed_files(repo: Path) -> list[str]:
    """Paths Git reports as modified or untracked, without AgentKit's own lock files."""
    entries = _git(repo, "status", "--porcelain=v1", "-z", "-uall").split("\0")
    paths, skip = [], False
    for entry in entries:
        if skip or not entry:
            skip = False
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            skip = True  # the next entry is the rename source
        path = entry[3:]
        if not any(part.casefold() in INTERNAL_WORKSPACE_SEGMENTS for part in path.split("/")):
            paths.append(path)
    return sorted(paths)


def parse_files(value: str) -> list[str]:
    files = sorted({part.strip().replace("\\", "/") for part in value.split(",") if part.strip()})
    if not files:
        raise ContractError("--dateien fehlt: welche Dateien darf der Agent ändern?")
    return files


def preflight(repo: Path) -> Path:
    """The repository root with a clean working tree, so the result is exactly the agent's diff."""
    repo = repo.resolve()
    if not repo.is_dir():
        raise ContractError(f"Ordner fehlt: {repo}")
    top = Path(_git(repo, "rev-parse", "--show-toplevel").strip())
    if not os.path.samefile(top, repo):
        raise ContractError(f"Bitte den Repository-Ordner angeben: {top}")
    dirty = changed_files(repo)
    if dirty:
        raise ContractError("Ungesicherte Änderungen im Repository, erst committen oder stashen: "
                            + ", ".join(dirty[:10]))
    return repo


def git_fingerprint(repo: Path) -> str:
    """Hash of the Git files that can execute commands: config, hooks and info/attributes.
    Git status cannot see changes there, so the host compares them around the run."""
    digest = hashlib.sha256()
    git_dir = repo / ".git"
    candidates = [git_dir / "config", git_dir / "info" / "attributes"]
    if (git_dir / "hooks").is_dir():
        candidates += sorted(p for p in (git_dir / "hooks").rglob("*") if p.is_file())
    for path in candidates:
        if path.is_file():
            digest.update(path.relative_to(git_dir).as_posix().encode() + b"|")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def run_tests(repo: Path, tests: str) -> dict:
    """Run the named tests on the host, independent of what the worker reported."""
    if not (repo / tests).exists():
        return {"pfad": tests, "bestanden": False, "exit_code": None, "ausgabe": "Testpfad nicht gefunden."}
    environment = subprocess_environment()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if (repo / "src").is_dir():
        environment["PYTHONPATH"] = os.pathsep.join(
            value for value in (str(repo / "src"), environment.get("PYTHONPATH", "")) if value)
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--", tests],
                              cwd=repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TEST_TIMEOUT, check=False, env=environment)
    except subprocess.TimeoutExpired:
        return {"pfad": tests, "bestanden": False, "exit_code": None,
                "ausgabe": f"Abbruch nach {TEST_TIMEOUT} Sekunden."}
    output = (done.stdout + "\n" + done.stderr).strip()[-OUTPUT_TAIL:]
    return {"pfad": tests, "bestanden": done.returncode == 0, "exit_code": done.returncode, "ausgabe": output}


def run(repo: Path, auftrag: str, dateien: list[str], tests: str, backend) -> dict:
    """Preflight, run the worker with an exact write allowlist, then check Git and tests."""
    from .engine import Engine
    from .write_policy import WritePolicy

    if not auftrag.strip():
        raise ContractError("Auftrag fehlt.")
    tests = tests.strip().replace("\\", "/") or "tests"
    # Rejects absolute paths, "..", .git and other protected segments. Tests may run because
    # changed_files() below reports every change outside the list and run_tests() repeats them.
    policy = WritePolicy(dateien, allow_tests=True)
    repo = preflight(repo)
    plugin = plugins.resolve(PLUGIN)
    agent = plugins.materialize(plugin, plugins.home() / "agents" / PLUGIN)
    engine = Engine(agent, repo, backend, require_approvals=False, write_policy=policy)
    usage.reset(backend)
    lock = repo / LOCK
    ours = not lock.exists()  # never delete the lock of a run that is still going on
    before = git_fingerprint(repo)
    try:
        result = engine.run(plugin.task(JOB, {"auftrag": auftrag.strip(), "dateien": ", ".join(policy.paths),
                                              "tests": tests}))
    except Exception as exc:  # still report what the worker left in the tree
        result = {"status": "error", "summary": f"{type(exc).__name__}: {exc}"}
    finally:
        # Released when run() returns; it would otherwise be an untracked file in the user's repo.
        if ours:
            lock.unlink(missing_ok=True)
    test = run_tests(repo, tests)
    report = {"repo": str(repo), "status": result.get("status"), "bericht": str(result.get("summary") or ""),
              "erlaubt": list(policy.paths), "tests": test,
              "verbrauch": usage.snapshot(backend)}
    # Checked before any further git call: a rewritten config could run commands through Git.
    if git_fingerprint(repo) != before:
        return {**report, "geaendert": [], "ausserhalb": [GIT_TAMPERED], "diff": "", "bereit": False}
    # After the host's own test run, so its side effects count too.
    changed = changed_files(repo)
    outside = [path for path in changed if path not in policy.paths]
    return {**report, "geaendert": changed, "ausserhalb": outside,
            "diff": _git(repo, "diff", "--stat", "--no-ext-diff", "--no-textconv").strip() if changed else "",
            "bereit": result.get("status") == "completed" and bool(changed) and not outside
            and test["bestanden"]}


def summary(report: dict) -> str:
    """Plain German result for the developer at the desk."""
    test = report["tests"]
    lines = [f"Repository: {report['repo']}", f"Lauf: {report['status']}"]
    if report["bericht"]:
        lines.append("Bericht: " + report["bericht"][:1500])
    lines.append("Geändert: " + (", ".join(report["geaendert"]) or "nichts"))
    if report["ausserhalb"]:
        lines.append("ACHTUNG, außerhalb der Freigabe geändert: " + ", ".join(report["ausserhalb"]))
    lines.append(f"Tests {test['pfad']}: " + ("bestanden" if test["bestanden"] else "NICHT bestanden"))
    if not test["bestanden"]:
        lines.append(test["ausgabe"][-1500:])
    if report["bereit"]:
        lines.append("Bereit zur Durchsicht: git diff ansehen, dann selbst committen.")
    else:
        lines.append("Nicht übernehmen ohne Prüfung. Verwerfen: git checkout -- . und neue Dateien löschen.")
    lines.append(usage.describe(report.get("verbrauch")))
    return "\n".join(lines)
