"""Build the portable Windows desk separately from the OpenWorker distribution."""
from __future__ import annotations

import hashlib
from importlib.metadata import distribution
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]


def build(output):
    if sys.platform != "win32" or output.exists():
        raise ValueError("Für Windows x64 ein neues ZIP-Ziel angeben.")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
                        "--noupx", "--log-level", "WARN", "--name", "Forderungsagent",
                        "--distpath", str(target / "release"), "--workpath", str(target / "work"),
                        "--specpath", tmp, "--paths", str(ROOT),
                        "--exclude-module", "yaml", "--exclude-module", "numpy",
                        "--exclude-module", "setuptools", str(ROOT / "betrieb" / "start.py")],
                       cwd=ROOT, timeout=360, check=True)
        directory = target / "release" / "Forderungsagent"
        executable = directory / "Forderungsagent.exe"
        subprocess.run([str(executable), "--selbsttest"], cwd=directory, check=True, timeout=60)
        runtime = Path(sys.base_prefix)
        pyinstaller = distribution("pyinstaller")
        copying = next(f for f in pyinstaller.files if f.name == "COPYING.txt")
        for file, origin in {
            "Python-Lizenz.txt": runtime / "LICENSE.txt",
            "Tcl-Tk-Lizenz.txt": runtime / "tcl" / "tk8.6" / "license.terms",
            "PyInstaller-Lizenz.txt": copying.locate(),
            "pypdf-Lizenz.txt": next(f.locate() for f in distribution("pypdf").files if f.name == "LICENSE"),
            "Arbeitsplatz.html": ROOT / "docs" / "Arbeitsplatz.html",
            "Pilotabnahme.html": ROOT / "docs" / "Pilotabnahme.html",
            "PILOTABNAHME.md": ROOT / "docs" / "PILOTABNAHME.md",
            "IMPORTPROFILE.md": ROOT / "docs" / "IMPORTPROFILE.md",
            "Muster.csv": ROOT / "agentkit/spezialisten/forderungsagent/evals/tagesliste/posten.csv",
        }.items():
            (directory / file).write_bytes(origin.read_bytes())
        files = sorted(f for f in directory.rglob("*") if f.is_file())
        sums = directory / "SHA256SUMS.txt"
        sums.write_text("".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  "
                                f"{f.relative_to(directory).as_posix()}\n" for f in files), encoding="utf-8")
        with ZipFile(output, "x", ZIP_DEFLATED) as bundle:
            for path in [*files, sums]:
                bundle.write(path, path.relative_to(directory.parent))
        with ZipFile(output) as bundle:
            if bundle.testzip() is not None:
                raise RuntimeError("Fehler beim Packen.")
        print(output.name, hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).absolute())
