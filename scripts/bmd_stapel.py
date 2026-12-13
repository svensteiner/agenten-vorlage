"""Bounded submit for competing BMD workers. Applies to idempotent collection only."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time

from agentkit import pilot
from agentkit.mcp import Fehler, inside


@contextmanager
def _read_guard(path):
    """Keep Windows writers and renames out between the two independent CSV checks."""
    if os.name != "nt":
        # On POSIX this is advisory. Producers must cooperate with the lock.
        import fcntl
        with path.open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            yield
        return
    import ctypes
    from ctypes import wintypes as win
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE]
    create.restype = win.HANDLE
    kernel.CloseHandle.argtypes = [win.HANDLE]
    # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING
    handle = create(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == win.HANDLE(-1).value:
        raise Fehler("CSV in Bearbeitung oder nicht verfügbar. Export abschließen.")
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def erfassen(root: Path, mandant: str, datei: Path) -> dict:
    """Collect one proposal, retrying SQLITE_BUSY twice. Never repeat a human decision."""
    scope = os.environ.get("AGENTKIT_ROOT")
    if scope and root.resolve() != Path(scope).resolve():
        raise Fehler("Abweichender Mandantenordner.")
    if not root.is_absolute() or datei.name != str(datei) or not datei.name:
        raise Fehler("Absoluten Mandantenordner und CSV-Dateinamen im Eingang angeben.")
    initial = None
    for attempt in range(3):
        # The core checks scope, STOP and the file again while holding the write lock.
        folder = pilot._scope(root)
        try:
            with _read_guard(inside(folder, folder / "eingang" / datei)):
                data = pilot._read_proposal(folder, datei)
                if initial is None:
                    initial = data
                elif data != initial:
                    raise Fehler("Export während der Wartezeit geändert. Stapel erneut prüfen.")
                result = pilot.erfassen(folder, mandant, datei)
                if result["digest"] != hashlib.sha256(initial).hexdigest():
                    raise Fehler("Beleg geändert. Prüfregister vor Weiterarbeit abgleichen.")
                return result
        except Fehler as exc:
            cause = exc.__cause__
            if (attempt == 2 or not isinstance(cause, sqlite3.OperationalError)
                    or getattr(cause, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY):
                raise
            time.sleep(0.15 * (attempt + 1))
    raise RuntimeError("Stapel konnte nicht erfasst werden.")


def main(args=None):
    parser = argparse.ArgumentParser(description="BMD-CSV im Eingang prüfen. Keine Buchung oder Entscheidung.")
    parser.add_argument("--ordner", required=True, type=Path)
    parser.add_argument("--mandant", required=True)
    parser.add_argument("datei", type=Path)
    job = parser.parse_args(args)
    try:
        result = erfassen(job.ordner, job.mandant, job.datei)
    except (OSError, Fehler):
        parser.exit(2, "Erfassung gestoppt. Freigabe, STOP, Datei und Register kontrollieren.\n")
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["state"] == "gesperrt" else 0


if __name__ == "__main__":
    raise SystemExit(main())
