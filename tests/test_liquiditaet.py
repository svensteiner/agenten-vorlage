"""13-week liquidity forecast: roll-forward, lowest point, band, risks and the number check."""

import json
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from agentkit import finanzanalyse, liquiditaet, mcp, tabellen, zahlungen
from agentkit.mcp import Fehler

EVALS = Path(liquiditaet.__file__).resolve().parent / "spezialisten" / "liquiditaetsvorschau" / "evals"
NOW = datetime(2026, 12, 1, 9, 0)
EVAL_NOW = datetime(2030, 12, 1, 9, 0)  # the eval case is set in 2030 so that it never ages

BANK = "konto;datum;kontostand;rahmen\nGeschäftskonto;01.12.2026;10.000,00;5.000,00\n"
POSTEN = ("art;partner;betrag;faellig\n"
          "debitor;Kunde A;6.000,00;03.12.2026\n"
          "kreditor;Lieferant B;4.000,00;09.12.2026\n"
          "debitor;Kunde A;8.000,00;20.01.2027\n")
HISTORIE_A = ("partner;rechnungsdatum;faellig;bezahlt\n"
              "Kunde A;01.06.2026;01.07.2026;11.07.2026\n"
              "Kunde A;01.07.2026;31.07.2026;10.08.2026\n"
              "Kunde A;01.08.2026;31.08.2026;10.09.2026\n")
TERMINE = "datum;bezeichnung;gruppe;betrag\n22.12.2026;Weihnachtsremuneration;Personal;20.000,00\n"


def week(result: dict, number: int) -> dict:
    return result["wochen"][number - 1]


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "Mandant"
        self.folder.mkdir()

    def write(self, **files: str) -> None:
        for name, content in files.items():
            (self.folder / f"{name}.csv").write_text(content, encoding="utf-8")

    def run_forecast(self, stichtag: date | None = None) -> dict:
        return liquiditaet.forecast(liquiditaet.read_inputs(self.folder), stichtag)

    def test_each_week_ends_where_the_next_begins(self):
        self.write(bank=BANK, offene_posten=POSTEN, termine=TERMINE)
        result = self.run_forecast()
        rows = result["wochen"]
        self.assertEqual(13, len(rows))
        self.assertEqual(Decimal("10000"), rows[0]["anfang"])
        for before, after in zip(rows, rows[1:]):
            self.assertEqual(before["ende"], after["anfang"])
        for row in rows:
            self.assertEqual(row["anfang"] + row["summe_ein"] - row["summe_aus"], row["ende"])
        self.assertEqual((date(2026, 12, 1), date(2026, 12, 7)), (rows[0]["von"], rows[0]["bis"]))
        self.assertEqual(date(2027, 3, 1), rows[-1]["bis"])

    def test_lowest_point_names_its_week_and_the_shortfall(self):
        self.write(bank=BANK, offene_posten=POSTEN, termine=TERMINE)
        result = self.run_forecast()
        # 10.000 + 6.000 (W1) - 4.000 (W2) - 20.000 (W4) = -8.000; the 8.000 in W8 come later.
        self.assertEqual({"woche": 4, "ende": Decimal("-8000.00")}, result["tiefster_stand"])
        self.assertEqual(Decimal("8000.00"), week(result, 8)["einzahlungen"]["Kunden"])
        self.assertIn("Unterdeckung von 3.000 EUR in Woche 4 (22.12.–28.12.2026)", result["risiken"][0]["text"])
        self.assertIn("Personal 20.000 EUR", result["risiken"][0]["text"])

    def test_overdraft_line_covering_the_low_is_named(self):
        self.write(bank=BANK.replace("5.000,00", "9.000,00"), offene_posten=POSTEN, termine=TERMINE)
        texts = [r["text"] for r in self.run_forecast()["risiken"]]
        self.assertIn("deckt das", texts[0])

    def test_receipts_move_by_the_customers_own_delay(self):
        self.write(bank=BANK, offene_posten=POSTEN, zahlungshistorie=HISTORIE_A)
        result = self.run_forecast()
        self.assertEqual(Decimal("10"), result["zahlungsprofile"]["Kunde A"]["verzug_tage"])
        self.assertEqual(Decimal("6000.00"), week(result, 2)["einzahlungen"]["Kunden"])  # 03.12. + 10 days
        self.assertTrue(any("Kunde A zahlt im Schnitt 10 Tage" in r["text"] for r in result["risiken"]))

    def test_band_is_deviation_over_mean_lag_and_capped(self):
        self.write(bank=BANK, offene_posten=POSTEN, zahlungshistorie=HISTORIE_A)
        self.assertEqual(Decimal("0.0"), self.run_forecast()["band_prozent"])  # 40 days every time
        spread = HISTORIE_A + "Kunde A;01.09.2026;01.10.2026;06.10.2026\n"  # lags 40, 40, 40, 35
        self.write(zahlungshistorie=spread)
        result = self.run_forecast()
        # pstdev 2,165 / mean 38,75 days = 5,6 %
        self.assertEqual(Decimal("5.6"), result["band_prozent"])
        row = week(result, 2)
        self.assertEqual(row["ende"] - Decimal("6000") * Decimal("0.056"), row["unten"])
        wild = ("partner;rechnungsdatum;faellig;bezahlt\nKunde A;01.06.2026;01.07.2026;02.06.2026\n"
                "Kunde A;01.07.2026;31.07.2026;30.08.2026\nKunde A;01.08.2026;31.08.2026;01.12.2026\n")
        self.write(zahlungshistorie=wild)
        result = self.run_forecast()
        self.assertEqual(Decimal("50.0"), result["band_prozent"])
        self.assertTrue(any("gedeckelt" in w for w in result["warnungen"]))

    def test_fewer_than_three_payments_get_thirty_percent_and_a_warning(self):
        self.write(bank=BANK, offene_posten=POSTEN, zahlungshistorie="\n".join(HISTORIE_A.splitlines()[:3]) + "\n")
        result = self.run_forecast()
        self.assertEqual(Decimal("30.0"), result["band_prozent"])
        self.assertTrue(any("Kunde A: 2 von mindestens 3 Zahlungen" in w for w in result["warnungen"]))
        # Too few own payments: the mean delay of all payments applies, but no "pays late" claim is made.
        self.assertFalse(any("zahlt im Schnitt" in r["text"] for r in result["risiken"]))

    def test_without_opening_balance_only_the_change(self):
        self.write(offene_posten=POSTEN)
        with self.assertRaisesRegex(Fehler, "Stichtag"):
            self.run_forecast()
        result = self.run_forecast(date(2026, 12, 1))
        self.assertIsNone(result["anfangsbestand"])
        self.assertEqual(Decimal(0), week(result, 1)["anfang"])
        self.assertFalse(any("Unterdeckung" in r["text"] for r in result["risiken"]))
        table = liquiditaet.report(result, "Mandant")
        self.assertIn("**kein Anfangsbestand – nur Veränderung**", table)
        self.assertIn("Tiefste kumulierte Veränderung", table)

    def test_overdue_and_late_receipts_and_dates(self):
        self.write(bank=BANK.replace("01.12.2026", "2026-11-28"), termine=TERMINE + "01.11.2026;alt;Steuer;9,00\n",
                   offene_posten=POSTEN + "debitor;Kunde C;2.500,00;15.11.2026\ndebitor;Kunde D;1,00;10.03.2027\n",
                   fixkosten=("bezeichnung;gruppe;betrag;rhythmus;erster_termin\n"
                              "Miete;Miete;1.000,00;monatlich;31.10.2026\nPutzen;Sonstiges;50,00;woechentlich;02.12.2026\n"
                              "Versicherung;Sonstiges;300,00;quartalsweise;15.01.2027\n"
                              "Kammer;Sonstiges;100,00;jaehrlich;01.02.2027\nEinmal;Sonstiges;70,00;einmalig;01.04.2027\n"))
        result = self.run_forecast(date(2026, 12, 1))
        self.assertTrue(any("Kontostand vom 28.11.2026" in w for w in result["warnungen"]))
        self.assertTrue(any("1 Zahlungen über 1 EUR liegen nach Woche 13" in w for w in result["warnungen"]))
        self.assertTrue(any("Kunde C über 2.500 EUR seit 15.11.2026 überfällig" in r["text"] for r in result["risiken"]))
        self.assertEqual(Decimal("8500.00"), week(result, 1)["einzahlungen"]["Kunden"])
        rent = [r["auszahlungen"].get("Miete", 0) for r in result["wochen"]]
        self.assertEqual(3, sum(1 for amount in rent if amount))  # 31.12., 31.01., 28.02.
        self.assertEqual(Decimal("50.00") * 13 + 300 + 100, sum(r["auszahlungen"].get("Sonstiges", 0)
                                                                for r in result["wochen"]))
        self.assertNotIn("Steuer", {g for r in result["wochen"] for g in r["auszahlungen"]})

    def test_input_problems_are_listed_together(self):
        with self.assertRaisesRegex(Fehler, "offene_posten.csv fehlt"):
            liquiditaet.read_inputs(self.folder)
        self.write(bank="konto;datum;kontostand\nA;01.12.2026;1,00\nB;02.12.2026;x\n",
                   offene_posten="art;partner;betrag;faellig\nanders;X;1,00;01.12.2026\ndebitor;Y;-5,00;1.12.26\n"
                                 "kreditor;Z;;01.12.2026\n",
                   fixkosten="bezeichnung;gruppe;betrag;rhythmus;erster_termin\nM;M;1,00;taeglich;01.12.2026\n",
                   termine="datum;betrag\n")
        with self.assertRaises(Fehler) as caught:
            liquiditaet.read_inputs(self.folder)
        message = str(caught.exception)
        for part in ("alle Konten zum selben Datum", "bank.csv Zeile 3, kontostand", "weder debitor noch kreditor",
                     "größer als null", "kein Datum", "offene_posten.csv Zeile 4: betrag fehlt", "kein Rhythmus",
                     "termine.csv: Spalte fehlt: bezeichnung, gruppe"):
            self.assertIn(part, message)
        self.write(bank="konto;datum;kontostand\n", offene_posten=POSTEN, termine=TERMINE)
        with self.assertRaisesRegex(Fehler, "keine Kontozeile"):
            liquiditaet.read_inputs(self.folder)

    def test_band_shortfall_is_named_without_a_minus_on_the_band(self):
        self.write(bank=BANK.replace("5.000,00", "0,00").replace("10.000,00", "19.000,00"),
                   offene_posten=POSTEN, termine=TERMINE)
        result = self.run_forecast()
        texts = [r["text"] for r in result["risiken"]]
        self.assertTrue(any(t.startswith("Im unteren Band (Kundeneingänge um 30,0 % niedriger)") for t in texts), texts)
        pool = liquiditaet.values(result)
        self.assertEqual([], liquiditaet.check_text(" ".join(texts), pool))

    def test_dates_outside_a_plausible_range_are_refused(self):
        for raw in ("01.01.0001", "31.12.9999", "2101-01-01"):
            with self.subTest(raw), self.assertRaisesRegex(ValueError, "zwischen 1900 und 2100"):
                tabellen.parse_date(raw)

    def test_report_without_opening_balance_names_no_overdraft_line(self):
        self.write(offene_posten=POSTEN)
        table = liquiditaet.report(self.run_forecast(date(2026, 12, 1)), "Mandant")
        self.assertNotIn("Kontokorrentrahmen", table)
        self.assertIn("Band: ±30,0 %", table)

    def test_cp1252_csv_from_excel_is_read(self):
        (self.folder / "offene_posten.csv").write_bytes(POSTEN.replace("Kunde A", "Bäckerei").encode("cp1252"))
        self.write(bank=BANK)
        self.assertEqual("Bäckerei", liquiditaet.read_inputs(self.folder)["posten"][0]["partner"])


class BankDayTests(unittest.TestCase):
    """Cash moves on TARGET2 business days only; every move is named in the report."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "Mandant"
        self.folder.mkdir()

    def forecast(self, **files: str) -> dict:
        for name, content in {"bank": BANK, "offene_posten": POSTEN, **files}.items():
            (self.folder / f"{name}.csv").write_text(content, encoding="utf-8")
        return liquiditaet.forecast(liquiditaet.read_inputs(self.folder), None)

    def booked(self, result: dict, name: str) -> list[tuple[date, date]]:
        return [(p["geplant"], p["datum"]) for p in result["zahlungen"] + result["ausserhalb"]
                if p["bezeichnung"] == name]

    def test_previous_bank_business_day(self):
        self.assertEqual(date(2026, 12, 4), zahlungen.voriger_bankarbeitstag(date(2026, 12, 6)))  # Sunday
        self.assertEqual(date(2026, 12, 24), zahlungen.voriger_bankarbeitstag(date(2026, 12, 26)))  # 25./26.12.
        self.assertEqual(date(2027, 3, 25), zahlungen.voriger_bankarbeitstag(date(2027, 3, 29)))  # Easter Monday
        self.assertEqual(date(2026, 12, 8), zahlungen.voriger_bankarbeitstag(date(2026, 12, 8)))  # no TARGET2 holiday

    def test_saturday_receipt_comes_on_monday(self):
        result = self.forecast(offene_posten=POSTEN + "debitor;Kunde S;1.000,00;12.12.2026\n")
        self.assertEqual([(date(2026, 12, 12), date(2026, 12, 14))], self.booked(result, "Kunde S"))
        self.assertEqual(Decimal("1000.00"), week(result, 2)["einzahlungen"]["Kunden"])
        self.assertIn("- Kunde S (1.000 EUR): 12.12.2026 ist ein Samstag, gebucht am 14.12.2026 "
                      "(nächster Bankarbeitstag), Woche 2.", liquiditaet.report(result, "M"))

    def test_sunday_deadline_is_paid_on_friday(self):
        result = self.forecast(termine="datum;bezeichnung;gruppe;betrag\n15.12.2030;UVA;Umsatzsteuer;500,00\n",
                               bank=BANK.replace("01.12.2026", "01.12.2030"),
                               offene_posten="art;partner;betrag;faellig\nkreditor;L;1,00;02.12.2030\n")
        self.assertEqual([(date(2030, 12, 15), date(2030, 12, 13))], self.booked(result, "UVA"))
        self.assertEqual(Decimal("500.00"), week(result, 2)["auszahlungen"]["Umsatzsteuer"])  # not week 3
        self.assertIn("15.12.2030 ist ein Sonntag, gebucht am 13.12.2030 (vorheriger Bankarbeitstag), Woche 2.",
                      liquiditaet.report(result, "M"))

    def test_target2_holidays(self):
        result = self.forecast(
            offene_posten=POSTEN + "debitor;Neujahr;700,00;01.01.2027\n",
            fixkosten="bezeichnung;gruppe;betrag;rhythmus;erster_termin\nStrom;Energie;80,00;einmalig;25.12.2026\n",
            termine="datum;bezeichnung;gruppe;betrag\n25.12.2026;Gehalt;Personal;900,00\n")
        self.assertEqual([(date(2027, 1, 1), date(2027, 1, 4))], self.booked(result, "Neujahr"))
        self.assertEqual([(date(2026, 12, 25), date(2026, 12, 28))], self.booked(result, "Strom"))  # 26. is Saturday
        self.assertEqual([(date(2026, 12, 25), date(2026, 12, 24))], self.booked(result, "Gehalt"))
        self.assertIn("01.01.2027 ist ein Bankfeiertag (TARGET2)", liquiditaet.report(result, "M"))

    def test_month_end_on_a_weekend(self):
        result = self.forecast(
            fixkosten="bezeichnung;gruppe;betrag;rhythmus;erster_termin\nMiete;Miete;1.000,00;monatlich;31.12.2026\n",
            termine="datum;bezeichnung;gruppe;betrag\n31.01.2027;Gehalt Jänner;Personal;3.000,00\n")
        self.assertEqual([(date(2026, 12, 31), date(2026, 12, 31)), (date(2027, 1, 31), date(2027, 2, 1)),
                          (date(2027, 2, 28), date(2027, 3, 1))], self.booked(result, "Miete"))
        self.assertEqual([(date(2027, 1, 31), date(2027, 1, 29))], self.booked(result, "Gehalt Jänner"))
        self.assertEqual(Decimal("1000.00"), week(result, 13)["auszahlungen"]["Miete"])  # 01.03. is the last day

    def test_a_move_past_the_horizon_leaves_the_forecast_and_is_named(self):
        result = self.forecast(offene_posten=POSTEN + "debitor;Spät;300,00;27.02.2027\n")  # Saturday, horizon 01.03.
        self.assertEqual([(date(2027, 2, 27), date(2027, 3, 1))], self.booked(result, "Spät"))
        result = self.forecast(offene_posten=POSTEN + "kreditor;Danach;300,00;28.02.2027\n",
                               bank=BANK.replace("01.12.2026", "30.11.2026"))  # horizon ends Sunday 28.02.
        self.assertEqual([], [p for p in result["zahlungen"] if p["bezeichnung"] == "Danach"])
        table = liquiditaet.report(result, "M")
        self.assertIn("gebucht am 01.03.2027 (nächster Bankarbeitstag), nach Woche 13.", table)
        self.assertTrue(any("liegen nach Woche 13" in w for w in result["warnungen"]))

    def test_a_deadline_on_the_first_day_moved_before_it_stays_in_week_one(self):
        result = self.forecast(bank=BANK.replace("01.12.2026", "06.12.2026"),
                               termine="datum;bezeichnung;gruppe;betrag\n06.12.2026;Abgaben;Steuer;400,00\n")
        self.assertEqual([(date(2026, 12, 6), date(2026, 12, 4))], self.booked(result, "Abgaben"))
        self.assertEqual(Decimal("400.00"), week(result, 1)["auszahlungen"]["Steuer"])

    def test_a_weekend_alone_is_no_late_payer_risk(self):
        history = "partner;rechnungsdatum;faellig;bezahlt\n" + "".join(
            f"Kunde E;01.{m:02d}.2026;15.{m:02d}.2026;16.{m:02d}.2026\n" for m in (7, 8, 9))
        result = self.forecast(bank=BANK.replace("01.12.2026", "06.12.2026"), zahlungshistorie=history,
                               offene_posten="art;partner;betrag;faellig\ndebitor;Kunde E;900,00;18.12.2026\n")
        # due Friday (week 2) + 1 day = Saturday, booked Monday 21.12. in week 3: the weekend moved it, not the customer
        self.assertEqual([(date(2026, 12, 19), date(2026, 12, 21))], self.booked(result, "Kunde E"))
        self.assertEqual(Decimal("900.00"), week(result, 3)["einzahlungen"]["Kunden"])
        self.assertFalse(any("zahlt im Schnitt" in r["text"] for r in result["risiken"]))

    def test_payments_before_the_start_are_not_moved(self):
        result = self.forecast(offene_posten=POSTEN + "debitor;Alt;200,00;28.11.2026\n")  # overdue Saturday
        self.assertEqual([(date(2026, 11, 28), date(2026, 11, 28))], self.booked(result, "Alt"))
        self.assertEqual([], result["verschoben"])

    def test_business_days_leave_the_report_byte_identical(self):
        # Every date in POSTEN, TERMINE and the rent below is already a TARGET2 business day.
        files = {"termine": TERMINE, "fixkosten": "bezeichnung;gruppe;betrag;rhythmus;erster_termin\n"
                                                 "Miete;Miete;1.000,00;monatlich;04.12.2026\n"}
        with patch.object(liquiditaet, "bank_day", lambda day, start, deadline: day):
            unshifted = liquiditaet.report(self.forecast(**files), "M")
        shifted = liquiditaet.report(self.forecast(**files), "M")
        self.assertEqual(unshifted.encode("utf-8"), shifted.encode("utf-8"))
        self.assertNotIn("Bankarbeitstage", shifted)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "Gruber"
        shutil.copytree(EVALS / "gehalt-engpass", self.folder, ignore=shutil.ignore_patterns("eval.yaml"))

    def compute(self) -> dict:
        return finanzanalyse.call("liquiditaet_berechnen", {"ordner": str(self.folder),
                                                            "unternehmen": "Tischlerei Gruber GmbH"})

    def test_salary_on_a_sunday_moves_the_gap_a_week_earlier(self):
        # rahmen-reicht-nicht: salaries due Sunday 22.12. leave on Friday 20.12., before the customer pays.
        folder = Path(self._tmp.name) / "Brandl"
        shutil.copytree(EVALS / "rahmen-reicht-nicht", folder, ignore=shutil.ignore_patterns("eval.yaml", "beispiel_*"))
        result = liquiditaet.berechnen(str(folder), "Elektro Brandl GmbH", now=EVAL_NOW)
        self.assertEqual({"woche": 3, "ende": "-35950.00"}, result["tiefster_stand"])
        self.assertIn("Unterdeckung von 25.950 EUR in Woche 3", result["risiken"][0])
        self.assertIn("- Gehälter Dezember (21.000 EUR): 22.12.2030 ist ein Sonntag, gebucht am 20.12.2030 "
                      "(vorheriger Bankarbeitstag), Woche 3.", result["tabelle_md"])

    def test_eval_case_has_its_low_in_week_four(self):
        result = liquiditaet.berechnen(str(self.folder), "Tischlerei Gruber GmbH", now=EVAL_NOW)
        workspace = Path(result["ergebnisordner"])
        self.assertEqual(self.folder.resolve() / "Liquiditaet" / "20301201_20301201-090000", workspace)
        self.assertEqual({"woche": 4, "ende": "-23690.00"}, result["tiefster_stand"])
        self.assertIn("Unterdeckung von 8.690 EUR in Woche 4", result["risiken"][0])
        for name in ("bank.csv", "offene_posten.csv", "termine.csv", "vorschau_tabelle.md", "ergebnis.json"):
            self.assertTrue((workspace / name).is_file(), name)
        with self.assertRaisesRegex(Fehler, "gibt es schon"):
            liquiditaet.berechnen(str(self.folder), "Tischlerei Gruber GmbH", now=EVAL_NOW)

    def test_text_numbers_must_come_from_the_result(self):
        workspace = self.compute()["ergebnisordner"]
        good = ("# Liquiditätsvorschau Tischlerei Gruber GmbH\n\nPlanungshilfe, keine Fortbestehensprognose.\n\n"
                "Anfangsbestand 42.300 EUR am 01.12.2030. Der tiefste Stand liegt in Woche 4 (22.12.–28.12.) bei "
                "-23.690 EUR: Gehälter und 14. Gehalt mit zusammen 59.900 EUR. Auch mit dem Rahmen von 15.000 EUR "
                "bleibt eine Unterdeckung von 8.690 EUR. Band ±17,2 %. Bauträger Mayr zahlt im Schnitt 24 Tage "
                "später. Ab Woche 8 wieder positiv (5.570 EUR), am Ende der 13 Wochen 48.880 EUR. "
                "Hinweis auf § 66 IO; URG-Kennzahlen 8 % und 15 Jahre. Antrag binnen 60 Tagen.\n")
        result = finanzanalyse.call("vorschau_schreiben", {"ergebnisordner": workspace, "text": good})
        self.assertTrue(result["bestanden"], result)
        self.assertEqual(good, Path(result["vorschau"]).read_text(encoding="utf-8"))
        bad = good.replace("8.690 EUR", "9.100 EUR").replace("-23.690", "23.690") + "Kosten 1.5 Mio.\nmcp__x\n"
        result = liquiditaet.schreiben(workspace, bad)
        self.assertFalse(result["bestanden"])
        self.assertIsNone(result["vorschau"])
        self.assertEqual(good, (Path(workspace) / liquiditaet.TEXT).read_text(encoding="utf-8"))
        self.assertIn("9.100 EUR", result["unbelegte_zahlen"])
        self.assertIn("23.690 EUR (Wert ist negativ: Minus oder Wort wie Unterdeckung fehlt)",
                      result["unbelegte_zahlen"])
        self.assertIn("1.5 Mio. (Dezimalpunkt statt Komma)", result["unbelegte_zahlen"])
        self.assertEqual(["mcp__"], result["interne_begriffe"])
        result = liquiditaet.schreiben(workspace, "Zufluss -42.300 EUR.")
        self.assertIn("-42.300 EUR (Wert ist positiv, Minus falsch)", result["unbelegte_zahlen"])

    def test_the_tools_own_report_passes_the_check(self):
        result = self.compute()
        text = result["tabelle_md"] + "\nKW 52 und KW 1.\n"
        check = liquiditaet.check(Path(result["ergebnisordner"]), text)
        self.assertTrue(check["bestanden"], check)
        (self.folder / "bank.csv").unlink()
        result = liquiditaet.berechnen(str(self.folder), "Gruber", "01.12.2030", now=EVAL_NOW)
        check = liquiditaet.check(Path(result["ergebnisordner"]), result["tabelle_md"])
        self.assertTrue(check["bestanden"], check)

    def test_missing_opening_balance_must_be_said(self):
        (self.folder / "bank.csv").unlink()
        workspace = liquiditaet.berechnen(str(self.folder), "Gruber", "01.12.2030", now=EVAL_NOW)["ergebnisordner"]
        self.assertFalse(liquiditaet.schreiben(workspace, "Vorschau.")["bestanden"])
        result = liquiditaet.schreiben(workspace, "## kein Anfangsbestand – nur Veränderung\n")
        self.assertTrue(result["bestanden"], result)
        self.assertIsNone(json.loads((Path(workspace) / "ergebnis.json").read_text(encoding="utf-8"))["anfangsbestand"])

    def test_bad_tool_input_is_refused(self):
        for arguments, message in (({"ordner": str(self.folder), "unternehmen": "G", "stichtag": "morgen"}, "stichtag"),
                                   ({"ordner": str(self.folder / "fehlt"), "unternehmen": "G"}, "Ordner fehlt"),
                                   ({"ordner": "relativ", "unternehmen": "G"}, "vollständigen Pfad")):
            with self.subTest(message), self.assertRaisesRegex(Fehler, message):
                finanzanalyse.call("liquiditaet_berechnen", arguments)
        with self.assertRaisesRegex(Fehler, "Kein Ergebnisordner"):
            liquiditaet.schreiben(str(self.folder), "Text")
        workspace = self.compute()["ergebnisordner"]
        for content in ("", " ", None, "x" * (liquiditaet.MAX_TEXT_CHARS + 1)):
            with self.assertRaisesRegex(Fehler, "Text fehlt"):
                liquiditaet.schreiben(workspace, content)

    def test_paths_outside_the_released_folder_are_refused(self):
        with patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder / "anderswo")}):
            reply = mcp.call_tool(finanzanalyse, "liquiditaet_berechnen",
                                  {"ordner": str(self.folder), "unternehmen": "G"})
        self.assertTrue(reply["isError"])
        self.assertIn("außerhalb", reply["content"][0]["text"])

    @unittest.skipIf(os.name == "nt" and not hasattr(os, "symlink"), "no symlinks")
    def test_symlinked_output_is_refused(self):
        workspace = Path(self.compute()["ergebnisordner"])
        try:
            (workspace / liquiditaet.TEXT).symlink_to(self.folder / "bank.csv")
        except OSError:
            self.skipTest("symlinks need extra rights on this system")
        with self.assertRaisesRegex(Fehler, "Link"):
            liquiditaet.schreiben(str(workspace), "Text")


if __name__ == "__main__":
    unittest.main()
