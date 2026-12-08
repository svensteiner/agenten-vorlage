"""The command a customer types to start this AgentKit, as shown in every German hint.

Many Windows machines only have the ``py`` launcher on PATH, or a ``python`` that is the Microsoft
Store stub; others have the ``agentkit`` script of a different Python first. The command is
therefore chosen at run time, once, and always starts the interpreter running right now:

1. ``agentkit`` when that script on PATH belongs to this interpreter,
2. ``python -m agentkit`` when ``python`` on PATH is this interpreter,
3. ``py -3 -m agentkit`` when the launcher starts this interpreter,
4. else the full path of this interpreter (quoted for PowerShell unless it is plain).
"""
from __future__ import annotations

import functools
import os
import shlex
import shutil
import subprocess  # nosec B404
import sys
import sysconfig
from pathlib import Path

MODUL = "agentkit"
LAUNCHER = ("py", "-3")
LAUNCHER_TIMEOUT = 10
_BARE = r"\/:._-"  # path characters PowerShell takes literally in a bare command


def _same_file(first: str | Path | None, second: str | Path) -> bool:
    try:
        return first is not None and os.path.samefile(first, second)
    except OSError:
        return False


def _script_dirs() -> list[Path]:
    """Where pip puts the scripts of this interpreter: the normal and the per-user scheme."""
    schemes = [None, f"{os.name}_user"]
    dirs = []
    for scheme in schemes:
        try:
            dirs.append(Path(sysconfig.get_path("scripts", scheme) if scheme else sysconfig.get_path("scripts")))
        except KeyError:  # a platform without a per-user scheme
            continue
    return dirs


def _own_script() -> bool:
    script = shutil.which(MODUL)
    return script is not None and any(_same_file(Path(script).parent, d) for d in _script_dirs())


def _launcher_interpreter() -> str | None:
    """The interpreter ``py -3`` starts, or None when there is no launcher or it fails."""
    launcher = shutil.which(LAUNCHER[0])
    if launcher is None:
        return None
    try:
        done = subprocess.run([launcher, *LAUNCHER[1:], "-c", "import sys; print(sys.executable)"],
                              capture_output=True, text=True, timeout=LAUNCHER_TIMEOUT, check=False)  # nosec B603
    except (OSError, subprocess.SubprocessError):
        return None
    lines = done.stdout.strip().splitlines()
    return lines[-1] if done.returncode == 0 and lines else None


def _plain(executable: str) -> bool:
    """True when PowerShell reads the path as one bare program name (letters, digits and _BARE)."""
    return all(c.isalnum() or c in _BARE for c in executable)


def _full_path(executable: str, windows: bool) -> str:
    if windows:  # PowerShell, where the hints are read: & 'path' with ' doubled, so $ ( ) & stay literal
        if _plain(executable):
            return f"{executable} -m {MODUL}"
        quoted = executable.replace("'", "''")
        return f"& '{quoted}' -m {MODUL}"
    return f"{shlex.quote(executable)} -m {MODUL}"


def ermitteln() -> str:
    """Determine the start command afresh; see the module docstring for the order."""
    if _own_script():
        return MODUL
    if _same_file(shutil.which("python"), sys.executable):
        return f"python -m {MODUL}"
    if _same_file(_launcher_interpreter(), sys.executable):
        return " ".join(LAUNCHER) + f" -m {MODUL}"
    return _full_path(sys.executable, os.name == "nt")


@functools.lru_cache(maxsize=1)
def befehl() -> str:
    """The start command, computed once per process."""
    return ermitteln()


if __name__ == "__main__":  # the installer: "agentkit.startbefehl beispiel x" prints "<befehl> beispiel x"
    print(" ".join([befehl(), *sys.argv[1:]]))
