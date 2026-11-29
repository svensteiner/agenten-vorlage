"""The Kanzlei-Edition package holds the BMD plugin and nothing that belongs to other products."""

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_kanzlei_edition", ROOT / "scripts" / "build_kanzlei_edition.py")
edition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edition)


class KanzleiEditionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.archive = edition.build(Path(cls._tmp.name))
        with zipfile.ZipFile(cls.archive) as zipped:
            cls.names = set(zipped.namelist())

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_archive_is_named_after_the_plugin_version(self):
        self.assertEqual(f"BMD-Buchungsvorschlag-{edition.version()}.zip", self.archive.name)

    def test_installer_guide_and_bmd_plugin_are_included(self):
        prefix = "BMD-Buchungsvorschlag/"
        for name in ("Installieren.cmd", "ANLEITUNG.md", "pyproject.toml", "THIRD_PARTY_NOTICES.md",
                     "kanzlei/Installieren.ps1", "kanzlei/Buchungsvorschlag.ps1",
                     "cockpit/document_extract.py", "agentkit/kanzlei.py",
                     "agentkit/library/plugins/bmd-buchungsvorschlag/plugin.yaml",
                     "agentkit/library/plugins/bmd-buchungsvorschlag/evals/oktober/kanzleivorgaben.md"):
            self.assertIn(prefix + name, self.names)

    def test_other_products_stay_out(self):
        plugins = {n.split("/")[4] for n in self.names if n.startswith("BMD-Buchungsvorschlag/agentkit/library/plugins/")
                   and n.count("/") > 4}
        self.assertEqual({"bmd-buchungsvorschlag"}, plugins)
        for banned in ("agents/", "deploy/", "docs/", "tests/", "Start-Marketing-Agent", "Start-Coding-Agent",
                       "cockpit/server.py", "__pycache__", ".env"):
            self.assertFalse([n for n in self.names if banned in n], banned)

    def test_staged_folder_is_removed_after_zipping(self):
        self.assertEqual([self.archive], list(Path(self._tmp.name).iterdir()))

    def test_powershell_scripts_carry_a_bom_for_windows_powershell(self):
        # Windows PowerShell 5.1 reads BOM-less files as ANSI and garbles the umlauts.
        for script in ("Installieren.ps1", "Buchungsvorschlag.ps1"):
            self.assertTrue((ROOT / "kanzlei" / script).read_bytes().startswith(b"\xef\xbb\xbf"), script)


if __name__ == "__main__":
    unittest.main()
