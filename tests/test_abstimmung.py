"""Bank reconciliation: stages, ambiguity, cash discount, collective payments, the MCP tool."""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from agentkit import abstimmung, bmd, pruefung, spezialisten, tabellen
from agentkit.abstimmung import Bewegung, Posten
from agentkit.mcp import Fehler

CASE = spezialisten.CATALOG / "bmd-buchungsvorschlag" / "evals" / "bankabstimmung"


def bewegung(nr, betrag, name="", iban="", text=""):
    return Bewegung(nr=str(nr), datum="2026-11-10", betrag=Decimal(betrag), name=name, iban=iban, text=text)


def posten(belegnr, betrag, partner="", iban=""):
    return Posten(belegnr=belegnr, partner=partner, iban=iban, betrag=Decimal(betrag), faellig="")


def match(movements, items):
    return abstimmung.abgleichen(movements, items)


class StageTests(unittest.TestCase):
    def test_stage_1_reference_in_remittance_information(self):
        result = match([bewegung(1, "120.00", text="Zahlung AR 9 Garderobe")],
                       [posten("AR-9", "120.00", "Gruber"), posten("AR-90", "120.00", "Gruber")])
        [entry] = result["zugeordnet"]
        self.assertEqual((["AR-9"], 1, "vollstaendig"), (entry["belege"], entry["stufe"], entry["art"]))
        self.assertIn("AR-9 im Verwendungszweck", entry["begruendung"])
        self.assertEqual(["AR-90"], [p["belegnr"] for p in result["offen_posten"]])

    def test_stage_1_needs_a_reference_of_three_characters(self):
        result = match([bewegung(1, "50.00", text="9 Stück")], [posten("9", "60.00")])
        self.assertEqual(1, len(result["offen_bank"]))

    def test_stage_2_iban_and_exact_amount(self):
        result = match([bewegung(1, "-300.00", "Ganz anders", iban="AT611904300234573201")],
                       [posten("ER-1", "-300.00", "Lieferant", "AT611904300234573201"),
                        posten("ER-2", "-300.00", "Lieferant B", "AT483200000012345864")])
        [entry] = result["zugeordnet"]
        self.assertEqual((["ER-1"], 2), (entry["belege"], entry["stufe"]))

    def test_stage_3_exact_amount_and_similar_name(self):
        result = match([bewegung(1, "450.00", "Familie Gruber")],
                       [posten("AR-1", "450.00", "Gruber Johann und Maria"), posten("AR-2", "450.00", "Mayr Bau GmbH"),
                        posten("ER-3", "-450.00", "Gruber")])
        [entry] = result["zugeordnet"]
        self.assertEqual((["AR-1"], 3, "Betrag + Name"), (entry["belege"], entry["stufe"], entry["stufe_name"]))

    def test_stage_4_collective_payment_of_one_partner(self):
        result = match([bewegung(1, "2050.00", "Leitner Kuechen OG")],
                       [posten("AR-32", "1200.00", "Leitner Küchen OG"), posten("AR-33", "850.00", "Leitner Küchen OG"),
                        posten("AR-40", "850.00", "Bauer GmbH")])
        [entry] = result["zugeordnet"]
        self.assertEqual((["AR-32", "AR-33"], 4, True), (entry["belege"], entry["stufe"], entry["sammelzahlung"]))
        self.assertEqual("AR-40", result["offen_posten"][0]["belegnr"])

    def test_collective_payment_by_reference(self):
        result = match([bewegung(1, "-500.00", text="ER-1, ER-2")],
                       [posten("ER-1", "-300.00"), posten("ER-2", "-200.00")])
        self.assertEqual((1, True), (result["zugeordnet"][0]["stufe"], result["zugeordnet"][0]["sammelzahlung"]))

    def test_stronger_stage_wins_across_movements(self):
        # Movement 1 would take ER-1 by amount and name, but movement 2 names it explicitly.
        result = match([bewegung(1, "-100.00", "Papierhaus"), bewegung(2, "-100.00", "Papierhaus", text="ER-1")],
                       [posten("ER-1", "-100.00", "Papierhaus")])
        self.assertEqual(["2"], [e["bewegung"] for e in result["zugeordnet"]])
        self.assertIsNone(result["offen_bank"][0]["hinweis"])


class CategoryTests(unittest.TestCase):
    def categorize(self, paid, due="1000.00"):
        return match([bewegung(1, paid, text="AR-5")], [posten("AR-5", due)])["zugeordnet"][0]

    def test_cash_discount_up_to_three_percent(self):
        entry = self.categorize("980.00")
        self.assertEqual(("skonto", "-20,00", "2,00"), (entry["art"], entry["differenz"], entry["skonto_prozent"]))
        self.assertEqual("skonto", self.categorize("970.00")["art"])

    def test_partial_payment_above_three_percent(self):
        entry = self.categorize("969.99")
        self.assertEqual(("teilzahlung", "-30,01"), (entry["art"], entry["differenz"]))

    def test_overpayment(self):
        self.assertEqual(("ueberzahlung", "10,00"), (self.categorize("1010.00")["art"],
                                                    self.categorize("1010.00")["differenz"]))

    def test_cash_discount_sum(self):
        result = match([bewegung(1, "2352.00", text="AR-31 abzgl. 2 % Skonto")], [posten("AR-31", "2400.00")])
        self.assertEqual(("48,00", "0,00"), (result["summen"]["skonto_gewaehrt"], result["summen"]["skonto_erhalten"]))

    def test_supplier_cash_discount_is_kept_apart(self):
        result = match([bewegung(1, "-980.00", text="ER-5")], [posten("ER-5", "-1000.00")])
        self.assertEqual(("0,00", "20,00"), (result["summen"]["skonto_gewaehrt"], result["summen"]["skonto_erhalten"]))


class AmbiguityTests(unittest.TestCase):
    def test_two_equal_items_are_never_assigned_silently(self):
        result = match([bewegung(1, "960.00", "Mayr Bau GmbH")],
                       [posten("AR-34", "960.00", "Mayr Bau GmbH"), posten("AR-35", "960.00", "Mayr Bau")])
        self.assertEqual([], result["zugeordnet"])
        [entry] = result["mehrdeutig"]
        self.assertEqual(([["AR-34"], ["AR-35"]], 3), (entry["kandidaten"], entry["stufe"]))
        self.assertEqual([["1"], ["1"]], [p["kandidat_fuer"] for p in result["offen_posten"]])

    def test_same_iban_and_amount_twice(self):
        iban = "AT611904300234573201"
        result = match([bewegung(1, "-80.00", iban=iban)],
                       [posten("ER-1", "-80.00", iban=iban), posten("ER-2", "-80.00", iban=iban)])
        self.assertEqual(2, result["mehrdeutig"][0]["stufe"])

    def test_two_combinations_of_one_partner(self):
        items = [posten(f"AR-{n}", value, "Leitner") for n, value in enumerate(("100.00", "200.00", "300.00", "400.00"))]
        result = match([bewegung(1, "500.00", "Leitner")], items)
        self.assertEqual([["AR-0", "AR-3"], ["AR-1", "AR-2"]], result["mehrdeutig"][0]["kandidaten"])

    def test_reference_already_taken_is_a_question(self):
        result = match([bewegung(1, "100.00", text="AR-7"), bewegung(2, "100.00", text="AR-7 nochmals")],
                       [posten("AR-7", "100.00")])
        self.assertEqual(["1"], [e["bewegung"] for e in result["zugeordnet"]])
        self.assertIn("bereits zugeordnet", result["mehrdeutig"][0]["begruendung"])

    def test_reference_with_wrong_direction(self):
        result = match([bewegung(1, "-100.00", text="AR-7")], [posten("AR-7", "100.00")])
        self.assertIn("Zahlungsrichtung", result["mehrdeutig"][0]["begruendung"])

    def test_reference_naming_a_taken_and_a_free_item(self):
        result = match([bewegung(1, "100.00", text="AR-7"), bewegung(2, "50.00", text="AR-7 und AR-8")],
                       [posten("AR-7", "100.00"), posten("AR-8", "50.00")])
        self.assertIn("schon zugeordnet: AR-7 (Bewegung 1)", result["zugeordnet"][1]["begruendung"])


class OpenItemsTests(unittest.TestCase):
    def test_unmatched_movement_gets_a_hint(self):
        result = match([bewegung(1, "980.00", "Bauer Holzbau"), bewegung(2, "75.00", "Fremd")],
                       [posten("AR-1", "1000.00", "Bauer Holzbau GmbH"), posten("AR-2", "75.00", "Andere")])
        self.assertEqual("offene Posten desselben Partners: AR-1 (1000,00)", result["offen_bank"][0]["hinweis"])
        self.assertEqual("gleicher Betrag, anderer Name: AR-2", result["offen_bank"][1]["hinweis"])
        summen = result["summen"]
        self.assertEqual((2, 2, "1055,00", "1075,00", "0,00"),
                         (summen["offen_bank"], summen["offen_posten"], summen["betrag_offen_bank"],
                          summen["offen_forderungen"], summen["offen_verbindlichkeiten"]))

    def test_receivables_and_payables_are_not_netted(self):
        summen = match([], [posten("AR-1", "960.00"), posten("ER-1", "-415.20")])["summen"]
        self.assertEqual(("960,00", "-415,20"), (summen["offen_forderungen"], summen["offen_verbindlichkeiten"]))

    def test_reference_is_not_found_inside_amounts_or_dates(self):
        movements = [bewegung(1, "120.00", text="Betrag 120,00 EUR vom 12.11.2026"),
                     bewegung(2, "-80.00", text="Rechnung 2026/11")]
        result = match(movements, [posten("120", "120.00", "Gruber"), posten("2026", "-500.00", "Leitner")])
        self.assertEqual([], result["zugeordnet"] + result["mehrdeutig"])
        hit = match([bewegung(1, "120.00", text="Rechnung 120, danke.")], [posten("120", "120.00")])
        self.assertEqual(["120"], hit["zugeordnet"][0]["belege"])

    def test_numbers_in_a_booking_text_do_not_make_a_name_similar(self):
        self.assertFalse(abstimmung.aehnlich("Zahlung 2026 Huber", "AR 2026-001 Leitner"))

    def test_name_similarity(self):
        self.assertTrue(abstimmung.aehnlich("Leitner Kuechen OG", "Leitner Küchen OG"))
        self.assertTrue(abstimmung.aehnlich("Papierhaus Linz GmbH", "PAPIERHAUS-LINZ"))
        self.assertFalse(abstimmung.aehnlich("Mayr Bau GmbH", "Huber GmbH"))
        self.assertFalse(abstimmung.aehnlich("GmbH", "Huber"))
        self.assertTrue(abstimmung.aehnlich("Steinr Holz", "Steiner Holz"))


class InputTests(unittest.TestCase):
    def test_amount_formats(self):
        for raw, value in (("2.400,00", "2400.00"), ("2400,5", "2400.5"), ("2400.00", "2400.00"), ("1.200", "1200"),
                           ("-415,20 €", "-415.20"), ("12", "12")):
            with self.subTest(raw=raw):
                self.assertEqual(Decimal(value), tabellen.parse_any_amount(raw))
        for raw in ("1,2,3", "abc", "1.2345"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                tabellen.parse_any_amount(raw)

    def test_open_items_csv_with_bad_rows(self):
        text = ("﻿Belegnr;Partner;IBAN;Betrag;Fällig\nAR-1;Gruber;AT61 1904 3002 3457 3201;1.200,00;20.11.2026\n"
                "AR-2;Gruber;;zwölf;\nAR-3;Gruber;;0,00;\nAR-4;Mayr;;5,00;2026-11-30\nAR-5;Mayr;;5,00;morgen\n;;;\n")
        items, warnings = abstimmung.offene_posten(text)
        self.assertEqual(["AR-1", "AR-4"], [p.belegnr for p in items])
        self.assertEqual(("AT611904300234573201", "2026-11-20"), (items[0].iban, items[0].faellig))
        self.assertEqual(3, len(warnings))
        self.assertIn("Zeile 3", warnings[0])

    def test_comma_separated_csv_and_missing_columns(self):
        items, _ = abstimmung.offene_posten("belegnr,betrag\nAR-1,12.50\n")
        self.assertEqual(Decimal("12.50"), items[0].betrag)
        with self.assertRaisesRegex(ValueError, "Spalte fehlt: betrag"):
            abstimmung.offene_posten("belegnr;partner\nAR-1;x\n")
        with self.assertRaisesRegex(ValueError, "Spalte fehlt"):
            abstimmung.offene_posten("")

    def test_row_limit(self):
        with patch.object(abstimmung, "MAX_ROWS", 1), self.assertRaisesRegex(ValueError, "mehr als 1 Zeilen"):
            abstimmung.offene_posten("belegnr;betrag\nAR-1;1\nAR-2;2\n")

    def test_items_from_bookings_take_direction_from_the_ledger(self):
        from tests.test_bmd import HEADER

        text = HEADER + "\n" + "\n".join([
            "0;7600;3300;ER-17;14.10.2026;ER;1;20;2;120,00;20,00;Papierhaus Toner",
            "0;2000;4000;AR-5;20.10.2026;AR;1;20;1;2400,00;400,00;Gruber Garderobe",
            "0;7600;3300;GU-2;21.10.2026;ER;2;20;2;30,00;5,00;Papierhaus Gutschrift",
            "0;7790;2800;BA-3;31.10.2026;BA;1;0;0;12,50;0,00;Bankspesen",
            "0;2000;4000;AR-6;kein Datum;AR;1;20;1;10,00;1,67;Fehler",
        ])
        items, warnings = abstimmung.posten_aus_buchungen(text)
        self.assertEqual([("ER-17", "-120.00"), ("AR-5", "2400.00"), ("GU-2", "30.00")],
                         [(p.belegnr, str(p.betrag)) for p in items])
        self.assertEqual(("Papierhaus Toner", "2026-10-14"), (items[0].partner, items[0].faellig))
        self.assertEqual(1, len(warnings))
        with self.assertRaisesRegex(ValueError, "Pflichtspalte fehlt"):
            abstimmung.posten_aus_buchungen("belegnr;betrag\nER-1;1,00\n")

    def test_merge_keeps_the_first_source(self):
        items, warnings = abstimmung.zusammenfuehren([posten("AR-1", "10.00")], [posten("ar-1", "12.00"),
                                                                                 posten("AR-2", "5.00")])
        self.assertEqual([("AR-1", Decimal("10.00")), ("AR-2", Decimal("5.00"))], [(p.belegnr, p.betrag) for p in items])
        self.assertEqual(["Beleg ar-1 steht zweimal mit verschiedenen Beträgen in den offenen Posten; "
                          "verwendet: 10,00"], warnings)
        self.assertEqual([], abstimmung.zusammenfuehren([posten("AR-1", "1")], [posten("AR-1", "1")])[1])

    def test_batch_details_become_separate_movements(self):
        from agentkit import camt
        from tests.test_camt import CAMT_02

        movements = abstimmung.bewegungen(camt.parse_camt_xml(CAMT_02))
        self.assertEqual(["1.1", "1.2", "2"], [m.nr for m in movements])
        self.assertEqual((Decimal("150.00"), "Mayr", "RF18AR5"), (movements[0].betrag, movements[0].name,
                                                                  movements[0].text))
        self.assertEqual((Decimal("-50.00"), "Spesen"), (movements[2].betrag, movements[2].text))
        two = camt.parse_camt_xml(CAMT_02) * 2
        self.assertEqual("1/1.1", abstimmung.bewegungen(two)[0].nr)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name).resolve()

    def args(self, **extra):
        return {"kontoauszug": str(CASE / "kontoauszug-2026-11.xml"),
                "offene_posten": str(CASE / "offene_posten.csv"), **extra}

    def test_eval_case_end_to_end(self):
        target = self.folder / "abstimmung.md"
        result = bmd.call("bank_abgleichen", self.args(ausgabe=str(target)))
        self.assertEqual(str(target), result["abstimmung_md"])
        self.assertEqual({"bewegungen": 5, "zugeordnet": 3, "mehrdeutig": 1, "offen_bank": 1, "offen_posten": 3},
                         {k: result["summen"][k] for k in ("bewegungen", "zugeordnet", "mehrdeutig", "offen_bank",
                                                           "offen_posten")})
        self.assertEqual([(1, "skonto"), (4, "vollstaendig"), (2, "vollstaendig")],
                         [(e["stufe"], e["art"]) for e in result["zugeordnet"]])
        self.assertTrue(result["auszuege"][0]["saldenpruefung"])
        # The written file passes the deterministic checks of the eval case, a silent guess does not.
        erwartet = [item for item in pruefung.fall(CASE)["erwartet"] if item["datei"] == "abstimmung.md"]
        self.assertEqual([], pruefung.bewerten(erwartet, self.folder))
        self.assertEqual(target.read_text(encoding="utf-8"),
                         (CASE / "beispiel_gut" / "abstimmung.md").read_text(encoding="utf-8"))

    def test_bookings_as_open_items_and_no_file_without_ausgabe(self):
        (self.folder / "buchungen.csv").write_text(
            "satzart;konto;gkonto;belegnr;belegdatum;buchsymbol;buchcode;prozent;steuercode;betrag;steuer;text\n"
            "0;7600;3300;ER-23;04.11.2026;ER;1;20;2;120,00;20,00;Papierhaus Linz Kopierpapier\n",
            encoding="cp1252")
        args = {"kontoauszug": str(spezialisten.CATALOG / "bmd-buchungsvorschlag" / "evals" / "kontoauszug-camt"
                                   / "kontoauszug-2026-11.xml"), "buchungen": str(self.folder / "buchungen.csv")}
        result = bmd.call("bank_abgleichen", args)
        self.assertEqual([("2", ["ER-23"], 1)], [(e["bewegung"], e["belege"], e["stufe"]) for e in result["zugeordnet"]])
        self.assertNotIn("abstimmung_md", result)
        self.assertEqual(["1", "3"], [e["bewegung"] for e in result["offen_bank"]])

    def test_markdown_lists_warnings_and_empty_sections(self):
        report = abstimmung.markdown({
            "auszuege": [{"auszug": "A", "konto": "AT23 … 4567", "von": None, "bis": None, "saldenpruefung": False}],
            **match([bewegung(1, "10.00", text="AR-1|x")], [posten("AR-1", "5.00")]), "warnungen": ["Achtung"]})
        self.assertIn("? bis ?; Saldenprüfung: stimmt NICHT", report)
        self.assertIn("Überzahlung 5,00", report)
        self.assertIn("## Warnungen\n\n- Achtung", report)
        self.assertIn("## Bankbewegungen ohne Posten\n\nKeine.", report)
        partial = match([bewegung(1, "50.00", text="AR-1")], [posten("AR-1", "100.00")])
        self.assertIn("Teilzahlung, Rest 50,00 offen",
                      abstimmung.markdown({"auszuege": [], **partial, "warnungen": []}))

    def test_bad_arguments_are_refused(self):
        cases = [
            ({"offene_posten": str(CASE / "offene_posten.csv")}, "kontoauszug"),
            ({"kontoauszug": str(CASE / "kontoauszug-2026-11.xml")}, "offene_posten"),
            (self.args(ausgabe=str(self.folder / "abstimmung.txt")), "ausgabe"),
            (self.args(ausgabe=str(self.folder / "fehlt" / "abstimmung.md")), "ausgabe"),
            (self.args(ausgabe=str(CASE / "offene_posten.csv")), "ausgabe"),
            (self.args(offene_posten=str(CASE / "kanzleivorgaben.md")), "CSV"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments), self.assertRaisesRegex(Fehler, message):
                bmd.call("bank_abgleichen", arguments)
        (self.folder / "posten.csv").write_text("x;y\n1;2\n", encoding="utf-8")
        with self.assertRaisesRegex(Fehler, "posten.csv: Spalte fehlt"):
            bmd.call("bank_abgleichen", self.args(offene_posten=str(self.folder / "posten.csv")))
        (self.folder / "kaputt.xml").write_bytes(b"<kein")
        with self.assertRaisesRegex(Fehler, "kaputt.xml"):
            bmd.call("bank_abgleichen", self.args(kontoauszug=str(self.folder / "kaputt.xml")))


class EvalCaseTests(unittest.TestCase):
    def test_case_loads_and_requires_the_tool(self):
        spec = pruefung.fall(CASE)
        self.assertIn("mcp__agentkit-bmd__bank_abgleichen", spec["werkzeuge"])
        self.assertIn("bankabstimmung", [c.name for c in pruefung.faelle("bmd-buchungsvorschlag")])


if __name__ == "__main__":
    unittest.main()
