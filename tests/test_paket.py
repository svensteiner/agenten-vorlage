"""The wheel a customer installs: built from a clean copy, it must hold every packaged file.

A customer never sees this repository, only what pip installs from the GitHub archive. A skill,
CSV or eval file that is left out of the package data would make a specialist fail only there.
"""

import importlib.metadata
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from agentkit import pruefung, spezialisten

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "agentkit"
BUILD_TIMEOUT = 600
# Windows without long path support stops at 259 characters. pip builds the GitHub archive under
# C:\Users\<name>\AppData\Local\Temp\pip-req-build-<8>\build\bdist.win-amd64\wheel\ (about 100
# characters for a 20-letter user name); every path inside the package has to fit behind that.
# 135 leaves room for user names up to about 35 letters (or a Temp folder moved a little deeper).
MAX_PAKETPFAD = 135
_IGNORIERT = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")


def _source_files() -> set[str]:
    """Every file below agentkit/ as a wheel name, without byte code."""
    names = set()
    for path in (ROOT / PACKAGE).rglob("*"):
        relative = path.relative_to(ROOT)
        if path.is_file() and "__pycache__" not in relative.parts and path.suffix not in (".pyc", ".pyo"):
            names.add(relative.as_posix())
    return names


def _pinned_backend_installed() -> bool:
    """True if the installed setuptools is the version pyproject.toml requires (old ones fail)."""
    pin = re.search(r'"setuptools==([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    try:
        return bool(pin) and importlib.metadata.version("setuptools") == pin.group(1)
    except importlib.metadata.PackageNotFoundError:
        return False


def _build_wheel(target: Path) -> Path:
    """Build from a fresh copy, so a stale build/ folder of the checkout cannot add files."""
    source = target / "quelle"
    source.mkdir()
    shutil.copy2(ROOT / "pyproject.toml", source / "pyproject.toml")
    shutil.copytree(ROOT / PACKAGE, source / PACKAGE, ignore=_IGNORIERT)
    command = [sys.executable, "-m", "pip", "wheel", str(source), "--no-deps", "--quiet",
               "--disable-pip-version-check", "--wheel-dir", str(target / "dist")]
    if _pinned_backend_installed():  # offline only with exactly the backend pyproject.toml pins
        command.append("--no-build-isolation")
    result = subprocess.run(command, timeout=BUILD_TIMEOUT, capture_output=True, text=True)  # nosec B603
    if result.returncode:
        raise AssertionError(f"pip wheel failed:\n{result.stdout}\n{result.stderr}")
    return next((target / "dist").glob("*.whl"))


class PfadlaengeTests(unittest.TestCase):
    """Fast check on the source tree; PaketTests repeats it on the built wheel."""

    def test_source_paths_fit_into_a_windows_install_without_long_path_support(self):
        too_long = sorted(n for n in _source_files() if len(n) > MAX_PAKETPFAD)
        self.assertEqual([], too_long, f"Pfad kürzen, höchstens {MAX_PAKETPFAD} Zeichen")


class PaketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        wheel = _build_wheel(Path(cls._tmp.name))
        with zipfile.ZipFile(wheel) as archive:
            cls.names = {n for n in archive.namelist() if n.startswith(PACKAGE + "/")}
            cls.entry_points = next(archive.read(n).decode("utf-8") for n in archive.namelist()
                                    if n.endswith(".dist-info/entry_points.txt"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_every_file_of_the_package_is_in_the_wheel(self):
        missing = sorted(_source_files() - self.names)
        self.assertEqual([], missing)

    def test_nothing_but_the_package_files_is_in_the_wheel(self):
        self.assertEqual([], sorted(self.names - _source_files()))

    def test_skills_manifests_and_eval_cases_are_complete(self):
        for name in spezialisten.ids():
            self.assertIn(f"{PACKAGE}/spezialisten/{name}/manifest.md", self.names)
            for skill in spezialisten.manifest(name).get("skills", []):
                self.assertIn(f"{PACKAGE}/skills/{skill}/SKILL.md", self.names, f"{name}: {skill}")
            for case in pruefung.faelle(name):
                self.assertIn(f"{PACKAGE}/spezialisten/{name}/evals/{case.name}/eval.yaml", self.names)
        self.assertTrue(any(n.endswith(".csv") for n in self.names))

    def test_command_is_installed(self):
        self.assertIn("agentkit = agentkit.cli:main", self.entry_points)

    def test_paths_fit_into_a_windows_install_without_long_path_support(self):
        too_long = sorted(n for n in self.names if len(n) > MAX_PAKETPFAD)
        self.assertEqual([], too_long, f"Pfad kürzen, höchstens {MAX_PAKETPFAD} Zeichen")


if __name__ == "__main__":
    unittest.main()
