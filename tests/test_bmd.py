"""Deterministic check of a BMD NTCS booking import (semicolon CSV)."""

import unittest

from agentkit import bmd

HEADER = "satzart;konto;gkonto;belegnr;belegdatum;buchsymbol;buchcode;prozent;steuercode;betrag;steuer;text"
GOOD = HEADER + "\n" + "\n".join([
    "0;7600;3300;ER-17;14.10.2026;ER;1;20;2;120,00;20,00;Bueromaterial Papier & Toner",
    "0;2000;4000;AR-5;20.10.2026;AR;1;20;1;2400,00;400,00;Beratung Oktober",
    "0;7790;2800;BA-3;31.10.2026;BA;1;0;0;12,50;0,00;Bankspesen",
])


class BmdImportCheckTests(unittest.TestCase):
    def test_valid_import_passes_and_counts_rows(self):
        report = bmd.check_import(GOOD)
        self.assertEqual([], report["problems"])
        self.assertEqual(3, report["rows"])
        self.assertEqual("2532,50", report["betrag_summe"])

    def test_bom_and_extra_columns_are_accepted(self):
        lines = GOOD.splitlines()
        text = "﻿" + "\n".join([lines[0] + ";kost"] + [line + ";K1" for line in lines[1:]])
        self.assertEqual([], bmd.check_import(text)["problems"])

    def test_missing_column_is_reported(self):
        report = bmd.check_import(GOOD.replace(";steuercode", "", 1))
        self.assertIn("Pflichtspalte fehlt: steuercode", report["problems"])

    def test_row_level_errors_name_line_and_field(self):
        bad = HEADER + "\n" + "\n".join([
            "0;7600;3300;ER-17;31.02.2026;ER;3;20;2;120.00;20,00;x",   # date, buchcode, decimal point
            "0;76A0;3300;ER-18;14.10.2026;ER;1;19;2;100,00;0,00;x",   # konto, rate
            "0;7600;3300;ER-19;14.10.2026;ER;1;20;2;120,00;24,00;",   # tax does not match, no text
        ])
        problems = bmd.check_import(bad)["problems"]
        for expected in [
            "Zeile 2: belegdatum '31.02.2026' ist kein Datum TT.MM.JJJJ",
            "Zeile 2: buchcode '3' muss 1 (Soll) oder 2 (Haben) sein",
            "Zeile 2: betrag '120.00' braucht Dezimalkomma, z. B. 120,00",
            "Zeile 3: konto '76A0' muss eine Kontonummer sein",
            "Zeile 3: prozent '19' ist kein erlaubter Steuersatz (0, 10, 13, 20)",
            "Zeile 4: steuer 24,00 passt nicht zu 20 % aus brutto 120,00 (erwartet 20,00)",
            "Zeile 4: text fehlt",
        ]:
            self.assertIn(expected, problems)

    def test_duplicate_booking_is_reported(self):
        line = GOOD.splitlines()[1]
        problems = bmd.check_import(GOOD + "\n" + line)["problems"]
        self.assertIn("Zeile 5: Doppelte Buchung wie Zeile 2 (belegnr ER-17, konto 7600, betrag 120,00)",
                      problems)

    def test_empty_file_has_no_bookings(self):
        self.assertIn("Keine Buchungszeilen", bmd.check_import(HEADER)["problems"])
        self.assertIn("Datei ist leer", bmd.check_import("")["problems"])

    def test_allowed_rates_can_be_extended_per_firm(self):
        text = GOOD.replace(";1;20;2;120,00;20,00;", ";1;19;2;119,00;19,00;", 1)
        self.assertEqual([], bmd.check_import(text, rates=(0, 10, 13, 19, 20))["problems"])


class BmdImportToolTests(unittest.TestCase):
    """The MCP tool runs the same check on a file the coworker wrote."""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)

    def call(self, name, content=None):
        path = self.folder / name
        if content is not None:
            path.write_bytes(content)
        return bmd.call("bmd_import_pruefen", {"datei": str(path)})

    def test_valid_file_passes_and_excel_encoding_is_read(self):
        result = self.call("buchungen.csv", GOOD.replace("Bueromaterial", "Büromaterial").encode("cp1252"))
        self.assertTrue(result["passed"], result)
        self.assertEqual(3, result["rows"])

    def test_problems_come_back_so_the_coworker_can_fix_them(self):
        result = self.call("buchungen.csv", (GOOD + "\n0;7600;3300;X-1;14.10.2026;ER;1;21;2;1,00;0,21;x").encode())
        self.assertFalse(result["passed"])
        self.assertTrue(any("Zeile 5" in p for p in result["problems"]), result["problems"])

    def test_missing_relative_or_wrong_files_are_refused(self):
        from agentkit.mcp import Fehler

        for arguments in ({"datei": "buchungen.csv"}, {"datei": str(self.folder / "fehlt.csv")}, {}):
            with self.subTest(arguments=arguments), self.assertRaises(Fehler):
                bmd.call("bmd_import_pruefen", arguments)
        with self.assertRaises(Fehler):
            self.call("buchungen.txt", GOOD.encode())


if __name__ == "__main__":
    unittest.main()
