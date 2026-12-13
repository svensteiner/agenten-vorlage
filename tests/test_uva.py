"""The VAT return (U 30) is summed from the bookings, never estimated."""

import tempfile
import os
import unittest
from unittest.mock import patch
from datetime import date
from decimal import Decimal
from pathlib import Path

from agentkit import mcp, uva

HEADER = "satzart;konto;gkonto;belegnr;belegdatum;buchsymbol;buchcode;prozent;steuercode;betrag;steuer;text"
SALE, PURCHASE = ("2000", "4000"), ("5000", "3300")
MARCH = uva.parse_period("03.2026")


def line(code, rate, gross, tax, accounts=SALE, buchcode="1", beleg="B-1", day="15.03.2026"):
    konto, gkonto = accounts
    return f"0;{konto};{gkonto};{beleg};{day};XX;{buchcode};{rate};{code};{gross};{tax};Text"


def run(*rows, mapping=None, period=MARCH):
    rules = uva.parse_mapping(mapping) if mapping else uva.parse_mapping(uva.DEFAULT_MAPPING.read_text("utf-8"))
    return uva.compute("\n".join((HEADER, *rows)), period, rules)


def kz(result):
    """Kennzahl -> (base, tax) as shown in the table."""
    return {r["kz"]: (r["bemessungsgrundlage"], r["steuer"]) for r in uva.kennzahlen(result)}


def mapping(*rules):
    return "\n".join(["steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung", *rules])


class DefaultMappingTests(unittest.TestCase):
    def test_sales_at_each_rate(self):
        result = run(line(1, 20, "1200,00", "200,00"), line(1, 10, "110,00", "10,00"), line(1, 13, "113,00", "13,00"))
        self.assertEqual({"000": ("1.200,00", None), "022": ("1.000,00", "200,00"), "029": ("100,00", "10,00"),
                          "006": ("100,00", "13,00"), "095": (None, "223,00")}, kz(result))
        self.assertEqual([], result["offene_punkte"])

    def test_input_tax(self):
        result = run(line(2, 20, "600,00", "100,00", PURCHASE), line(2, 10, "55,00", "5,00", PURCHASE))
        self.assertEqual((None, "105,00"), kz(result)["060"])
        self.assertEqual((None, "-105,00"), kz(result)["095"])
        self.assertEqual("0,00", kz(result)["000"][0])

    def test_tax_free_supplies(self):
        result = run(line(3, 0, "5000,00", "0,00"), line(4, 0, "700,00", "0,00"), line(8, 0, "900,00", "0,00"))
        self.assertEqual({"000": ("6.600,00", None), "017": ("5.000,00", None), "011": ("700,00", None),
                          "021": ("900,00", None), "095": (None, "0,00")}, kz(result))
        self.assertEqual([], result["plausibilitaet"])

    def test_intra_community_acquisition(self):
        result = run(line(5, 20, "4000,00", "800,00", PURCHASE), line(5, 10, "100,00", "10,00", PURCHASE),
                     line(5, 13, "100,00", "13,00", PURCHASE))
        table = kz(result)
        self.assertEqual(("4.200,00", None), table["070"])
        self.assertEqual(("4.000,00", "800,00"), table["072"])
        self.assertEqual(("100,00", "10,00"), table["073"])
        self.assertEqual(("100,00", "13,00"), table["008"])
        self.assertEqual((None, "823,00"), table["065"])
        self.assertEqual((None, "0,00"), table["095"])

    def test_reverse_charge_section_19(self):
        result = run(line(6, 20, "500,00", "100,00", ("7650", "3320")), line(7, 20, "1000,00", "200,00", PURCHASE))
        table = kz(result)
        self.assertEqual((None, "100,00"), table["057"])
        self.assertEqual((None, "100,00"), table["066"])
        self.assertEqual((None, "200,00"), table["048"])
        self.assertEqual((None, "200,00"), table["082"])
        self.assertEqual((None, "0,00"), table["095"])
        self.assertEqual([], result["plausibilitaet"])

    def test_credit_note_and_reversal_reduce(self):
        result = run(line(1, 20, "1200,00", "200,00"),
                     line(1, 20, "240,00", "40,00", buchcode="2", beleg="GS-1"),
                     line(1, 20, "120,00", "20,00", ("4000", "2000"), buchcode="1", beleg="GS-2"),
                     line(2, 20, "600,00", "100,00", PURCHASE),
                     line(2, 20, "-600,00", "-100,00", PURCHASE, beleg="ST-1"))
        self.assertEqual(("700,00", "140,00"), kz(result)["022"])
        self.assertNotIn("060", kz(result))
        self.assertEqual("140,00", uva.fmt(result["zahllast"]))
        named = uva.as_json(result, "Standard")["minderungen"]
        self.assertEqual(["GS-1", "GS-2", "ST-1"], [m["belegnr"] for m in named])
        self.assertEqual({"belegnr": "GS-1", "text": "Text", "kennzahlen": ["000", "022"],
                          "bemessungsgrundlage": "200,00", "steuer": "40,00"},
                         {k: v for k, v in named[0].items() if k != "zeile"})
        self.assertEqual(["060"], named[2]["kennzahlen"])
        self.assertTrue(uva.check_report("Gutschrift GS-1 mindert KZ 022 um 200,00 EUR und 40,00 EUR Steuer.",
                                         result)["unbelegte_zahlen"] == [])

    def test_revenue_booked_on_the_revenue_account(self):
        result = run(line(1, 20, "120,00", "20,00", ("4000", "2800"), buchcode="2"))
        self.assertEqual(("100,00", "20,00"), kz(result)["022"])

    def test_unknown_tax_code_is_listed_never_estimated(self):
        result = run(line(1, 20, "1200,00", "200,00"), line("X9", 20, "1440,00", "240,00", PURCHASE, beleg="ER-9"),
                     line(1, 0, "50,00", "0,00", beleg="AR-0"))
        self.assertEqual(["ER-9", "AR-0"], [u["belegnr"] for u in result["unzugeordnet"]])
        self.assertIn("Steuercode X9 mit 20 %", result["unzugeordnet"][0]["grund"])
        self.assertEqual("200,00", uva.fmt(result["zahllast"]))
        self.assertTrue(any("ER-9" in p and "1440,00" in p for p in result["offene_punkte"]))

    def test_irrelevant_code_with_tax_is_listed_not_dropped(self):
        result = run(line(0, 20, "120,00", "20,00"))
        self.assertEqual(1, len(result["unzugeordnet"]))
        self.assertIn("trägt aber Steuer 20,00", result["unzugeordnet"][0]["grund"])
        self.assertEqual(0, result["zeilen"]["nicht_relevant"])

    def test_rows_outside_the_period_and_irrelevant_rows(self):
        result = run(line(1, 20, "120,00", "20,00", day="28.02.2026"), line(1, 20, "120,00", "20,00", day="01.04.2026"),
                     line(0, 0, "15,00", "0,00", ("7790", "2800")), line(1, 20, "120,00", "20,00", day="31.03.2026"))
        self.assertEqual({"gesamt": 4, "gebucht": 1, "nicht_relevant": 1, "ausserhalb": 2}, result["zeilen"])
        self.assertIn("2 Zeilen liegen außerhalb", " ".join(uva.hints(result, "x")))

    def test_quarter(self):
        period = uva.parse_period("q2.2026")
        result = run(line(1, 20, "120,00", "20,00", day="01.04.2026"), line(1, 20, "120,00", "20,00", day="30.06.2026"),
                     line(1, 20, "120,00", "20,00", day="01.07.2026"), period=period)
        self.assertEqual(("200,00", "40,00"), kz(result)["022"])
        self.assertEqual(date(2026, 8, 15), uva.due_date(period[1]))


class ChecksTests(unittest.TestCase):
    def test_tax_must_match_rate_per_row(self):
        result = run(line(1, 20, "1200,00", "199,98"), line(1, 20, "1200,00", "200,01"))
        self.assertEqual(1, len(result["plausibilitaet"]))
        self.assertIn("Steuer 199,98 passt nicht zu 20 % von 1.000,02", result["plausibilitaet"][0])
        self.assertIn(result["plausibilitaet"][0], result["offene_punkte"])

    def test_tax_free_row_with_tax_is_flagged(self):
        result = run(line(3, 0, "1000,00", "10,00"))
        self.assertTrue(result["plausibilitaet"])

    def test_bad_rows_are_unassigned(self):
        result = run(line(1, 20, "1.200,00", "200,00"), line(1, 20, "120,00", "20,00", day="2026-03-01"),
                     line(1, 20, "120,00", "20,00", ("2000", "3300")), line(1, 20, "120,00", "20,00", buchcode="3"),
                     "0;2000;4000;B-5")
        reasons = [u["grund"] for u in result["unzugeordnet"]]
        self.assertEqual(5, len(reasons))
        self.assertIn("Dezimalkomma", reasons[0])
        self.assertIn("kein Datum", reasons[1])
        self.assertIn("Soll/Haben-Seite", reasons[2])
        self.assertIn("Soll/Haben-Seite", reasons[3])
        self.assertIn("zu wenige Spalten", reasons[4])

    def test_negative_rate_base_goes_to_090(self):
        # BMF "Entgeltsänderungen in der UVA": the Kennzahl shows 0, KZ 000 leaves the negative part out
        result = run(line(1, 20, "1200,00", "200,00"), line(1, 10, "110,00", "10,00", buchcode="2"))
        table = kz(result)
        self.assertNotIn("029", table)
        self.assertEqual(("1.000,00", None), table["000"])
        self.assertEqual((None, "-10,00"), table["090"])
        self.assertEqual("190,00", uva.fmt(result["zahllast"]))
        self.assertEqual([], result["plausibilitaet"])
        self.assertTrue(any("KZ 029" in p and "KZ 090" in p for p in result["offene_punkte"]))

    def test_negative_input_tax_goes_to_067_with_the_sign_of_the_form(self):
        # KZ 067 is entered as it changes the payable amount: less input tax is a positive correction
        result = run(line(2, 20, "120,00", "20,00", PURCHASE, buchcode="2"))
        self.assertNotIn("060", kz(result))
        self.assertEqual((None, "20,00"), kz(result)["067"])
        self.assertEqual("-20,00", uva.fmt(result["vorsteuer"]))
        self.assertEqual("20,00", uva.fmt(result["zahllast"]))

    def test_negative_construction_service_goes_to_090_and_067(self):
        # BMF example 2.2: 048 and 082 show 0, 090 -1.000 and 067 +1.000, no effect on the payable amount
        result = run(line(7, 20, "10000,00", "2000,00", PURCHASE),
                     line(7, 20, "15000,00", "3000,00", PURCHASE, buchcode="2"))
        table = kz(result)
        self.assertNotIn("048", table)
        self.assertNotIn("082", table)
        self.assertEqual((None, "-1.000,00"), table["090"])
        self.assertEqual((None, "1.000,00"), table["067"])
        self.assertEqual("0,00", uva.fmt(result["zahllast"]))
        self.assertEqual([], result["plausibilitaet"])

    def test_negative_tax_free_and_021_bases_show_zero(self):
        # BMF example 2.1: 80.000 including 1.000 construction services, correction 3.000 -> 000 79.000, 021 0
        result = run(line(1, 20, "94800,00", "15800,00"), line(8, 0, "1000,00", "0,00"),
                     line(8, 0, "3000,00", "0,00", buchcode="2"), line(3, 0, "100,00", "0,00", buchcode="2"))
        table = kz(result)
        self.assertEqual(("79.000,00", None), table["000"])
        self.assertNotIn("021", table)
        self.assertNotIn("017", table)
        self.assertEqual([], result["plausibilitaet"])
        self.assertTrue(any("KZ 017" in p and "0 eingetragen" in p for p in result["offene_punkte"]))

    def test_negative_acquisition_rate_keeps_070_consistent(self):
        result = run(line(5, 20, "1000,00", "200,00", PURCHASE), line(5, 10, "300,00", "30,00", PURCHASE, buchcode="2"))
        table = kz(result)
        self.assertEqual(("1.000,00", None), table["070"])
        self.assertNotIn("073", table)
        self.assertEqual((None, "-30,00"), table["090"])
        self.assertEqual((None, "170,00"), table["065"])
        self.assertEqual([], [p for p in result["plausibilitaet"] if "070" in p])

    def test_negative_other_base_is_an_open_point(self):
        result = run(line(9, 0, "100,00", "0,00", buchcode="2"), mapping=mapping("9;0;000;;;nur KZ 000"))
        self.assertTrue(any("KZ 000" in p and "negativ" in p for p in result["offene_punkte"]))

    def test_form_cross_checks(self):
        rules = mapping("1;20;022;022;;nur Satz", "5;20;072;072;065;ohne 070", "6;20;;057;066;rc", "7;20;;;066;nur VSt")
        result = run(line(1, 20, "120,00", "20,00"), line(5, 20, "100,00", "20,00", PURCHASE),
                     line(7, 20, "120,00", "20,00", PURCHASE), mapping=rules)
        joined = " ".join(result["plausibilitaet"])
        for text in ("KZ 000 + 001", "KZ 070 − 071", "KZ 065) ohne Erwerb", "KZ 066 ist höher als"):
            self.assertIn(text, joined)

    def test_new_rate_only_from_july_2026(self):
        rules = mapping("1;4,9;000+124;124;;4,9 %", "5;4,9;070+125;125;065;Erwerb 4,9 %")
        rows = (line(1, "4,9", "104,90", "4,90"), line(5, "4,9", "100,00", "4,90", PURCHASE))
        early = run(*rows, mapping=rules)
        self.assertTrue(any("124/125" in p for p in early["plausibilitaet"]))
        late = run(*(r.replace(".03.2026", ".07.2026") for r in rows), mapping=rules,
                   period=uva.parse_period("07.2026"))
        self.assertEqual([], late["plausibilitaet"])
        self.assertEqual(("100,00", "4,90"), kz(late)["124"])
        self.assertEqual(("100,00", "4,90"), kz(late)["125"])


# Each mappable Kennzahl once: (rule, booking, expected Kennzahl -> (base, tax)).
EVERY_KZ = [
    ("1;19;000+037;037;;Jungholz", line(1, 19, "119,00", "19,00"), {"037": ("100,00", "19,00")}),
    ("1;10;000+052;052;;LuF", line(1, 10, "110,00", "10,00"), {"052": ("100,00", "10,00")}),
    ("1;7;000+007;007;;LuF", line(1, 7, "107,00", "7,00"), {"007": ("100,00", "7,00")}),
    ("1;20;001+022;022;;Eigenverbrauch", line(1, 20, "120,00", "20,00"), {"001": ("100,00", None)}),
    ("1;0;000+012;;;Lohnveredelung", line(1, 0, "100,00", "0,00"), {"012": ("100,00", None)}),
    ("1;0;000+015;;;Seeschifffahrt", line(1, 0, "100,00", "0,00"), {"015": ("100,00", None)}),
    ("1;0;000+018;;;Fahrzeug", line(1, 0, "100,00", "0,00"), {"018": ("100,00", None)}),
    ("1;0;000+019;;;Grundstück", line(1, 0, "100,00", "0,00"), {"019": ("100,00", None)}),
    ("1;0;000+016;;;Kleinunternehmer", line(1, 0, "100,00", "0,00"), {"016": ("100,00", None)}),
    ("1;0;000+020;;;übrige", line(1, 0, "100,00", "0,00"), {"020": ("100,00", None)}),
    ("1;20;;056;;§ 11 Abs. 12", line(1, 20, "100,00", "20,00"), {"056": (None, "20,00")}),
    ("2;20;;044;087;§ 19 Abs. 1b", line(2, 20, "100,00", "20,00", PURCHASE), {"044": (None, "20,00"),
                                                                             "087": (None, "20,00")}),
    ("2;20;;032;089;§ 19 Abs. 1d", line(2, 20, "100,00", "20,00", PURCHASE), {"032": (None, "20,00"),
                                                                             "089": (None, "20,00")}),
    ("2;20;070+071;;;steuerfrei", line(2, 20, "100,00", "0,00", PURCHASE), {"071": ("100,00", None)}),
    ("2;19;070+088;088;065;Erwerb 19", line(2, 19, "100,00", "19,00", PURCHASE), {"088": ("100,00", "19,00")}),
    ("2;0;076;;;Art. 3 Abs. 8", line(2, 0, "100,00", "0,00", PURCHASE), {"076": ("100,00", None)}),
    ("2;0;077;;;Art. 25 Abs. 2", line(2, 0, "100,00", "0,00", PURCHASE), {"077": ("100,00", None)}),
    ("2;20;;;061;EUSt", line(2, 20, "120,00", "20,00", PURCHASE), {"061": (None, "20,00")}),
    ("2;20;;;083;EUSt Abgabenkonto", line(2, 20, "120,00", "20,00", PURCHASE), {"083": (None, "20,00")}),
    ("2;20;;;064;Fahrzeug", line(2, 20, "120,00", "20,00", PURCHASE), {"064": (None, "20,00")}),
]


class EveryKennzahlTests(unittest.TestCase):
    def test_each_kennzahl_is_reachable(self):
        for rule, booking, expected in EVERY_KZ:
            with self.subTest(rule=rule):
                table = kz(run(booking, mapping=mapping(rule)))
                for key, value in expected.items():
                    self.assertEqual(value, table[key])

    def test_payable_amount_sums_output_and_input_tax(self):
        rules = mapping("1;20;;056;;x", "2;20;;;061;y", "3;20;;;083;z")
        result = run(line(1, 20, "100,00", "20,00"), line(2, 20, "60,00", "10,00", PURCHASE),
                     line(3, 20, "30,00", "5,00", PURCHASE), mapping=rules)
        self.assertEqual("5,00", uva.fmt(result["zahllast"]))


class MappingTests(unittest.TestCase):
    def test_default_mapping_is_marked_as_common_practice(self):
        content = uva.DEFAULT_MAPPING.read_text("utf-8")
        self.assertIn("üblich, mit der Kanzlei abstimmen", content)
        self.assertGreaterEqual(len(uva.parse_mapping(content)), 10)

    def test_default_note_names_the_code_that_differs_from_bmd(self):
        """Code 3 is the intra-Community supply here but non-deductible input tax (KZ 062) in BMD sources."""
        rules = uva.parse_mapping(uva.DEFAULT_MAPPING.read_text("utf-8"))
        self.assertEqual(("000", "017"), rules[("3", "0")].bemessung)
        for part in ("Steuercode 3", "KZ 017", "KZ 062", "mit der Kanzlei abstimmen", "ntcs-import.md"):
            self.assertIn(part, uva.DEFAULT_NOTE)
        self.assertIn("KZ 062", uva.DEFAULT_MAPPING.read_text("utf-8"))
        self.assertIn("auch 4, 5 und 7", uva.DEFAULT_NOTE)

    def test_codes_are_normalised(self):
        rules = uva.parse_mapping(mapping("01;20;000+022;022;;x", "u20;*;;;060;y"))
        self.assertEqual({("1", "20"), ("U20", "*")}, set(rules))
        self.assertEqual(("100,00", "20,00"), kz(run(line("001", 20, "120,00", "20,00"),
                                                     mapping=mapping("01;20;000+022;022;;x")))["022"])

    def test_broken_mappings_name_the_line(self):
        cases = {"falscher Kopf": "a;b\n1;20;000;;;x",
                 "nur Kopf": mapping(),
                 "unbekannte Kennzahl": mapping("1;20;999;;;x"),
                 "Vorsteuer als Steuer": mapping("1;20;;060;;x"),
                 "Satz passt nicht": mapping("1;10;000+022;022;;x"),
                 "Satz fehlt unter bemessung": mapping("1;20;000;022;;x"),
                 "Stern bei Satz-Kennzahl": mapping("1;*;000+022;022;;x"),
                 "kein Satz": mapping("1;zwanzig;000;;;x"),
                 "doppelt": mapping("1;20;000+022;022;;x", "1;20;000+022;022;;y")}
        for name, content in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                uva.parse_mapping(content)

    def test_comments_and_short_rows(self):
        rules = uva.parse_mapping(mapping("# Kommentar", "", "0;*"))
        self.assertFalse(rules[("0", "*")].relevant)

    def test_extra_cells_name_the_line_but_comments_and_excel_trailers_pass(self):
        with self.assertRaisesRegex(ValueError, "Zuordnung Zeile 3 hat mehr Spalten als die Kopfzeile"):
            uva.parse_mapping(mapping("01;20;000+022;022;;x", "02;10;000+029;029;;Miete; Wohnen"))
        rules = uva.parse_mapping(mapping("# Kommentar; mit Semikolon", "01;20;000+022;022;;x;;"))
        self.assertEqual(["x"], [rule.bezeichnung for rule in rules.values()])


class PeriodTests(unittest.TestCase):
    def test_periods(self):
        self.assertEqual((date(2026, 12, 1), date(2027, 1, 1), "12.2026"), uva.parse_period("12.2026"))
        self.assertEqual((date(2026, 10, 1), date(2027, 1, 1), "Q4.2026"), uva.parse_period("Q4/2026"))
        self.assertEqual(date(2027, 2, 15), uva.due_date(date(2027, 1, 1)))
        for bad in ("13.2026", "2026-03", "Q5.2026", "März"):
            with self.subTest(bad), self.assertRaises(ValueError):
                uva.parse_period(bad)

    def test_missing_columns_and_empty_file(self):
        rules = uva.parse_mapping(uva.DEFAULT_MAPPING.read_text("utf-8"))
        with self.assertRaisesRegex(ValueError, "Pflichtspalte fehlt: steuercode"):
            uva.compute("konto;gkonto;belegnr;belegdatum;buchcode;prozent;betrag;steuer\n", MARCH, rules)
        with self.assertRaisesRegex(ValueError, "Keine Buchungszeilen"):
            uva.compute(HEADER + "\n\n", MARCH, rules)


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.result = run(line(1, 20, "1200,00", "200,00", beleg="AR-1"), line(2, 20, "360,00", "60,00", PURCHASE),
                          line("X", 20, "240,00", "40,00", beleg="ER-77"))

    def good(self):
        return (f"# UVA 03.2026\n\n{uva.table(self.result)}\n## Offene Punkte\n\n"
                "- Beleg ER-77 (240,00 EUR): Steuercode X ohne Zuordnung, § 19 Abs. 1 und Art. 25 Abs. 5 geprüft.\n"
                "- Zeile 4, 1 Beleg betroffen.\n")

    def test_good_report_passes(self):
        self.assertEqual({"bestanden": True, "unbelegte_zahlen": [], "fehlende_angaben": [], "interne_begriffe": []},
                         uva.check_report(self.good(), self.result))

    def test_invented_number_missing_value_and_heading(self):
        content = self.good().replace("## Offene Punkte", "## Rest").replace("140,00", "150,00")
        check = uva.check_report(content + "\nuva_berechnen sagt 999,00 EUR.", self.result)
        self.assertFalse(check["bestanden"])
        self.assertIn("150,00 EUR", check["unbelegte_zahlen"])
        self.assertIn("999,00 EUR", check["unbelegte_zahlen"])
        self.assertIn("KZ 095: 140,00", check["fehlende_angaben"])
        self.assertIn(uva.OPEN_HEADING, check["fehlende_angaben"])
        self.assertEqual(["uva_berechnen"], check["interne_begriffe"])

    def test_numeric_document_numbers_do_not_blank_amounts(self):
        result = run(line(1, 20, "1200,00", "200,00", beleg="1"), line(1, 10, "2200,00", "200,00", beleg="2"))
        content = uva.table(result).replace("| 1.000,00 | 200,00 |", "| 1.000,00 | 999,00 |")
        check = uva.check_report(content, result)
        self.assertFalse(check["bestanden"])
        self.assertIn("999,00", " ".join(check["unbelegte_zahlen"]))

    def test_a_value_inside_a_larger_amount_is_still_missing(self):
        result = run(line(1, 20, "13200,00", "2200,00"), line(1, 10, "2200,00", "200,00"))
        content = uva.table(result).replace("| 2.000,00 | 200,00 |", "| 2.000,00 |  |")
        check = uva.check_report(content, result)
        self.assertIn("KZ 029: 200,00", check["fehlende_angaben"])

    def test_refund_is_written_without_minus(self):
        result = run(line(2, 20, "600,00", "100,00", PURCHASE))
        self.assertIn("Gutschrift 100,00 EUR", uva.table(result))
        check = uva.check_report(uva.table(result) + "\nGutschrift: 100,00 EUR\n", result)
        self.assertTrue(check["bestanden"], check)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))
        self.bookings = self.folder / "buchungen.csv"
        self.bookings.write_text("\n".join((HEADER, line(1, 20, "1200,00", "200,00"),
                                            line(2, 20, "600,00", "100,00", PURCHASE))), encoding="utf-8")

    def call(self, **arguments):
        return mcp.call_tool(mcp.server("bmd"), "uva_berechnen", arguments)

    def test_default_mapping_and_report_check(self):
        result = self.call(buchungen=str(self.bookings), zeitraum="03.2026")
        self.assertFalse(result["isError"], result)
        data = result["structuredContent"]
        self.assertEqual(("Zahllast", "100,00", "15.05.2026"), (data["ergebnis"], data["betrag"], data["faellig"]))
        self.assertTrue(data["vollstaendig"])
        self.assertIn("üblich, mit der Kanzlei abstimmen", data["hinweise"][0])
        self.assertTrue(data["standardzuordnung"])
        self.assertIn("Standardzuordnung verwendet", data["hinweise"][0])
        self.assertIn("Steuercode 3", data["hinweise"][0])
        report = self.folder / "uva.md"
        report.write_text(data["tabelle_md"], encoding="utf-8")
        checked = self.call(buchungen=str(self.bookings), zeitraum="03.2026", bericht=str(report))
        self.assertTrue(checked["structuredContent"]["bericht_pruefung"]["bestanden"])

    def test_office_mapping_is_used(self):
        rules = self.folder / "zuordnung.csv"
        rules.write_text(mapping("1;20;000+022;022;;USt", "2;*;;;060;VSt"), encoding="cp1252")
        data = self.call(buchungen=str(self.bookings), zeitraum="03.2026", zuordnung=str(rules))["structuredContent"]
        self.assertEqual("Zuordnung: Kanzleivorgabe zuordnung.csv.", data["hinweise"][0])
        self.assertFalse(data["standardzuordnung"])
        self.assertNotIn("Standardzuordnung verwendet", " ".join(data["hinweise"]))

    def test_errors_are_german_and_actionable(self):
        rules = self.folder / "zuordnung.csv"
        rules.write_text("falsch\n", encoding="utf-8")
        broken = self.folder / "kaputt.csv"
        broken.write_text("a;b\n1;2\n", encoding="utf-8")
        cases = [({"buchungen": "buchungen.csv", "zeitraum": "03.2026"}, "vollständigen Pfad"),
                 ({"buchungen": str(self.bookings), "zeitraum": "März"}, "zeitraum: als MM.JJJJ"),
                 ({"buchungen": str(self.bookings), "zeitraum": "03.2026", "zuordnung": str(rules)}, "Kopfzeile"),
                 ({"buchungen": str(broken), "zeitraum": "03.2026"}, "Pflichtspalte fehlt"),
                 ({"buchungen": str(self.bookings), "zeitraum": "03.2026", "bericht": str(self.bookings)}, "MD-Datei")]
        for arguments, message in cases:
            with self.subTest(message):
                result = self.call(**arguments)
                self.assertTrue(result["isError"])
                self.assertIn(message, result["content"][0]["text"])

    def test_amounts_are_decimal(self):
        result = run(line(1, 20, "0,12", "0,02"), line(1, 20, "0,12", "0,02"), line(1, 20, "0,12", "0,02"))
        self.assertEqual(Decimal("0.06"), result["steuer"]["022"])


if __name__ == "__main__":
    unittest.main()
