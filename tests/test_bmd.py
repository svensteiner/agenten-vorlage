"""Deterministic check of a BMD NTCS booking import (semicolon CSV)."""

import unittest
from decimal import Decimal
from unittest.mock import patch

from agentkit import bmd, kennungen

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
            "Zeile 3: prozent '19' ist kein erlaubter Steuersatz (0; 4,9; 10; 13; 20)",
            "Zeile 4: steuer 24,00 passt nicht zu 20 % aus brutto 120,00 (erwartet 20,00)",
            "Zeile 4: text fehlt",
        ]:
            self.assertIn(expected, problems)

    def test_duplicate_booking_is_reported(self):
        line = GOOD.splitlines()[1]
        problems = bmd.check_import(GOOD + "\n" + line)["problems"]
        self.assertIn("Zeile 5: Doppelte Buchung wie Zeile 2 (belegnr ER-17, konto 7600, betrag 120,00)",
                      problems)

    def test_duplicate_warnings_are_bounded_for_large_imports(self):
        template = GOOD.splitlines()[1]
        rows = [template.replace("ER-17", f"B-{number}") for number in range(500)]
        report = bmd.check_import("\n".join([HEADER, *rows]))
        self.assertEqual(101, len(report["warnungen"]))
        self.assertIn("Weitere", report["warnungen"][-1])

    def test_empty_file_has_no_bookings(self):
        self.assertIn("Keine Buchungszeilen", bmd.check_import(HEADER)["problems"])
        self.assertIn("Datei ist leer", bmd.check_import("")["problems"])

    def test_near_duplicates_are_warnings_not_problems(self):
        text = HEADER + "\n" + "\n".join([
            "0;7600;3300;ER-41;03.11.2026;ER;1;20;2;300,00;50,00;Papierhaus Toner",
            "0;7600;3300;ER-44;05.11.2026;ER;1;20;2;300,00;50,00;Papierhaus Toner",
            "0;7600;3300;ER-50;20.11.2026;ER;1;20;2;300,00;50,00;Papierhaus Toner",   # 15 days later
            "0;2000;4000;AR-1;01.11.2026;AR;1;20;1;120,00;20,00;Abo November",
            "0;2000;4000;AR-2;06.11.2026;AR;1;20;1;120,00;20,00;Abo November",
            "0;7790;2800;BA-1;01.11.2026;BA;1;0;0;9,90;0,00;Spesen",                  # bank, no party
            "0;7790;2800;BA-2;02.11.2026;BA;1;0;0;9,90;0,00;Spesen",
        ])
        report = bmd.check_import(text)
        self.assertEqual([], report["problems"])
        self.assertEqual(["mögliche Dublette: Beleg ER-41 und ER-44 – prüfen (Monatsabo?)",
                          "mögliche Dublette: Beleg AR-1 und AR-2 – prüfen (Monatsabo?)"], report["warnungen"])

    def test_monthly_subscription_stays_a_warning_and_exact_duplicate_a_problem(self):
        line = "0;7600;3300;ER-{n};{d}.10.2026;ER;1;20;2;120,00;20,00;Softwareabo"
        text = HEADER + "\n" + "\n".join([line.format(n=1, d="01"), line.format(n=2, d="05")])
        report = bmd.check_import(text)
        self.assertEqual(([], 1), (report["problems"], len(report["warnungen"])))
        twice = bmd.check_import(text + "\n" + line.format(n=1, d="01"))
        self.assertEqual(1, len(twice["problems"]))
        self.assertEqual(1, len(twice["warnungen"]))  # the identical copy is no second warning

    def test_payments_credit_notes_and_payroll_are_no_near_duplicates(self):
        text = HEADER + "\n" + "\n".join([
            "0;2000;4000;AR-9;02.11.2026;AR;1;20;1;1800,00;300,00;Gruber Garderobe",
            "0;2000;2800;BA-7;04.11.2026;BA;2;0;0;1800,00;0,00;Zahlung Gruber",       # receipt of AR-9
            "0;7600;3300;ER-41;03.11.2026;ER;1;20;2;300,00;50,00;Papierhaus Toner",
            "0;7600;3300;GU-2;04.11.2026;ER;2;20;2;300,00;50,00;Papierhaus Gutschrift",  # credit note
            "0;6200;3600;LV-1;30.11.2026;LV;1;0;0;812,40;0,00;OEGK Lehrling A",         # payroll
            "0;6200;3600;LV-2;30.11.2026;LV;1;0;0;812,40;0,00;OEGK Lehrling B",
            "0;7600;330017;ER-60;10.11.2026;ER;1;20;2;60,0;10,00;Personenkonto",         # 60,0 = 60,00
            "0;7600;330017;ER-61;12.11.2026;ER;1;20;2;60,00;10,00;Personenkonto",
        ])
        report = bmd.check_import(text)
        self.assertEqual([], report["problems"])
        self.assertEqual(["mögliche Dublette: Beleg ER-60 und ER-61 – prüfen (Monatsabo?)"], report["warnungen"])

    def test_short_rows_zero_amounts_and_blank_lines(self):
        text = HEADER + "\n0;7600;3300\n;;\n0;7600;3300;ER-9;14.10.2026;ER;1;20;2;0,00;0,00;x"
        report = bmd.check_import(text)
        self.assertEqual(2, report["rows"])
        self.assertIn("Zeile 2: 3 statt 12 Spalten", report["problems"])
        self.assertIn("Zeile 4: betrag ist 0", report["problems"])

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

    def test_warnings_do_not_fail_the_file(self):
        lines = GOOD.splitlines()
        result = self.call("buchungen.csv", (GOOD + "\n" + lines[1].replace("ER-17", "ER-18")).encode())
        self.assertTrue(result["passed"], result)
        self.assertEqual(["mögliche Dublette: Beleg ER-17 und ER-18 – prüfen (Monatsabo?)"], result["warnungen"])

    def test_missing_relative_or_wrong_files_are_refused(self):
        from agentkit.mcp import Fehler

        for arguments in ({"datei": "buchungen.csv"}, {"datei": str(self.folder / "fehlt.csv")}, {}):
            with self.subTest(arguments=arguments), self.assertRaises(Fehler):
                bmd.call("bmd_import_pruefen", arguments)
        with self.assertRaises(Fehler):
            self.call("buchungen.txt", GOOD.encode())
        with self.assertRaisesRegex(Fehler, "Unbekanntes Werkzeug"):
            bmd.call("buchen", {})

    def test_statement_tool_lists_booked_entries_with_signs_and_balance_check(self):
        from tests.test_camt import CAMT_02, EVAL_08

        result = bmd.call("kontoauszug_lesen", {"datei": str(EVAL_08)})
        [statement] = result["auszuege"]
        self.assertEqual({"anfangssaldo": "5000,00", "gebuchte_bewegungen": "1662,65", "endsaldo": "6662,65",
                          "stimmt": True}, statement["saldenpruefung"])
        self.assertEqual(["1800,00", "-120,00", "-17,35"], [b["betrag"] for b in statement["buchungen"]])
        self.assertEqual(("Papierhaus Linz GmbH", "AT712032000000123456", "ER-23"),
                         tuple(statement["buchungen"][1][k] for k in ("gegenpartei", "gegen_iban", "zahlungsreferenz")))
        self.assertEqual("AT23 … 4567", statement["konto"])
        (self.folder / "auszug.xml").write_bytes(CAMT_02)
        [october] = bmd.call("kontoauszug_lesen", {"datei": str(self.folder / "auszug.xml")})["auszuege"]
        self.assertEqual(2, len(october["buchungen"]))  # the pending entry is left out
        self.assertEqual(["Mayr", "Gruber"], [t["gegenpartei"] for t in october["buchungen"][0]["teilbuchungen"]])
        self.assertIn("Buchung 1: IBAN AT87 … 3302 ist ungültig (Prüfziffern stimmen nicht (mod 97): "
                      "Tippfehler oder erfundene IBAN)", october["warnungen"])

    def test_statement_tool_refuses_unsafe_or_wrong_files(self):
        from agentkit.mcp import Fehler

        (self.folder / "boese.xml").write_bytes(b'<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]><d>&x;</d>')
        with self.assertRaisesRegex(Fehler, "boese.xml: XML mit DOCTYPE"):
            bmd.call("kontoauszug_lesen", {"datei": str(self.folder / "boese.xml")})
        (self.folder / "auszug.csv").write_bytes(b"x")
        with self.assertRaisesRegex(Fehler, "Keine XML-Datei"):
            bmd.call("kontoauszug_lesen", {"datei": str(self.folder / "auszug.csv")})

    def test_statement_tool_size_limit_and_national_account_numbers(self):
        from agentkit.mcp import Fehler
        from tests.test_camt import CAMT_02

        (self.folder / "auszug.xml").write_bytes(CAMT_02.replace(b"<IBAN>AT871200052066543302</IBAN>",
                                                                 b"<Othr><Id>12345</Id></Othr>"))
        [statement] = bmd.call("kontoauszug_lesen", {"datei": str(self.folder / "auszug.xml")})["auszuege"]
        self.assertEqual([], statement["warnungen"][1:])  # only the pending entry, no IBAN warning
        with patch.object(bmd.camt, "MAX_XML_BYTES", 10), self.assertRaisesRegex(Fehler, "größer"):
            bmd.call("kontoauszug_lesen", {"datei": str(self.folder / "auszug.xml")})

    def test_iban_tool(self):
        from agentkit.mcp import Fehler

        self.assertTrue(bmd.call("iban_pruefen", {"iban": "AT61 1904 3002 3457 3201"})["gueltig"])
        with self.assertRaises(Fehler):
            bmd.call("iban_pruefen", {"iban": ""})


# Reverse charge (code 6), intra-Community acquisition (code 5) and 4,9 % by the default mapping:
# ``betrag`` is net and ``steuer`` self-computed for codes 5 to 7.
SELF_ASSESSED = HEADER + "\n" + "\n".join([
    "0;4000;2000;AR-1;10.07.2026;AR;2;20;1;1200,00;200,00;Beratung Juli",
    "0;4010;2000;AR-2;11.07.2026;AR;2;4,9;1;104,90;4,90;Brot und Gebaeck",
    "0;5000;3300;ER-1;12.07.2026;ER;1;20;2;600,00;100,00;Holzhandel Material",
    "0;5010;3310;ER-2;14.07.2026;ER;1;20;5;4000,00;800,00;Cantina Rossi Weinkauf",
    "0;5020;3310;ER-3;15.07.2026;ER;1;4,9;5;1000,00;49,00;Molkerei Bayern Milch",
    "0;7650;3320;ER-4;20.07.2026;ER;1;20;6;500,00;100,00;Google Ireland Werbung",
    "0;7200;3300;ER-5;21.07.2026;ER;1;20;7;2000,00;400,00;Bau Subunternehmer",
])


class SelfAssessedTaxTests(unittest.TestCase):
    """bmd_import_pruefen and uva_berechnen read the same mapping and judge a row alike."""

    def vat(self, text):
        from agentkit import uva

        rules = uva.parse_mapping(uva.DEFAULT_MAPPING.read_text("utf-8"))
        return uva.compute(text, uva.parse_period("07.2026"), rules)

    def test_file_without_plausibility_errors_in_the_vat_return_passes_the_import_check(self):
        result = self.vat(SELF_ASSESSED)
        self.assertEqual(([], []), (result["plausibilitaet"], result["unzugeordnet"]))
        self.assertEqual(Decimal("4.90"), result["steuer"]["124"])
        self.assertEqual(Decimal("49.00"), result["steuer"]["125"])
        self.assertEqual([], bmd.check_import(SELF_ASSESSED)["problems"])

    def test_wrong_tax_on_a_net_row_fails_in_both_tools(self):
        for old, new in ((";20;6;500,00;100,00;", ";20;6;500,00;83,33;"),      # computed from gross
                         (";20;5;4000,00;800,00;", ";20;5;4000,00;666,67;"),
                         (";4,9;5;1000,00;49,00;", ";4,9;5;1000,00;46,71;")):
            with self.subTest(old):
                text = SELF_ASSESSED.replace(old, new)
                self.assertEqual(1, len(self.vat(text)["plausibilitaet"]))
                [problem] = bmd.check_import(text)["problems"]
                self.assertIn("aus netto", problem)
                self.assertIn("laut Zuordnung netto gebucht", problem)

    def test_gross_rows_keep_the_gross_formula(self):
        text = SELF_ASSESSED.replace(";20;2;600,00;100,00;", ";20;2;600,00;120,00;")
        [problem] = bmd.check_import(text)["problems"]
        self.assertEqual("Zeile 4: steuer 120,00 passt nicht zu 20 % aus brutto 600,00 (erwartet 100,00)", problem)

    def test_four_point_nine_percent_only_from_july_2026(self):
        text = HEADER + "\n0;4010;2000;AR-2;30.06.2026;AR;2;4,9;1;104,90;4,90;Brot"
        self.assertEqual(["Zeile 2: 4,9 % gilt erst für Umsätze ab 01.07.2026, belegdatum ist 30.06.2026"],
                         bmd.check_import(text)["problems"])
        self.assertEqual([], bmd.check_import(text.replace("30.06.", "01.07."))["problems"])

    def test_rates_are_written_with_a_decimal_comma(self):
        text = HEADER + "\n0;4010;2000;AR-2;01.07.2026;AR;2;4.9;1;104,90;4,90;Brot"
        self.assertIn("Zeile 2: prozent '4.9' ist kein erlaubter Steuersatz (0; 4,9; 10; 13; 20)",
                      bmd.check_import(text)["problems"])

    def test_office_mapping_decides_which_codes_are_net(self):
        from agentkit import uva

        row = "0;7200;3360;DS-4471;18.11.2026;ER;1;20;19;650,00;130,00;CNC-Service Bauer Wartung"
        text = HEADER + "\n" + row
        office = uva.parse_mapping("steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung\n"
                                   "19;*;;057;066;Reverse Charge laut Kanzlei")
        self.assertEqual([], bmd.check_import(text, rules=office)["problems"])
        self.assertIn("aus brutto", bmd.check_import(text)["problems"][0])  # code 19 is unknown by default


class SelfAssessedToolTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)

    def write(self, name, content):
        path = self.folder / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_tool_and_vat_return_agree_with_the_same_office_mapping(self):
        from agentkit import uva

        rows = self.write("buchungen.csv", HEADER + "\n" + "\n".join([
            "0;7200;3360;DS-4471;18.11.2026;ER;1;20;19;650,00;130,00;CNC-Service Bauer Wartung",
            "0;4000;2000;AR-1;20.11.2026;AR;2;20;1;1200,00;200,00;Beratung"]))
        mapping = self.write("zuordnung.csv", "steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung\n"
                                              "1;20;000+022;022;;USt 20 %\n19;*;;057;066;Reverse Charge")
        checked = bmd.call("bmd_import_pruefen", {"datei": rows, "zuordnung": mapping})
        self.assertTrue(checked["passed"], checked["problems"])
        self.assertEqual("Kanzleivorgabe zuordnung.csv", checked["zuordnung"])
        self.assertFalse(checked["standardzuordnung"])
        vat = uva.tool({"buchungen": rows, "zeitraum": "11.2026", "zuordnung": mapping})
        self.assertEqual([], vat["plausibilitaet"])
        default = bmd.call("bmd_import_pruefen", {"datei": rows})
        self.assertFalse(default["passed"])
        self.assertEqual(uva.DEFAULT_NOTE, default["zuordnung"])
        self.assertTrue(default["standardzuordnung"])
        self.assertIn("Standardzuordnung verwendet", default["zuordnung"])

    def test_broken_office_mapping_is_refused(self):
        from agentkit.mcp import Fehler

        rows = self.write("buchungen.csv", GOOD)
        mapping = self.write("zuordnung.csv", "falsch;kopf\n1;20")
        with self.assertRaisesRegex(Fehler, "zuordnung.csv: Kopfzeile"):
            bmd.call("bmd_import_pruefen", {"datei": rows, "zuordnung": mapping})


class IbanTests(unittest.TestCase):
    def test_valid_austrian_and_german_iban(self):
        at = kennungen.iban_pruefen("at61 1904-3002 3457 3201")
        self.assertEqual({"iban": "AT61 1904 3002 3457 3201", "gueltig": True, "land": "AT",
                          "bankleitzahl": "19043", "fehler": []}, at)
        self.assertEqual("37040044", kennungen.iban_pruefen("DE89370400440532013000")["bankleitzahl"])

    def test_invalid_ibans_are_results_not_exceptions(self):
        cases = {
            "AT611904300234573202": "Prüfziffern",          # one digit changed
            "AT6119043002345732011": "20 Stellen",          # one digit too many
            "DE8937040044053201300A": "nur aus Ziffern",
            "1234": "keine IBAN",
            "": "keine IBAN",
        }
        for value, message in cases.items():
            with self.subTest(value):
                result = kennungen.iban_pruefen(value)
                self.assertFalse(result["gueltig"])
                self.assertIn(message, " ".join(result["fehler"]))

    def test_other_countries_get_the_check_digits_only(self):
        result = kennungen.iban_pruefen("GB82 WEST 1234 5698 7654 32")
        self.assertTrue(result["gueltig"])
        self.assertIn("nicht hinterlegt", result["hinweis"])


if __name__ == "__main__":
    unittest.main()
