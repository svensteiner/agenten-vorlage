"""Exercise the stand-alone shop, guide and the actual isolated regression workflow."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agentkit import beispiel, coding, spezialisten

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "shop_demo.py"


class ShopDemoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.shop = self.base / "Bäcker's Shop"

    def run_demo(self, **env):
        return subprocess.run([sys.executable, "-I", "-X", "utf8", SCRIPT, self.shop],
                              cwd=self.base, capture_output=True, encoding="utf-8",
                              env={**os.environ, **env}, timeout=45)

    def test_isolated_git_and_ready_to_copy_commands(self):
        hooks = self.base / "hooks"
        hooks.mkdir()
        hook = hooks / "pre-commit"
        hook.write_bytes(b"#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        result = self.run_demo(GIT_DIR=str(self.base / "redirect"), GIT_CONFIG_COUNT="1",
                               GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0=str(hooks))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse((self.base / "redirect").exists())
        self.assertEqual({"shop.py", "tests/test_basis.py"}, set(coding._snapshot(self.shop)))
        self.assertEqual(b"", coding._git(self.shop, "remote"))
        self.assertEqual(b"main", coding._git(self.shop, "branch", "--show-current").strip())
        self.assertIn("Bäcker''s Shop", result.stdout)
        for launcher in (r".\AgentKit.cmd", "python -m agentkit"):
            self.assertIn(f"{launcher} code ", result.stdout)
        self.assertIn("shop.py,tests/test_rabatt.py", result.stdout)
        self.assertIn("kostenpflichtig", result.stdout)

    def test_existing_destination_is_untouched(self):
        self.shop.mkdir()
        (self.shop / "shop.py").write_bytes(b"original")
        result = self.run_demo()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("existiert", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual([self.shop / "shop.py"], list(self.shop.iterdir()))
        self.assertEqual(b"original", (self.shop / "shop.py").read_bytes())

    @unittest.skipUnless(os.environ.get("AGENTKIT_CONTAINER_TESTS") == "1", "requires Docker test image")
    def test_shop_baseline_red_green_patch_and_unchanged_source(self):
        result = self.run_demo()
        self.assertEqual(0, result.returncode, result.stderr)
        before = coding._snapshot(self.shop)

        def fix(role, workspace, *args, **kwargs):
            (workspace / "shop.py").write_bytes(before["shop.py"].replace(b"> 100", b">= 100"))
            (workspace / "tests/test_rabatt.py").write_bytes(
                b"from shop import rabatt\n"
                b"def test_below(): assert rabatt(99) == 0\n"
                b"def test_boundary(): assert rabatt(100) == 10\n"
                b"def test_above(): assert rabatt(101) == 10\n"
            )
            return {"outcome": "completed"}

        with patch.object(coding.spezialisten, "state_dir", return_value=self.base / "state"), \
                patch.object(coding.pruefung, "ausfuehren", side_effect=fix):
            done = coding.vorschlag(self.shop, "Rabattgrenze", "shop.py,tests/test_rabatt.py",
                                     "tests", "ollama:fixture", 1)
        log = json.loads(done["bericht"].read_text(encoding="utf-8"))
        self.assertEqual(1, log["tests"]["basis"]["bestanden"])
        run = log["runden"][0]
        self.assertIn("test_boundary", run["vorher"])
        self.assertEqual(1, run["tests"]["vorher"]["fehlgeschlagen"])
        self.assertEqual(1, run["tests"]["vorher"]["assertions"])
        self.assertEqual(3, run["tests"]["regression"]["bestanden"])
        self.assertEqual(1, run["tests"]["bestand"]["bestanden"])
        self.assertEqual(4, run["tests"]["nachher"]["bestanden"])
        coding._git(self.shop, "apply", "--check", str(done["patch"]))
        self.assertEqual(before, coding._snapshot(self.shop))


class GuideTests(unittest.TestCase):
    def test_guide_matches_all_specialists_and_each_expected_file(self):
        guide = (ROOT / "docs" / "ROLLEN.md").read_text(encoding="utf-8")
        rows = [line for line in guide.splitlines() if line.startswith("| ") and " --fall " in line]
        self.assertEqual(len(spezialisten.ids()), len(rows))
        for ident in spezialisten.ids():
            with self.subTest(role=ident):
                row, = (line for line in rows if f"beispiel {ident} --fall " in line)
                case = re.search(r"--fall ([a-z0-9-]+)", row)[1]
                _, spec = beispiel._fall(ident, case)
                for output in spec["erwartet"]:
                    self.assertIn(output["datei"], row)
