"""Build the Kanzlei-Edition: only the BMD booking plugin, an installer and a short guide.

Usage: python scripts/build_kanzlei_edition.py [--out dist]
Writes dist/BMD-Buchungsvorschlag-<version>.zip. Marketing, coding and other plugins,
the cockpit web app, deployment files and evidence stay out of the package.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
NAME = "BMD-Buchungsvorschlag"
PLUGIN = "bmd-buchungsvorschlag"
PLUGINS = Path("agentkit/library/plugins")
# Each entry is copied from the repo to the same place in the package, except where mapped.
FILES = {
    "pyproject.toml": "pyproject.toml",
    "THIRD_PARTY_NOTICES.md": "THIRD_PARTY_NOTICES.md",
    "kanzlei/ANLEITUNG.md": "ANLEITUNG.md",
    "kanzlei/Installieren.cmd": "Installieren.cmd",
    "kanzlei/Installieren.ps1": "kanzlei/Installieren.ps1",
    "kanzlei/Buchungsvorschlag.ps1": "kanzlei/Buchungsvorschlag.ps1",
    # Receipt parsing runs in a child process; only these three cockpit files are needed.
    "cockpit/document_extract.py": "cockpit/document_extract.py",
    "cockpit/image_extract.py": "cockpit/image_extract.py",
    "cockpit/image_ocr.ps1": "cockpit/image_ocr.ps1",
}
_SKIP = shutil.ignore_patterns("__pycache__", "*.pyc")


def version() -> str:
    manifest = yaml.safe_load((ROOT / PLUGINS / PLUGIN / "plugin.yaml").read_text(encoding="utf-8"))
    return str(manifest["version"])


def stage(target: Path) -> Path:
    """Copy the package tree into target/<NAME>; returns that folder."""
    folder = target / NAME
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(ROOT / "agentkit", folder / "agentkit", ignore=_SKIP)
    for plugin in (folder / PLUGINS).iterdir():
        if plugin.is_dir() and plugin.name != PLUGIN:
            shutil.rmtree(plugin)
    for source, destination in FILES.items():
        (folder / destination).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / source, folder / destination)
    return folder


def build(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    folder = stage(out)
    archive = out / f"{NAME}-{version()}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zipped.write(path, path.relative_to(out).as_posix())
    shutil.rmtree(folder)
    return archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    archive = build(parser.parse_args(argv).out)
    print(archive)
    return 0


if __name__ == "__main__":
    sys.exit(main())
