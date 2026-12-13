"""Package an audited wheel, AI Studio document, launcher and pinned offline dependencies."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import subprocess
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile

from scripts.check_wheel import check

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_head(sha: str, inputs: dict[str, bytes]):
    """Compare exactly the inputs used, including the wheel payload, with the advertised commit."""
    snapshot = subprocess.check_output(["git", "archive", "--format=zip", sha], cwd=ROOT)
    with ZipFile(io.BytesIO(snapshot)) as archive:
        tracked = {name for name in archive.namelist() if name.startswith("agentkit/") and not name.endswith("/")}
        if tracked != {name for name in inputs if name.startswith("agentkit/")}:
            raise ValueError("Paketdateien stimmen nicht mit dem Git-Commit überein.")
        for name, data in inputs.items():
            if name not in archive.namelist():
                raise ValueError(f"Datei fehlt im Git-Commit: {name}")
            original = archive.read(name)
            if original == data:
                continue
            if b"\x00" not in original and Path(name).suffix.lower() != ".pdf":
                if original.replace(b"\r\n", b"\n") == data.replace(b"\r\n", b"\n"):
                    continue
            raise ValueError(f"Datei weicht vom Git-Commit ab: {name}")


def build(wheel: Path, dependencies: Path, pdf: Path, output: Path):
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    inputs = {}

    def source(name):
        inputs[name] = (ROOT / name).read_bytes()
        return inputs[name]

    version = tomllib.loads(source("pyproject.toml").decode())["project"]["version"]
    source("scripts/check_wheel.py")
    source("scripts/windows_release.py")
    product = check(wheel)
    with ZipFile(io.BytesIO(product)) as package:
        inputs.update({n: package.read(n) for n in package.namelist() if n.startswith("agentkit/")})
    pages = pdf.read_bytes()
    if not pages.startswith(b"%PDF-") or pages != source("docs/AgentKit.pdf"):
        raise ValueError("PDF stimmt nicht mit der Produktunterlage im Quellstand überein.")
    files = {"AgentKit.pdf": pages, wheel.name: product}
    for line in source("scripts/windows-wheels.sha256").decode("ascii").splitlines():
        expected, name = line.split("  ", 1)
        if Path(name).name != name or not name.endswith(".whl"):
            raise ValueError("Ungültiges Wheel")
        data = (dependencies / name).read_bytes()
        if digest(data) != expected:
            raise ValueError(f"Prüfsumme falsch für {name}")
        files[f"wheels/{name}"] = data
    for name in ("README.md", "THIRD_PARTY_NOTICES.md", "scripts/benchmark_code.py", "scripts/pruefe_betrieb.py",
                 "scripts/pruefe_openworker_start.py", "scripts/shop_demo.py", "scripts/abnahme_testdaten.py",
                 "scripts/bmd_stapel.py",
                 "scripts/Forderungen-planen.ps1", "scripts/Forderungen-verlauf.ps1", "docs/FORDERUNGEN.md",
                 "docs/Arbeitsplatz.html", "docs/IMPORTPROFILE.md", "docs/PILOTABNAHME.md", "docs/Pilotabnahme.html",
                 "docs/ROLLEN.md", "docs/BENCHMARK.md", "docs/RISIKO.md",
                 "docs/BAUKASTEN.md", "docs/CODING-AGENT.md", "docs/FINANZANALYSE.md",
                 "docs/OPENWORKER.md", "docs/PILOT-SCHUTZ.md", f"docs/ABNAHME-{version}.md"):
        files[name] = source(name)
    for example in ("eingang.xml", "lieferant.json", "auftrag.json", "ausgangsrechnung.json"):
        files["muster/" + example] = source("tests/fixtures/risiko/" + example)
    files["muster/posten.csv"] = inputs["agentkit/spezialisten/forderungsagent/evals/tagesliste/posten.csv"]
    for name in ("AgentKit.cmd", "windows_start.py"):
        files[name] = source("scripts/" + name)
    files["START.md"] = source("scripts/windows_start.md").decode().replace(
        "{version}", version).replace("{commit}", sha).encode()
    verify_head(sha, inputs)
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
