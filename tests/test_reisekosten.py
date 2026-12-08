"""Travel expenses: twelfths, 3-hour limit, multi-day trips, meals, nights, mileage, rate changes."""

import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from agentkit import bmd, mcp, reisekosten
from agentkit.mcp import Fehler

HEADER = "person;beginn;ende;ziel;km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land\n"
KONTEN = "taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO; steuercode=0"
CASE = Path(reisekosten.__file__).parent / "spezialisten" / "bmd-buchungsvorschlag" / "evals" / "reisekosten"


def run(rows: str, abrechnung: str = "24h", jahr=None) -> tuple[list[dict], list[dict]]:
    return reisekosten.auswerten(reisekosten.tabelle("reisen.csv", HEADER + rows), abrechnung, jahr)


def trip(row: str, abrechnung: str = "24h") -> dict:
    trips, offen = run(row, abrechnung)
    assert len(trips) == 1 and not [o for o in offen if not o["berechnet"]], offen
    return trips[0]


def reason(row: str, **kwargs) -> str:
    trips, offen = run(row, **kwargs)
    assert not trips and len(offen) == 1, (trips, offen)
    return offen[0]["grund"]


class TaggeldTests(unittest.TestCase):
    def test_one_twelfth_per_started_hour(self):
        t = trip("A;04.03.2030 07:30;04.03.2030 16:10;Linz;;;;;\n")      # 8 h 40 min -> 9/12
        self.assertEqual((9, Decimal("22.50")), (t["zwoelftel"], t["taggeld"]))
        t = trip("A;04.03.2030 07:00;04.03.2030 10:01;Linz;;;;;\n")      # 3 h 01 min -> 4/12
        self.assertEqual(Decimal("10.00"), t["taggeld"])

    def test_three_hours_or_less_earn_nothing(self):
        t = trip("A;04.03.2030 07:00;04.03.2030 10:00;Linz;;;;;\n")
        self.assertEqual(Decimal(0), t["taggeld"])
        self.assertIn("nicht länger als 3 Stunden", t["hinweise"][0])

    def test_full_day_is_capped_at_twelve_twelfths(self):
        self.assertEqual(Decimal(30), trip("A;04.03.2030 06:00;04.03.2030 22:00;Linz;;;;;\n")["taggeld"])

    def test_multi_day_trip_by_24_hours_matches_lstr_example(self):
        # LStR Rz 723: Monday 14:00 to Tuesday 15:00 = 12/12 + 1/12 = 32,50 Euro.
        t = trip("A;04.03.2030 14:00;05.03.2030 15:00;Graz;;;;;\n")
        self.assertEqual(([12, 1], Decimal("32.50")), ([a.zwoelftel for a in t["abschnitte"]], t["taggeld"]))

    def test_multi_day_trip_by_calendar_days_matches_lstr_example(self):
        t = trip("A;04.03.2030 14:00;05.03.2030 15:00;Graz;;;;;\n", "kalendertag")
        self.assertEqual(([10, 12], Decimal("55.00")), ([a.zwoelftel for a in t["abschnitte"]], t["taggeld"]))

    def test_short_calendar_day_is_an_open_point(self):
        trips, offen = run("A;04.03.2030 22:00;05.03.2030 15:00;Graz;;;;;\n", "kalendertag")
        self.assertEqual(Decimal(30), trips[0]["taggeld"])
        self.assertIn("Kalendertag 04.03.2030", offen[0]["grund"])

    def test_paid_meal_reduces_per_period_never_below_zero(self):
        t = trip("A;11.03.2030 06:00;12.03.2030 18:20;Graz;;;;1/0;\n")
        self.assertEqual((Decimal(15), Decimal(45)), (t["kuerzung"], t["taggeld"]))
        t = trip("A;04.03.2030 07:00;04.03.2030 12:00;Linz;;;;1;\n")     # 5/12 = 12,50 minus 15
        self.assertEqual(Decimal(0), t["taggeld"])
        t = trip("A;04.03.2030 06:00;04.03.2030 22:00;Linz;;;;2;\n")
        self.assertEqual(Decimal(0), t["taggeld"])

    def test_meals_that_cannot_be_assigned_are_an_open_point(self):
        self.assertIn("je Abschnitt", reason("A;11.03.2030 06:00;12.03.2030 18:20;Graz;;;;1;\n"))
        self.assertIn("0 bis 2", reason("A;04.03.2030 06:00;04.03.2030 22:00;Linz;;;;3;\n"))


class NaechtigungTests(unittest.TestCase):
    def test_flat_rate_only_without_receipt(self):
        t = trip("A;11.03.2030 06:00;13.03.2030 18:00;Graz;;;nein;;\n")
        self.assertEqual((2, Decimal(34)), (t["naechte"], t["naechtigung"]))
        t = trip("A;11.03.2030 06:00;13.03.2030 18:00;Graz;;;ja;;\n")
        self.assertEqual((2, Decimal(0)), (t["naechte"], t["naechtigung"]))
        self.assertIn("laut Beleg", t["hinweise"][0])

    def test_night_without_date_change_is_an_open_point(self):
        trips, offen = run("A;11.03.2030 06:00;11.03.2030 18:00;Graz;;;nein;;\n")
        self.assertEqual(Decimal(0), trips[0]["naechtigung"])
        self.assertIn("selben Tag", offen[0]["grund"])


class KilometergeldTests(unittest.TestCase):
    def test_rate_and_passenger_surcharge(self):
        t = trip("A;04.03.2030 07:30;04.03.2030 16:10;Linz;186;1;;;\n")
        self.assertEqual(Decimal("120.90"), t["kilometergeld"])           # 186 x (0,50 + 0,15)
        self.assertEqual(Decimal("50.05"), trip("A;04.03.2030 07:30;04.03.2030 09:00;Linz;100,1;;;;\n")["kilometergeld"])

    def test_yearly_limit_per_person(self):
        rows = ("A;04.03.2030 07:00;04.03.2030 18:00;X;29900;;;;\n"
                "A;05.03.2030 07:00;05.03.2030 18:00;Y;300;;;;\n"
                "B;05.03.2030 07:00;05.03.2030 18:00;Y;300;;;;\n"
                "A;04.01.2031 07:00;04.01.2031 18:00;Z;300;;;;\n")
        trips, offen = run(rows)
        self.assertEqual([Decimal(29900), Decimal(100), Decimal(300), Decimal(300)], [t["km_frei"] for t in trips])
        self.assertEqual(Decimal(50), trips[1]["kilometergeld"])
        self.assertEqual(1, len(offen))
        self.assertIn("200 km nicht steuerfrei", offen[0]["grund"])

    def test_thousands_separator_is_read_as_kilometres(self):
        t = trip("A;04.03.2030 07:30;04.03.2030 09:00;Linz;1.250;;;;\n")
        self.assertEqual((Decimal(1250), Decimal("625.00")), (t["km_frei"], t["kilometergeld"]))
        self.assertIn("km", reason("A;04.03.2030 08:00;04.03.2030 18:00;Linz;-5;;;;\n"))

    def test_passengers_without_km_are_an_open_point(self):
        self.assertIn("ohne km", reason("A;04.03.2030 07:00;04.03.2030 18:00;X;;2;;;\n"))


class SaetzeTests(unittest.TestCase):
    def test_rates_follow_the_start_of_the_trip(self):
        t = trip("A;04.03.2024 07:00;05.03.2024 13:00;Linz;100;1;nein;;\n")     # 30 h
        self.assertEqual((Decimal("39.60"), Decimal(15), Decimal("47.00")),
                         (t["taggeld"], t["naechtigung"], t["kilometergeld"]))   # 26,40 x 18/12; 0,42 + 0,05

    def test_trip_across_a_rate_change_is_an_open_point(self):
        self.assertIn("Satzänderung", reason("A;31.12.2024 18:00;01.01.2025 12:00;Linz;;;;;\n"))
        self.assertIn("vor 01.01.2023", reason("A;04.03.2022 07:00;04.03.2022 18:00;Linz;;;;;\n"))

    def test_rate_table_is_sorted_and_complete(self):
        starts = [s.ab for s in reisekosten.SAETZE]
        self.assertEqual(sorted(starts), starts)
        self.assertEqual(Decimal(30), reisekosten.saetze_am(starts[-1]).taggeld)


class OffenTests(unittest.TestCase):
    def test_abroad_is_rejected(self):
        self.assertIn("Auslandsziel", reason("A;04.03.2030 07:00;04.03.2030 18:00;München;;;;;DE\n"))
        self.assertIn("Auslandsziel", reason("A;04.03.2030 07:00;04.03.2030 18:00;Passau, DE;;;;;\n"))
        self.assertIn("Auslandsziel", reason("A;04.03.2030 07:00;04.03.2030 18:00;Zürich (Schweiz);;;;;\n"))
        self.assertTrue(trip("A;04.03.2030 07:00;04.03.2030 18:00;Wien, AT;;;;;\n"))
        self.assertTrue(trip("A;04.03.2030 07:00;04.03.2030 18:00;Wien;;;;;AT\n"))

    def test_overlapping_trip_of_the_same_person_is_not_paid_twice(self):
        row = "A;04.03.2030 07:00;04.03.2030 18:00;Linz;100;;;;\n"
        trips, offen = run(row + row + "B;04.03.2030 07:00;04.03.2030 18:00;Linz;;;;;\n")
        self.assertEqual(2, len(trips))
        self.assertEqual(["reisen.csv Zeile 3"], [o["zeile"] for o in offen])
        self.assertIn("überschneidet sich mit reisen.csv Zeile 2", offen[0]["grund"])
        self.assertEqual(2, len(run(row + "A;04.03.2030 18:00;04.03.2030 20:00;Wels;;;;;\n")[0]))

    def test_more_country_names_count_as_abroad(self):
        self.assertIn("Auslandsziel", reason("A;04.03.2030 07:00;04.03.2030 18:00;Budapest, Ungarn;;;;;\n"))
        self.assertIn("Auslandsziel", reason("A;04.03.2030 07:00;04.03.2030 18:00;Lissabon Portugal;;;;;\n"))

    def test_missing_time_and_bad_rows_are_never_estimated(self):
        self.assertIn("Uhrzeit fehlt", reason("A;04.03.2030;04.03.2030 18:00;Linz;;;;;\n"))
        self.assertIn("kein Zeitpunkt", reason("A;morgen;04.03.2030 18:00;Linz;;;;;\n"))
        self.assertIn("nicht nach beginn", reason("A;04.03.2030 18:00;04.03.2030 08:00;Linz;;;;;\n"))
        self.assertIn("person fehlt", reason(";04.03.2030 08:00;04.03.2030 18:00;Linz;;;;;\n"))
        self.assertIn("km", reason("A;04.03.2030 08:00;04.03.2030 18:00;Linz;viel;;;;\n"))
        self.assertIn("mitfahrer", reason("A;04.03.2030 08:00;04.03.2030 18:00;Linz;10;x;;;\n"))
        self.assertIn("weder ja", reason("A;04.03.2030 08:00;05.03.2030 18:00;Linz;;;vielleicht;;\n"))
        self.assertIn("Jahr 2030", reason("A;04.03.2031 08:00;04.03.2031 18:00;Linz;;;;;\n", jahr=2030))

    def test_header_and_size_are_checked(self):
        with self.assertRaisesRegex(Fehler, "Spalte fehlt: ende"):
            reisekosten.tabelle("reisen.csv", "person;beginn;ziel\nA;1;2\n")


class KontenTests(unittest.TestCase):
    def test_accounts_are_parsed_and_validated(self):
        self.assertIsNone(reisekosten.kontenplan(None))
        self.assertEqual("0", reisekosten.kontenplan(KONTEN)["steuercode"])
        self.assertEqual("", reisekosten.kontenplan(KONTEN.replace("; steuercode=0", ""))["steuercode"])
        for bad in ("taggeld=7360", KONTEN.replace("7360", "73a"), KONTEN + "; farbe=rot",
                    KONTEN.replace("buchsymbol=SO", "buchsymbol=S O")):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                reisekosten.kontenplan(bad)

    def test_booking_rows_pass_the_bmd_check(self):
        trips, _ = run("Anna Berger;11.03.2030 06:00;12.03.2030 18:20;Graz;400;1;nein;1/0;\n")
        content = reisekosten.buchungen_csv(reisekosten.buchungszeilen(trips, reisekosten.kontenplan(KONTEN)))
        self.assertEqual([], bmd.check_import(content)["problems"])
        self.assertIn("0;7340;3640;RK-2;12.03.2030;SO;1;0;0;260,00;0,00;Kilometergeld Anna Berger Graz", content)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        shutil.copyfile(CASE / "reisen.csv", self.folder / "reisen.csv")

    def call(self, **arguments) -> dict:
        reply = mcp.call_tool(mcp.server("bmd"), "reisekosten_berechnen",
                              {"reisen": str(self.folder / "reisen.csv"), **arguments})
        self.assertFalse(reply["isError"], reply["content"])
        return reply["structuredContent"]

    def test_eval_case_matches_the_good_example(self):
        result = self.call(jahr=2030, konten=KONTEN)
        self.assertEqual("489,90", result["summen"]["steuerfrei"])
        self.assertTrue(result["buchungen"]["passed"])
        for name in ("reisekosten.md", "reisebuchungen.csv"):
            with self.subTest(datei=name):
                self.assertEqual((CASE / "beispiel_gut" / name).read_text(encoding="utf-8"),
                                 (self.folder / name).read_text(encoding="utf-8"))

    def test_without_accounts_no_booking_file_and_an_open_point(self):
        (self.folder / reisekosten.CSV_NAME).write_text("alt", encoding="utf-8")
        result = self.call(abrechnung="kalendertag")
        self.assertIsNone(result["buchungen"]["datei"])
        self.assertFalse((self.folder / reisekosten.CSV_NAME).exists())
        self.assertIn("Konten der Kanzlei fehlen", result["offene_punkte"][-1]["grund"])
        self.assertIn("Kalendertage", (self.folder / reisekosten.MD_NAME).read_text(encoding="utf-8"))

    def test_bad_arguments_fail_in_german(self):
        for arguments, message in (({"jahr": "zwanzig"}, "jahr"), ({"jahr": True}, "jahr"),
                                   ({"abrechnung": "monat"}, "abrechnung")):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(Fehler, message):
                reisekosten.tool({"reisen": str(self.folder / "reisen.csv"), **arguments})


if __name__ == "__main__":
    unittest.main()
