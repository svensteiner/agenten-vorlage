"""Lend a specialist's skills to a headless ``lauf`` in OpenWorker's shared ``state/skills``.

Several ``lauf`` processes may run at once: a lock file serialises the changes, a counter file
lists which run borrowed which skill folder, and folders of crashed runs are healed on the next
run. Folders of the user are never touched.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import spezialisten
from .mcp import Fehler

LOCK_NAME = ".agentkit-lauf.lock"
COUNTER_NAME = ".agentkit-lauf.json"
LOCK_STALE_SECONDS = 2 * 60 * 60
LOCK_WAIT_SECONDS = 120
LOCK_POLL_SECONDS = 0.1
# A lauf ends after pruefung.TIMEOUT_SECONDS; an owner this old is dead even if its pid was reused.
OWNER_MAX_AGE_SECONDS = 6 * 60 * 60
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
