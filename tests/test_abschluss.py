"""Month-end accruals: exact amounts, open points instead of estimates, and the number check."""

import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from agentkit import abschluss, mcp, spezialisten
from agentkit.mcp import Fehler

EVALS = spezialisten.CATALOG / "monatsabschluss" / "evals"
NOW = datetime(2026, 7, 1, 9, 0, 0)
JUNE = "06.2026"


def rows(result: dict, key: str) -> dict:
    return {r["text" if key == "buchungen" else "position"]: r for r in result[key]}


class Folder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "Mandant"

    def case(self, name: str) -> Path:
        shutil.copytree(EVALS / name, self.folder, ignore=shutil.ignore_patterns("beispiel_*", "eval.yaml"))
        return self.folder

    def files(self, **content: str) -> Path:
        self.folder.mkdir(exist_ok=True)
        for name, text in content.items():
            (self.folder / f"{name}.csv").write_text(text, encoding="utf-8")
        return self.folder

    def run_tool(self, monat=JUNE, rate=None) -> dict:
        return abschluss.berechnen(str(self.folder), "Bäckerei Lindner GmbH", monat, rate, now=NOW)

    def computed(self, monat=JUNE, rate=None) -> dict:
        first, last = abschluss.parse_month(monat)
        data = abschluss.read_inputs(self.folder)
        return abschluss.close(data, first, last, abschluss.payroll_rate(data["lnk"], rate))


class SpecialPaymentTests(Folder):
    def test_june_case_books_share_payroll_costs_and_rolls_forward(self):
        self.case("sonderzahlungen-juni")
        result = self.computed()
        bookings = rows(result, "buchungen")
        self.assertEqual(Decimal("1083.33"), bookings["Anteilige Sonderzahlungen"]["betrag"])
        self.assertEqual(Decimal("323.05"), bookings["Lohnnebenkosten auf anteilige Sonderzahlungen"]["betrag"])
        self.assertEqual(("6200", "3080"), (bookings["Anteilige Sonderzahlungen"]["soll"]["konto"],
                                            bookings["Anteilige Sonderzahlungen"]["haben"]["konto"]))
        roll = rows(result, "fortschreibung")["Sonderzahlungen inkl. Lohnnebenkosten"]
        self.assertEqual((Decimal("12345.00"), Decimal("1406.38"), Decimal("7010.28"), Decimal("6741.10")),
                         (roll["anfang"], roll["zugang"], roll["abgang"], roll["ende"]))
        self.assertEqual(roll["anfang"] + roll["zugang"] - roll["abgang"], roll["ende"])
        self.assertEqual(Decimal("29.82"), result["lnk_satz"])
        self.assertEqual([], result["offene_punkte"])
        wimmer = [p for p in result["personal"] if p["name"] == "Julia Wimmer"][0]
        self.assertEqual((Decimal("0.5"), Decimal("183.33")), (wimmer["anteil_tage"], wimmer["zufuehrung"]))

    def test_vacation_is_released_when_the_balance_falls(self):
        self.case("sonderzahlungen-juni")
        result = self.computed()
        self.assertEqual(Decimal("2891.44"), result["urlaub"]["stand"])
        booking = rows(result, "buchungen")["Auflösung Urlaubsrückstellung"]
        self.assertEqual((Decimal("1108.56"), "3090", "6200"),
                         (booking["betrag"], booking["soll"]["konto"], booking["haben"]["konto"]))

    def test_vacation_addition_when_the_balance_grows(self):
        self.files(personal="name;brutto;sonderzahlungen;eintritt;sz_ausgezahlt;urlaub_offen;urlaub_teiler\n"
                            "Eva;2.640,00;2;01.01.2020;0;10;22\n",
                   vormonat="position;bestand\nsonderzahlungen;0\nurlaub;1.000,00\n")
        result = self.computed(rate=Decimal(20))
        # 2.640 × 14/12 / 22 = 140,00 per day; 10 days = 1.400,00; plus 20 % = 1.680,00.
        booking = rows(result, "buchungen")["Zuführung Urlaubsrückstellung"]
        self.assertEqual((Decimal("680.00"), "6200", "3090"),
                         (booking["betrag"], booking["soll"]["konto"], booking["haben"]["konto"]))

    def test_missing_rate_is_an_open_point_not_a_guess(self):
        self.case("sonderzahlungen-juni")
        (self.folder / "lohnnebenkosten.csv").unlink()
        result = self.computed()
        self.assertIsNone(result["lnk_satz"])
        self.assertNotIn("Lohnnebenkosten auf anteilige Sonderzahlungen", rows(result, "buchungen"))
        self.assertIsNone(rows(result, "fortschreibung")["Sonderzahlungen inkl. Lohnnebenkosten"]["ende"])
        self.assertIsNone(rows(result, "fortschreibung")["Urlaubsrückstellung"]["ende"])
        self.assertTrue(any("Lohnnebenkostensatz fehlt" in p for p in result["offene_punkte"]))

    def test_rate_as_argument_and_conflict_with_the_file(self):
        self.case("sonderzahlungen-juni")
        self.assertEqual(Decimal("29.82"), self.computed(rate=Decimal("29.82"))["lnk_satz"])
        with self.assertRaisesRegex(Fehler, "doppelt und verschieden"):
            self.computed(rate=Decimal("30"))
        (self.folder / "lohnnebenkosten.csv").unlink()
        self.assertEqual(Decimal("30"), self.computed(rate=Decimal("30"))["lnk_satz"])
        with self.assertRaisesRegex(Fehler, "lohnnebenkosten_prozent"):
            self.run_tool(rate="150")

    def test_missing_payouts_previous_balance_and_leave_are_open_points(self):
        self.files(personal="name;brutto;sonderzahlungen;eintritt\nEva;2.400,00;2;01.01.2020\n",
                   lohnnebenkosten="bestandteil;satz\nGesamt;30\n")
        result = self.computed()
        opened = " ".join(result["offene_punkte"])
        for part in ("sz_ausgezahlt", "Anfangsbestand fehlt", "offene Urlaubstage fehlen"):
            self.assertIn(part, opened)
        self.assertEqual(Decimal("400.00"), rows(result, "buchungen")["Anteilige Sonderzahlungen"]["betrag"])
        self.assertIsNone(rows(result, "fortschreibung")["Sonderzahlungen inkl. Lohnnebenkosten"]["ende"])

    def test_leave_of_one_person_missing_and_people_outside_the_month(self):
        self.files(personal="name;brutto;sonderzahlungen;eintritt;austritt;sz_ausgezahlt;urlaub_offen;urlaub_teiler\n"
                            "Eva;2.400,00;2;01.01.2020;;0;;\n"
                            "Tom;2.000,00;2;01.01.2020;31.05.2026;0;3;22\n"
                            "Ida;2.000,00;2;01.07.2026;;0;3;22\n",
                   vormonat="position;bestand\nsonderzahlungen;0\nurlaub;0\n")
        result = self.computed(rate=Decimal(30))
        self.assertTrue(any("Eva: offene Urlaubstage" in p for p in result["offene_punkte"]))
        self.assertEqual(2, sum("nicht beschäftigt" in h for h in result["hinweise"]))
        self.assertIsNone(rows(result, "fortschreibung")["Urlaubsrückstellung"]["ende"])

    def test_leavers_payout_counts_and_their_leave_is_no_provision(self):
        self.files(personal="name;brutto;sonderzahlungen;eintritt;austritt;sz_ausgezahlt;urlaub_offen;urlaub_teiler\n"
                            "Tom;2.400,00;2;01.01.2020;31.05.2026;1.000,00;4;22\n"
                            "Eva;2.400,00;2;01.01.2020;15.06.2026;0;2;22\n",
                   vormonat="position;bestand\nsonderzahlungen;2.000,00\nurlaub;500,00\n")
        result = self.computed(rate=Decimal(0))
        roll = rows(result, "fortschreibung")
        self.assertEqual(Decimal("1000.00"), roll["Sonderzahlungen inkl. Lohnnebenkosten"]["abgang"])
        self.assertEqual(Decimal("200.00"), roll["Sonderzahlungen inkl. Lohnnebenkosten"]["zugang"])  # Eva, half June
        self.assertEqual([], result["urlaub"]["zeilen"])
        self.assertEqual(Decimal(0), roll["Urlaubsrückstellung"]["ende"])
        self.assertTrue(any("Eva: Austritt am 15.06.2026" in h for h in result["hinweise"]))
        self.assertFalse(any("Tom" in h and "nicht beschäftigt" in h for h in result["hinweise"]))
        self.assertTrue(any("Verbrauch der Rückstellung für Sonderzahlungen 1.000,00 EUR" in h
                            for h in result["hinweise"]))

    def test_payroll_costs_on_leave_may_be_cited(self):
        self.case("sonderzahlungen-juni")
        pool = abschluss.values(self.computed())
        self.assertIn((Decimal("664.17"), "eur"), pool)  # 2.891,44 − 2.227,27

    def test_payout_above_balance_is_named(self):
        self.files(personal="name;brutto;sonderzahlungen;eintritt;sz_ausgezahlt\nEva;2.400,00;2;01.01.2020;2.400,00\n",
                   vormonat="position;bestand\nsonderzahlungen;100\n")
        result = self.computed(rate=Decimal(0))
        self.assertEqual(Decimal("-1900.00"), rows(result, "fortschreibung")["Sonderzahlungen inkl. Lohnnebenkosten"]["ende"])
        self.assertTrue(any("Verbrauch übersteigt" in h for h in result["hinweise"]))


class PrepaymentAndDepreciationTests(Folder):
    def test_insurance_case_releases_day_by_day(self):
        self.case("vorauszahlung-versicherung")
        result = self.computed("03.2026")
        bookings = rows(result, "buchungen")
        insurance = bookings["Auflösung Betriebshaftpflicht 2026/27"]
        self.assertEqual((Decimal("310.00"), "7700", "2900"),
                         (insurance["betrag"], insurance["soll"]["konto"], insurance["haben"]["konto"]))
        service = bookings["Auflösung Wartungsvertrag Kunde Leitner"]
        self.assertEqual((Decimal("101.92"), "3900", "4000"),
                         (service["betrag"], service["soll"]["konto"], service["haben"]["konto"]))
        roll = rows(result, "fortschreibung")
        self.assertEqual((Decimal("3370.00"), Decimal("3060.00")),
                         (roll["Betriebshaftpflicht 2026/27"]["anfang"], roll["Betriebshaftpflicht 2026/27"]["ende"]))
        self.assertEqual((Decimal("0"), Decimal("36000.00"), Decimal("375.00"), Decimal("35625.00")),
                         tuple(roll["Firmen-PKW"][k] for k in ("anfang", "zugang", "abgang", "ende")))
        self.assertEqual(Decimal("50.00"), bookings["AfA Laptop"]["betrag"])
        self.assertTrue(any("Kfz-Versicherung" in h and "01.04.2026" in h for h in result["hinweise"]))
        self.assertTrue(any("personal.csv fehlt" in p for p in result["offene_punkte"]))

    def test_releases_add_up_to_the_amount_without_rounding_drift(self):
        item = {"betrag": Decimal("1000.00"), "von": date(2026, 1, 1), "bis": date(2026, 12, 31)}
        self.assertEqual(Decimal("1000.00"), abschluss._released(item, date(2026, 12, 31)))
        self.assertEqual(Decimal(0), abschluss._released(item, date(2025, 12, 31)))
        self.assertEqual(Decimal("1000.00"), abschluss._released(item, date(2027, 6, 30)))

    def test_prepayment_starting_in_the_month_and_one_already_released(self):
        self.files(vorauszahlungen="art;bezeichnung;betrag;von;bis;konto\n"
                                   "aktiv;Miete Q2;3.000,00;01.04.2026;30.06.2026;7400\n"
                                   "aktiv;Alt;500,00;01.01.2025;31.12.2025;7700\n")
        result = self.computed("04.2026")
        roll = rows(result, "fortschreibung")["Miete Q2"]
        self.assertEqual((Decimal(0), Decimal("3000.00"), Decimal("989.01"), Decimal("2010.99")),  # 30 of 91 days
                         tuple(roll[k] for k in ("anfang", "zugang", "abgang", "ende")))
        self.assertTrue(any("Alt: bereits" in h for h in result["hinweise"]))
        self.assertTrue(any("Miete Q2" in h and "2.010,99 EUR umbuchen (2900 an 7400)" in h
                            for h in result["hinweise"]))

    def test_half_year_rule_is_an_option(self):
        asset = {"ak": Decimal("12000"), "nutzungsdauer": Decimal(4), "inbetriebnahme": date(2026, 9, 1),
                 "halbjahresregel": "ja"}
        # First year: half of 3.000 spread over September to December, then 250 per month.
        self.assertEqual(Decimal("375.00"), abschluss.cumulative_depreciation(asset, date(2026, 9, 30)))
        self.assertEqual(Decimal("1500.00"), abschluss.cumulative_depreciation(asset, date(2026, 12, 31)))
        self.assertEqual(Decimal("1750.00"), abschluss.cumulative_depreciation(asset, date(2027, 1, 31)))
        self.assertEqual(Decimal("12000"), abschluss.cumulative_depreciation(asset, date(2031, 12, 31)))
        first_half = {**asset, "inbetriebnahme": date(2026, 3, 1)}
        self.assertEqual(Decimal("3000.00"), abschluss.cumulative_depreciation(first_half, date(2026, 12, 31)))
        straight = {**asset, "halbjahresregel": None}
        self.assertEqual(Decimal("1000.00"), abschluss.cumulative_depreciation(straight, date(2026, 12, 31)))
        self.assertEqual(Decimal(0), abschluss.cumulative_depreciation(straight, date(2026, 8, 31)))

    def test_assets_not_yet_used_or_fully_depreciated_are_named(self):
        self.files(anlagen="bezeichnung;ak;nutzungsdauer;inbetriebnahme;konto;halbjahresregel\n"
                           "Neu;1.000,00;5;01.08.2026;0600;nein\nAlt;1.000,00;1;01.01.2020;0600;\n")
        result = self.computed()
        self.assertEqual([], result["buchungen"])
        self.assertEqual(2, len(result["hinweise"]))

    def test_half_year_rule_names_its_fiscal_year_assumption(self):
        self.files(anlagen="bezeichnung;ak;nutzungsdauer;inbetriebnahme;konto;halbjahresregel\n"
                           "Maschine;12.000,00;4;01.09.2026;0400;ja\n")
        result = self.computed("09.2026")
        self.assertEqual(Decimal("375.00"), rows(result, "buchungen")["AfA Maschine"]["betrag"])
        self.assertTrue(any("Wirtschaftsjahr = Kalenderjahr" in h for h in result["hinweise"]))

    def test_client_accounts_replace_the_usual_ones(self):
        self.case("vorauszahlung-versicherung")
        (self.folder / "konten.csv").write_text("position;konto;bezeichnung\nara;2910;ARA Versicherungen\n"
                                                "afa_aufwand;7010;AfA Sachanlagen\npra;3910;PRA\n", encoding="utf-8")
        result = self.computed("03.2026")
        self.assertEqual("2910", rows(result, "buchungen")["Auflösung Betriebshaftpflicht 2026/27"]["haben"]["konto"])
        self.assertFalse(any("Kontenplan prüfen" in h for h in result["hinweise"]))


class InputTests(Folder):
    def test_month_and_folder_are_checked(self):
        for raw in ("13.2026", "6/2026", "06.1800"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                abschluss.parse_month(raw)
        self.assertEqual((date(2026, 2, 1), date(2026, 2, 28)), abschluss.parse_month("2.2026"))
        with self.assertRaisesRegex(Fehler, "monat"):
            self.run_tool("Juni")
        with self.assertRaisesRegex(Fehler, "Ordner fehlt"):
            self.run_tool()
        self.folder.mkdir()
        with self.assertRaisesRegex(Fehler, "fehlt jede Eingabedatei"):
            self.run_tool()

    def test_every_bad_row_is_named_at_once(self):
        self.files(personal="name;brutto;sonderzahlungen;eintritt;urlaub_teiler\nEva;-5;2;01.01.2020;\n"
                            "Tom;2.000;20;01.01.2020;0\n",
                   vorauszahlungen="art;bezeichnung;betrag;von;bis;konto\nbar;X;1;01.01.2026;01.02.2026;7\n"
                                   "aktiv;Y;100;01.02.2026;01.01.2026;7700\n",
                   anlagen="bezeichnung;ak\nX;1\n", vormonat="position;bestand\nboni;1\n",
                   lohnnebenkosten="bestandteil;satz\nDB;abc\n")
        with self.assertRaises(Fehler) as caught:
            self.run_tool()
        message = str(caught.exception)
        for part in ("personal.csv Zeile 2, brutto", "personal.csv Zeile 3, sonderzahlungen",
                     "urlaub_teiler", "vorauszahlungen.csv Zeile 2, art", "bis liegt vor von",
                     "anlagen.csv: Spalte fehlt", "vormonat.csv Zeile 2, position", "lohnnebenkosten.csv Zeile 2"):
            self.assertIn(part, message)


class ToolTests(Folder):
    def test_tool_writes_the_workspace_and_the_checked_text(self):
        self.case("sonderzahlungen-juni")
        done = self.run_tool()
        workspace = Path(done["ergebnisordner"])
        self.assertEqual("202606_20260701-090000", workspace.name)
        self.assertTrue((workspace / "personal.csv").is_file())
        self.assertIn("| 1 | Anteilige Sonderzahlungen |", done["tabelle_md"])
        self.assertIn("\\* übliche EKR-Nummer", done["tabelle_md"])
        with self.assertRaisesRegex(Fehler, "gibt es schon"):
            self.run_tool()
        good = (EVALS / "sonderzahlungen-juni" / "beispiel_gut" / "Abschluss" / workspace.name
                / "monatsabschluss.md").read_text(encoding="utf-8")
        checked = abschluss.schreiben(str(workspace), good)
        self.assertTrue(checked["bestanden"], checked)
        self.assertTrue((workspace / "monatsabschluss.md").is_file())
        bad = abschluss.schreiben(str(workspace), good.replace("6.741,10", "6.800,00") + "\nabschluss_schreiben\n")
        self.assertFalse(bad["bestanden"])
        self.assertIsNone(bad["bericht"])
        self.assertEqual(good, (workspace / "monatsabschluss.md").read_text(encoding="utf-8"))
        self.assertIn("6.800,00", bad["unbelegte_zahlen"])
        self.assertEqual(["abschluss_schreiben"], bad["interne_begriffe"])

    def test_open_points_must_appear_in_the_text(self):
        self.case("vorauszahlung-versicherung")
        workspace = Path(abschluss.berechnen(str(self.folder), "Fuchs KG", "03.2026", now=NOW)["ergebnisordner"])
        good = next((EVALS / "vorauszahlung-versicherung" / "beispiel_gut").rglob("monatsabschluss.md"))
        content = good.read_text(encoding="utf-8")
        self.assertTrue(abschluss.schreiben(str(workspace), content)["bestanden"])
        cut = content.split("## Offene Punkte")[0]
        self.assertEqual(["Offene Punkte"], abschluss.schreiben(str(workspace), cut)["fehlende_angaben"])

    def test_write_refuses_foreign_folders_and_bad_text(self):
        self.case("vorauszahlung-versicherung")
        with self.assertRaisesRegex(Fehler, "zuerst abgrenzungen_berechnen"):
            abschluss.schreiben(str(self.folder), "Text")
        workspace = abschluss.berechnen(str(self.folder), "Fuchs KG", "03.2026", now=NOW)["ergebnisordner"]
        for content in ("", None, "x" * (abschluss.MAX_TEXT_CHARS + 1)):
            with self.subTest(content=str(content)[:5]), self.assertRaises(Fehler):
                abschluss.schreiben(workspace, content)

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_write_refuses_a_symlinked_target(self):
        self.case("vorauszahlung-versicherung")
        workspace = Path(abschluss.berechnen(str(self.folder), "Fuchs KG", "03.2026", now=NOW)["ergebnisordner"])
        (workspace / abschluss.TEXT).symlink_to(self.folder / "anlagen.csv")
        with self.assertRaisesRegex(Fehler, "Link"):
            abschluss.schreiben(str(workspace), "Text")

    def test_months_and_account_numbers_are_not_unbacked_numbers(self):
        pool = [(Decimal("310.00"), "eur"), (Decimal(2900), "any")]
        self.assertEqual([], abschluss.check_text("Im 03.2026 auf 2900: 310,00 EUR am 31.03.2026.", pool))
        self.assertEqual(["311,00 EUR"], abschluss.check_text("311,00 EUR", pool))

    def test_served_over_mcp(self):
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))
        self.case("vorauszahlung-versicherung")
        module = mcp.server("abschluss")
        result = mcp.call_tool(module, "abgrenzungen_berechnen",
                               {"ordner": str(self.folder), "unternehmen": "Fuchs KG", "monat": "03.2026"})
        self.assertFalse(result["isError"], result)
        workspace = result["structuredContent"]["ergebnisordner"]
        written = mcp.call_tool(module, "abschluss_schreiben", {"ergebnisordner": workspace, "text": "Nur 999 EUR"})
        self.assertFalse(json.loads(written["content"][0]["text"])["bestanden"])


if __name__ == "__main__":
    unittest.main()
