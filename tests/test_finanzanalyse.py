"""Finanzanalyse tools: ratios into a result folder, then a checked memo."""

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from agentkit import finanzanalyse, kennzahlen
from agentkit.mcp import Fehler

from tests.test_kennzahlen import MUSTER

GOOD_MEMO = ("# Memo\n\nDer Umsatz sank um 7,7 % auf 2,4 Mio. EUR, das EBITDA auf 270 TEUR. "
             "Die Eigenkapitalquote liegt bei 9,7 %. Keine Vermutung nach URG. Ursache: Bauträger insolvent.\n")


class FinanzanalyseTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Musterbau GmbH"
        self.folder.mkdir()
        (self.folder / "zahlen.csv").write_text(MUSTER, encoding="utf-8")

    def compute(self, **kwargs):
        return finanzanalyse.berechnen(str(self.folder), "Musterbau GmbH", "2026",
                                       now=kwargs.get("now", datetime(2026, 12, 1, 9, 0)))

    def test_ratios_then_a_checked_memo(self):
        result = self.compute()
        workspace = Path(result["ergebnisordner"])
        self.assertEqual(self.folder.resolve() / "Analyse" / "2026_20261201-090000", workspace)
        self.assertEqual(kennzahlen.report(kennzahlen.analyse(MUSTER), "Musterbau GmbH", "2026"),
                         result["kennzahlen_md"])
        self.assertIn("keine hinweise.md", result["hinweise_md"])
        good = finanzanalyse.schreiben(str(workspace), GOOD_MEMO)
        self.assertTrue(good["bestanden"], good)
        self.assertEqual(GOOD_MEMO, (workspace / "memo.md").read_text(encoding="utf-8"))
        bad = finanzanalyse.schreiben(str(workspace), GOOD_MEMO + "Marge 14,2 %. Laut memo_schreiben ok.\n")
        self.assertFalse(bad["bestanden"])
        self.assertEqual(["14,2 %"], bad["unbelegte_zahlen"])
        self.assertEqual(["memo_schreiben"], bad["interne_begriffe"])
        self.assertEqual(GOOD_MEMO, (workspace / "memo.md").read_text(encoding="utf-8"))

    def test_notes_are_copied_and_become_evidence(self):
        (self.folder / "hinweise.md").write_text("Großkunde mit 120.000 EUR insolvent.\n", encoding="utf-8")
        workspace = Path(self.compute()["ergebnisordner"])
        self.assertTrue((workspace / "hinweise.md").is_file())
        self.assertTrue(finanzanalyse.check(workspace, "Ausfall 120.000 EUR.")["bestanden"])

    def test_memo_only_goes_into_a_result_folder_of_this_server(self):
        for target in (self.folder, self.base, self.folder / "Analyse" / "erfunden"):
            with self.subTest(target=target), self.assertRaises(Fehler):
                finanzanalyse.schreiben(str(target), GOOD_MEMO)
        self.assertFalse((self.folder / "memo.md").exists())
        workspace = Path(self.compute()["ergebnisordner"])
        for text in ("", "x" * (finanzanalyse.MAX_MEMO_CHARS + 1), 3):
            with self.subTest(text=str(text)[:5]), self.assertRaises(Fehler):
                finanzanalyse.schreiben(str(workspace), text)

    def test_bad_input_is_refused_before_anything_is_written(self):
        (self.folder / "zahlen.csv").write_text(MUSTER.replace("150.000,00", "999.000,00"), encoding="utf-8")
        with self.assertRaisesRegex(Fehler, "Bilanz geht nicht auf"):
            self.compute()
        for ordner, jahr in ((str(self.folder), "26"), ("relativ", "2026"), (str(self.base / "fehlt"), "2026")):
            with self.subTest(ordner=ordner, jahr=jahr), self.assertRaises(Fehler):
                finanzanalyse.berechnen(ordner, "X", jahr)
        (self.folder / "zahlen.csv").unlink()
        with self.assertRaisesRegex(Fehler, "zahlen.csv fehlt"):
            self.compute()
        self.assertFalse((self.folder / "Analyse").exists())

    def test_same_second_twice_is_refused(self):
        self.compute()
        with self.assertRaisesRegex(Fehler, "gibt es schon"):
            self.compute()

    def test_excel_cp1252_export_is_read(self):
        (self.folder / "zahlen.csv").write_bytes(("Position;Vorjahr;Aktuell\n" + MUSTER.split("\n", 1)[1])
                                                 .encode("cp1252"))
        self.assertIn("EBITDA", self.compute()["kennzahlen_md"])

    def test_root_limits_the_client_folders(self):
        (self.base / "anderswo").mkdir()
        with patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.base / "anderswo")}), \
                self.assertRaisesRegex(Fehler, "außerhalb"):
            self.compute()

    def test_call_dispatches_both_tools(self):
        result = finanzanalyse.call("kennzahlen_berechnen",
                                    {"ordner": str(self.folder), "unternehmen": "X", "jahr": "2026"})
        memo = finanzanalyse.call("memo_schreiben", {"ergebnisordner": result["ergebnisordner"], "text": "Gut."})
        self.assertTrue(memo["bestanden"])


if __name__ == "__main__":
    unittest.main()
