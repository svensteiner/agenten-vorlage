"""Create the AI Studio test shop offline. Only Git and the Python standard library are required."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

SHOP = """def rabatt(betrag):
    return 10 if betrag > 100 else 0
"""
BASIS = """from shop import rabatt


def test_bestehende_rabatte():
    assert rabatt(20) == 0
    assert rabatt(150) == 10
"""
TASK = ("Ab genau 100 Euro gibt es 10 Euro Rabatt, darunter 0. "
        "Erstelle drei getrennte Tests für 99, 100 und 101 Euro.")


def create_shop(target: Path) -> Path:
    git = shutil.which("git")
    if not git:
        raise ValueError("Für den Testshop wird Git benötigt. Bitte Git installieren und erneut starten.")
    # Ignore ambient Git directories, identity, templates, hooks, signing and global filters.
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0")
    folder = target.expanduser().absolute()
    try:
        folder.mkdir()
    except FileExistsError:
        raise ValueError("Das Ziel existiert bereits. Bitte einen neuen Ordnernamen wählen.") from None
    folder = folder.resolve(strict=True)

    def run(*args):
        return subprocess.run([git, "-c", "core.hooksPath=.git/disabled-hooks", "-c", "core.fsmonitor=false",
                               *args], cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=15, check=True).stdout

    run("init", "--quiet", "--initial-branch=main", "--template=")
    (folder / "tests").mkdir()
    with (folder / "shop.py").open("x", encoding="utf-8", newline="\n") as f:
        f.write(SHOP)
    with (folder / "tests/test_basis.py").open("x", encoding="utf-8", newline="\n") as f:
        f.write(BASIS)
    run("add", "--", "shop.py", "tests/test_basis.py")
    run("-c", "user.name=AgentKit", "-c", "user.email=demo@example.invalid", "commit", "--quiet",
        "--no-gpg-sign", "-m", "Testshop mit bestehender Rabattregel")
    if run("status", "--porcelain", "-z"):
        raise ValueError("Der Testshop enthält unerwartete Änderungen. Bitte vor dem Einsatz prüfen.")
    return folder


def instructions(folder: Path) -> str:
    quoted = str(folder).replace("'", "''")
    args = (f"code '{quoted}' --auftrag '{TASK}' --dateien 'shop.py,tests/test_rabatt.py' "
            "--tests tests --modell anthropic:claude-sonnet-5-5")
    return (
        f"Testshop angelegt in {folder}\n"
        "Ein lokaler Git-Stand mit einem Bestandstest. Kein Modellaufruf.\n"
        "Vor dem ersten Auftrag die Docker-Testumgebung gemäß docs/CODING-AGENT.md einrichten.\n"
        "Nur einen der folgenden PowerShell-Befehle ausführen. Der Modellaufruf ist kostenpflichtig "
        "und übermittelt den Beispielcode an Anthropic.\n\n"
        f"Windows-Paket\n.\\AgentKit.cmd {args}\n\n"
        f"Python-Installation\npython -m agentkit {args}\n\n"
        "Im bericht.json muss der neue Test bei 100 Euro zuerst scheitern. "
        "Nach der Änderung sollen alle vier Tests bestehen. Die Änderung in vorschlag.patch prüfen."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Lokalen Testshop ohne Modellaufruf anlegen.")
    parser.add_argument("ziel", type=Path, help="Neuer lokaler Ordner in einem bestehenden Verzeichnis")
    try:
        folder = create_shop(parser.parse_args().ziel)
    except subprocess.SubprocessError:
        print("Git konnte den Testshop nicht einrichten. Git und den Zielordner prüfen.", file=sys.stderr)
        return 1
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Testshop konnte nicht angelegt werden. {exc}", file=sys.stderr)
        return 1
    print(instructions(folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
