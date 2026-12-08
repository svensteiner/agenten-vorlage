"""The agentkit command line."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import __version__
from agentkit import cli, pruefung, selbsttest, spezialisten

from tests.test_bmd import GOOD
from tests.test_kennzahlen import MUSTER

ROOT = Path(__file__).resolve().parents[1]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_list(self):
        code, out, _ = run("spezialisten")
        self.assertEqual(0, code)
        self.assertIn("finanzanalyse", out)
        self.assertIn("bmd-buchungsvorschlag", out)

    def test_ratios_and_bmd_check(self):
        (self.base / "zahlen.csv").write_text(MUSTER, encoding="utf-8")
        code, out, _ = run("kennzahlen", str(self.base), "--unternehmen", "Musterbau GmbH", "--jahr", "2026")
        self.assertEqual(0, code)
        self.assertIn("EBITDA", out)
        (self.base / "buchungen.csv").write_text(GOOD, encoding="utf-8")
        self.assertEqual(0, run("bmd-pruefen", str(self.base / "buchungen.csv"))[0])
        (self.base / "kaputt.csv").write_text(GOOD.replace("120,00", "abc"), encoding="utf-8")
        code, out, _ = run("bmd-pruefen", str(self.base / "kaputt.csv"))
        self.assertEqual(1, code)
        self.assertIn("Nicht importierbar.", out)

    def test_errors_are_short_german_messages(self):
        code, _, err = run("kennzahlen", str(self.base), "--unternehmen", "X", "--jahr", "2026")
        self.assertEqual(2, code)
        self.assertIn("Fehler: zahlen.csv fehlt", err)

    def test_plain_agentkit_sets_everything_up_and_says_what_next(self):
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}):
            code, out, _ = run()
        self.assertEqual(0, code)
        self.assertIn(f"{len(spezialisten.ids())} Spezialisten eingerichtet", out)
        self.assertIn("OpenWorker starten", out)
        self.assertIn("Linkedin-Post", out.title())
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}),                 patch("agentkit.spezialisten._openworker", return_value={"ok": True}):
            code, out, _ = run("einrichten", "linkedin-post")
        self.assertEqual(0, code)
        self.assertIn("1 Spezialisten eingerichtet", out)
        self.assertIn("OpenWorker neu laden", out)

    def test_pruefen_prints_results_and_fails_on_a_failed_case(self):
        results = [{"spezialist": "a", "fall": "x", "bestanden": True, "probleme": [], "sekunden": 3,
                    "kosten_usd": 0.01, "ordner": "o"},
                   {"spezialist": "a", "fall": "y", "bestanden": False, "probleme": ["post.md: fehlt"],
                    "sekunden": 4, "kosten_usd": None, "ordner": "o2"}]
        with patch.object(pruefung, "pruefen", return_value=results):
            code, out, _ = run("pruefen", "linkedin-post")
        self.assertEqual(1, code)
        self.assertIn("OK     a/x  3 s, 0.010 USD", out)
        self.assertIn("- post.md: fehlt", out)
        self.assertIn("1 von 2 Prüffällen bestanden.", out)

    def test_lauf_and_neu(self):
        with patch.object(pruefung, "lauf", return_value={"ergebnis": "completed"}) as lauf:
            self.assertEqual(0, run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")[0])
        self.assertEqual(Path(self.base), lauf.call_args.args[1])
        with patch("agentkit.spezialisten.neu", return_value=self.base) as neu:
            code, out, _ = run("neu", "angebot", "--name", "Angebot", "--beschreibung", "B")
        self.assertEqual(0, code)
        neu.assert_called_once_with("angebot", "Angebot", "B")
        self.assertIn("agentkit pruefen angebot", out)

    def test_selbsttest_exit_code_follows_red_items_only(self):
        green = [selbsttest.Punkt("Python", selbsttest.GRUEN, "3.12"),
                 selbsttest.Punkt("Schlüssel", selbsttest.GELB, "fehlt", "eintragen")]
        with patch.object(selbsttest, "pruefen", return_value=green) as checks:
            code, out, _ = run("selbsttest")
        self.assertEqual(0, code)
        self.assertFalse(checks.call_args.kwargs["mit_modell"])
        self.assertIn("[GELB] Schlüssel: fehlt", out)
        self.assertIn("Bereit; gelbe Punkte sind optional.", out)
        red = [*green, selbsttest.Punkt("MCP-Server", selbsttest.ROT, "startet nicht", "neu einrichten")]
        with patch.object(selbsttest, "pruefen", return_value=red) as checks:
            code, out, _ = run("selbsttest", "--mit-modell", "--modell", "m")
        self.assertEqual(1, code)
        self.assertEqual({"mit_modell": True, "modell": "m"}, checks.call_args.kwargs)
        self.assertIn("-> neu einrichten", out)

    def test_module_entry_point(self):
        done = subprocess.run([sys.executable, "-m", "agentkit", "--version"], cwd=ROOT, capture_output=True,
                              text=True, timeout=60, check=True)
        self.assertEqual(__version__, done.stdout.strip())


if __name__ == "__main__":
    unittest.main()
