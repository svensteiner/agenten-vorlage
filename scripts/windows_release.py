"""Package an audited wheel, AI Studio document, launcher and pinned offline dependencies."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import subprocess
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile

from scripts.check_wheel import check

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(wheel: Path, dependencies: Path, pdf: Path, output: Path):
    check(wheel)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if wheel.name != f"company_agentkit-{version}-py3-none-any.whl":
        raise ValueError("Versionskonflikt im Wheel")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    pages = pdf.read_bytes()
    if not pages.startswith(b"%PDF-"):
        raise ValueError("Keine PDF-Datei")
    files = {"AgentKit.pdf": pages, wheel.name: wheel.read_bytes()}
    for line in (SCRIPTS / "windows-wheels.sha256").read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        if Path(name).name != name or not name.endswith(".whl"):
            raise ValueError("Ungültiges Wheel")
        data = (dependencies / name).read_bytes()
        if digest(data) != expected:
            raise ValueError(f"Prüfsumme falsch für {name}")
        files[f"wheels/{name}"] = data
    for name in ("README.md", "THIRD_PARTY_NOTICES.md", "scripts/benchmark_code.py", "scripts/pruefe_betrieb.py",
                 "scripts/pruefe_openworker_start.py",
                 "docs/BAUKASTEN.md", "docs/CODING-AGENT.md", "docs/FINANZANALYSE.md",
                 "docs/OPENWORKER.md", "docs/PILOT-SCHUTZ.md", f"docs/ABNAHME-{version}.md"):
        files[name] = (ROOT / name).read_bytes()
    for name in ("AgentKit.cmd", "windows_start.py"):
        files[name] = (SCRIPTS / name).read_bytes()
    files["START.md"] = (SCRIPTS / "windows_start.md").read_text(encoding="utf-8").replace(
        "{version}", version).replace("{commit}", sha).encode()
    files["SHA256SUMS.txt"] = "".join(f"{digest(data)}  {name}\n" for name, data in files.items()).encode("ascii")
    with ZipFile(output, "x", ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr("AgentKit/" + name, data)
    with ZipFile(output) as archive:
        if archive.testzip() is not None or any(archive.read("AgentKit/" + name) != data for name, data in files.items()):
            raise ValueError("Fehler beim Öffnen des ZIP")
    print(f"{output.name}  {digest(output.read_bytes())}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("wheel", "dependencies", "pdf", "output"):
        parser.add_argument(arg, type=Path)
    build(**vars(parser.parse_args()))
