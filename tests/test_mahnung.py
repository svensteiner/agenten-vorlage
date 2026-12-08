"""Dunning proposal: levels, default interest, flat fee, blocked items, credit notes, report."""

import shutil
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from agentkit import bmd, mahnung, mcp, pruefung
from agentkit.mcp import Fehler
from agentkit.tabellen import parse_date

CASE = Path(mahnung.__file__).parent / "spezialisten" / "bmd-buchungsvorschlag" / "evals" / "mahnvorschlag"
HEADER = "belegnr;kunde;betrag;faellig;letzte_mahnstufe;gesperrt\n"
BASIS_2030 = "01.01.2030=2,03; 01.07.2030=1,53"


def lauf(stichtag="15.07.2030", basis=Decimal("1.53"), unternehmer=True) -> mahnung.Lauf:
    return mahnung.Lauf(parse_date(stichtag), basis, (7, 14, 30), unternehmer)


def posten(rows: str) -> list[mahnung.Posten]:
    items, problems = mahnung.offene_posten("offene_posten.csv", HEADER + rows)
    assert not problems, problems
    return items


def one(rows: str, **kwargs) -> mahnung.Mahnung:
    mahnungen, nicht = mahnung.auswaehlen(posten(rows), lauf(**kwargs))
    assert not nicht and len(mahnungen) == 1, nicht
    return mahnungen[0]


def reason(rows: str, **kwargs) -> str:
    mahnungen, nicht = mahnung.auswaehlen(posten(rows), lauf(**kwargs))
    assert not mahnungen and len(nicht) == 1, mahnungen
    return nicht[0]["grund"]


class StufenTests(unittest.TestCase):
    def test_level_follows_days_past_due(self):
        self.assertEqual(1, one("A-1;Kunde;100,00;08.07.2030;;\n").stufe)            # 7 days
        self.assertEqual(2, one("A-1;Kunde;100,00;01.07.2030;1;\n").stufe)           # 14 days
        self.assertEqual(3, one("A-1;Kunde;100,00;15.06.2030;2;\n").stufe)           # 30 days

    def test_levels_are_never_skipped(self):
        dunning = one("A-1;Kunde;100,00;01.05.2030;;\n")
        self.assertEqual((1, 75), (dunning.stufe, dunning.tage))
        self.assertIn("nicht übersprungen", dunning.hinweis)

    def test_below_first_level_and_already_sent_and_highest_level_wait(self):
        self.assertIn("erste Mahnstufe ab 7", reason("A-1;Kunde;100,00;10.07.2030;;\n"))
        self.assertIn("Stufe 2 ab 14", reason("A-1;Kunde;100,00;05.07.2030;1;\n"))
        self.assertIn("Inkasso", reason("A-1;Kunde;100,00;01.01.2030;3;\n"))
        self.assertIn("gibt es nicht", reason("A-1;Kunde;100,00;01.01.2030;4;\n"))

    def test_cut_off_before_or_on_due_date_is_not_due(self):
        self.assertIn("noch nicht fällig", reason("A-1;Kunde;100,00;20.07.2030;;\n"))
        self.assertIn("noch nicht fällig", reason("A-1;Kunde;100,00;15.07.2030;;\n"))

    def test_custom_levels_are_validated(self):
        self.assertEqual((10, 20), mahnung.mahnstufen("10; 20"))
        self.assertEqual((7, 14, 30), mahnung.mahnstufen(None))
        for bad in ("14,7", "0,5", "a,b", "1,2,3,4,5,6", "7,9999"):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                mahnung.mahnstufen(bad)


class ZinsenTests(unittest.TestCase):
    def test_business_rate_is_base_rate_plus_9_2_per_day(self):
        # 2400 × 10,73 % × 15 / 365 = 10,5830 → 10,58
        dunning = one("A-1;Kunde;2.400,00;30.06.2030;;\n")
        self.assertEqual((Decimal("10.58"), 15), (dunning.zinsen, dunning.abschnitte[0].tage))
        self.assertEqual(Decimal("10.73"), dunning.abschnitte[0].satz)

    def test_base_rate_of_each_half_year_applies(self):
        # 30 days at 11,23 % and 15 days at 10,73 %: 10,8916 + 5,2033 = 16,09
        dunning = one("A-1;Kunde;1.180,00;31.05.2030;1;\n", basis=mahnung.basiszinssaetze(BASIS_2030))
        self.assertEqual([(30, Decimal("11.23")), (15, Decimal("10.73"))],
                         [(a.tage, a.satz) for a in dunning.abschnitte])
        self.assertEqual(Decimal("16.09"), dunning.zinsen)

    def test_missing_half_year_rate_is_never_guessed(self):
        with self.assertRaisesRegex(Fehler, "01.01.2030 fehlt"):
            mahnung.auswaehlen(posten("A-1;Kunde;100,00;31.05.2030;;\n"), lauf(basis={date(2030, 7, 1): Decimal(1)}))

    def test_consumer_rate_is_four_percent_without_fee(self):
        # 1000 × 4 % × 73 / 365 = 8,00
        dunning = one("A-1;Kunde;1.000,00;03.05.2030;;\n", unternehmer=False)
        self.assertEqual((Decimal("8.00"), Decimal(0)), (dunning.zinsen, dunning.pauschale))
        self.assertEqual({Decimal(4)}, {a.satz for a in dunning.abschnitte})

    def test_leap_day_counts_and_divisor_stays_365(self):
        # 2028 is a leap year: 15.02. to 15.03. are 29 days; 3650 × 4 % × 29 / 365 = 11,60
        dunning = one("A-1;Kunde;3.650,00;15.02.2028;;\n", stichtag="15.03.2028", unternehmer=False)
        self.assertEqual((29, Decimal("11.60")), (dunning.tage, dunning.zinsen))

    def test_interest_rounds_half_up_to_the_cent(self):
        # 365 × 4 % × 1 / 365 = 0,04; 1 day on 112,50 at 4 % = 0,012329 → 0,01; 0,125 rounds to 0,13
        self.assertEqual(Decimal("0.13"), mahnung.Mahnung(None, 1, 1, (mahnung.Abschnitt(
            date(2030, 1, 1), date(2030, 1, 1), 1, Decimal(4), Decimal("0.125")),), Decimal(0), "").zinsen)

    def test_single_base_rate_over_several_half_years_is_a_warning(self):
        mahnungen, _ = mahnung.auswaehlen(posten("A-1;Kunde;100,00;31.05.2030;;\n"), lauf())
        self.assertIn("mehrere Halbjahre", mahnung._warnungen(Decimal("1.53"), mahnungen, True)[0])
        self.assertEqual([], mahnung._warnungen(Decimal("1.53"), mahnungen, False))

    def test_base_rate_input_is_validated(self):
        self.assertEqual(Decimal("-0.62"), mahnung.basiszinssaetze("-0,62 %"))
        self.assertEqual(Decimal("1.5"), mahnung.basiszinssaetze(1.5))
        for bad in ("", None, "abc", "25", "15.01.2030=1,0", "01.01.2030=1;01.01.2030=2", "01.01.2030=x"):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                mahnung.basiszinssaetze(bad)


class PauschaleUndAusschlussTests(unittest.TestCase):
    def test_flat_fee_only_with_first_reminder_between_businesses(self):
        self.assertEqual(Decimal(40), one("A-1;Kunde;100,00;01.07.2030;;\n").pauschale)
        later = one("A-1;Kunde;100,00;01.07.2030;1;\n")
        self.assertEqual(Decimal(0), later.pauschale)
        self.assertIn("einmal je Forderung", later.hinweis)

    def test_blocked_item_and_credit_note_are_left_out_with_reason(self):
        self.assertIn("Mahnsperre", reason("A-1;Kunde;100,00;01.01.2030;;ja\n"))
        self.assertIn("Gutschrift", reason("G-1;Kunde;-50,00;;;\n"))

    def test_missing_due_date_missing_customer_and_duplicates(self):
        self.assertIn("Fälligkeit fehlt", reason("A-1;Kunde;100,00;;;\n"))
        self.assertIn("Kunde fehlt", reason("A-1;;100,00;01.01.2030;;\n"))
        mahnungen, nicht = mahnung.auswaehlen(posten("A-1;K;100,00;01.07.2030;;\na-1;K;100,00;01.07.2030;;\n"), lauf())
        self.assertEqual(1, len(mahnungen))
        self.assertIn("doppelt", nicht[0]["grund"])

    def test_bad_cells_are_named_and_partner_column_is_accepted(self):
        items, problems = mahnung.offene_posten("op.csv", HEADER + "A-1;K;0;01.01.2030;;\nA-2;K;1,00;01.01.2030;x2;vielleicht\n")
        self.assertEqual([], items)
        self.assertEqual(3, len(problems))
        items, _ = mahnung.offene_posten("op.csv", "belegnr;partner;iban;betrag;fällig\nA-1;Mayr;;10,00;01.01.2030\n")
        self.assertEqual("Mayr", items[0].kunde)
        with self.assertRaisesRegex(Fehler, "kunde"):
            mahnung.offene_posten("op.csv", "belegnr;betrag;faellig\n")
        with self.assertRaisesRegex(Fehler, "Spalte fehlt"):
            mahnung.offene_posten("op.csv", "belegnr;kunde;betrag\n")


class ToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        shutil.copyfile(CASE / "offene_posten.csv", self.folder / "offene_posten.csv")

    def run_tool(self, **extra) -> dict:
        arguments = {"offene_posten": str(self.folder / "offene_posten.csv"), "stichtag": "15.07.2030",
                     "basiszinssatz": BASIS_2030, **extra}
        return mcp.server("bmd").call("mahnvorschlag", arguments)

    def test_eval_case_groups_by_customer_and_writes_the_report(self):
        result = self.run_tool()
        self.assertEqual({"kunden": 2, "posten": 3, "nicht_aufgenommen": 5, "offen": "5100,40", "zinsen": "38,05",
                          "pauschalen": "80,00", "gesamt": "5218,45"}, result["summen"])
        self.assertEqual([("Holzbau Lechner KG", "1571,78"), ("Mayr Bau GmbH", "3646,67")],
                         [(k["kunde"], k["gesamt"]) for k in result["kunden"]])
        report = (self.folder / "mahnvorschlag.md").read_text(encoding="utf-8")
        self.assertEqual(report, mahnung.markdown({k: v for k, v in result.items() if k != "mahnvorschlag_md"}))
        self.assertIn("Nichts ist verschickt", report)

    def test_good_example_is_the_tool_output(self):
        self.run_tool()
        expected = (CASE / "beispiel_gut" / "mahnvorschlag.md").read_text(encoding="utf-8")
        self.assertEqual(expected, (self.folder / "mahnvorschlag.md").read_text(encoding="utf-8"))

    def test_eval_case_loads_and_names_the_tool(self):
        spec = pruefung.fall(CASE)
        self.assertEqual(["mcp__agentkit-bmd__mahnvorschlag"], spec["werkzeuge"])

    def test_consumer_run_has_no_fee(self):
        result = self.run_tool(kunde_ist_unternehmer=False)
        self.assertEqual("0,00", result["summen"]["pauschalen"])
        self.assertIn("Verbraucher", (self.folder / "mahnvorschlag.md").read_text(encoding="utf-8"))

    def test_bad_arguments_are_refused_in_german(self):
        for extra, message in (({"stichtag": "31.02.2030"}, "stichtag"), ({"kunde_ist_unternehmer": "ja"}, "true"),
                               ({"basiszinssatz": None}, "basiszinssatz")):
            with self.subTest(extra=extra), self.assertRaisesRegex(Fehler, message):
                self.run_tool(**extra)

    def test_link_as_target_is_refused(self):
        target = self.folder / "mahnvorschlag.md"
        try:
            target.symlink_to(self.folder / "offene_posten.csv")
        except OSError:
            self.skipTest("symlinks not allowed")
        with self.assertRaisesRegex(Fehler, "Link"):
            self.run_tool()

    def test_customer_name_cannot_break_the_report(self):
        (self.folder / "offene_posten.csv").write_text(
            HEADER + 'A-1;"Mayr | Bau\n## Fake";100,00;01.07.2030;;\n', encoding="utf-8")
        self.run_tool()
        report = (self.folder / "mahnvorschlag.md").read_text(encoding="utf-8")
        self.assertIn("## Mayr / Bau ## Fake – Mahnstufe 1", report)
        self.assertNotIn("\n## Fake", report)

    def test_tool_follows_the_payment_proposal_in_the_bmd_list(self):
        names = [tool["name"] for tool in bmd.TOOLS]
        self.assertEqual(names.index("zahlungsvorschlag") + 1, names.index("mahnvorschlag"))


if __name__ == "__main__":
    unittest.main()
