"""Travel expenses: twelfths, 3-hour limit, multi-day trips, meals, nights, mileage, rate changes, trips abroad."""

import shutil
import tempfile
import os
import unittest
from unittest.mock import patch
from decimal import Decimal
from pathlib import Path

from agentkit import bmd, mcp, pruefung, reisekosten
from agentkit.mcp import Fehler

HEADER = "person;beginn;ende;ziel;km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land\n"
AUSLAND = "person;beginn;ende;ziel;naechtigung_belegt;mahlzeiten_gestellt;land;grenze_hin;grenze_zurueck;grenzort\n"
KONTEN = "taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO; steuercode=0"
EVALS = Path(reisekosten.__file__).parent / "spezialisten" / "bmd-buchungsvorschlag" / "evals"
CASE, CASE_AUSLAND = EVALS / "reisekosten", EVALS / "reisekosten-ausland"
# LStR Rz 726: Wien - Frankfurt by car, 7:00 to 18:10 next day, border at 11:15 and 15:00.
FRANKFURT = "A;04.03.2030 07:00;05.03.2030 18:10;Frankfurt;{n};{m};DE;04.03.2030 11:15;05.03.2030 15:00;nein\n"


def run(rows: str, abrechnung: str = "24h", jahr=None, header: str = HEADER) -> tuple[list[dict], list[dict]]:
    return reisekosten.auswerten(reisekosten.tabelle("reisen.csv", header + rows), abrechnung, jahr)


def trip(row: str, abrechnung: str = "24h", header: str = HEADER) -> dict:
    trips, offen = run(row, abrechnung, header=header)
    assert len(trips) == 1 and not [o for o in offen if not o["berechnet"]], offen
    return trips[0]


def reason(row: str, header: str = HEADER, **kwargs) -> str:
    trips, offen = run(row, header=header, **kwargs)
    assert not trips and len(offen) == 1, (trips, offen)
    return offen[0]["grund"]


def twelfths(t: dict) -> list[int]:
    return [a.zwoelftel for a in t["abschnitte"]]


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
        self.assertEqual(([12, 1], Decimal("32.50")), (twelfths(t), t["taggeld"]))

    def test_multi_day_trip_by_calendar_days_matches_lstr_example(self):
        t = trip("A;04.03.2030 14:00;05.03.2030 15:00;Graz;;;;;\n", "kalendertag")
        self.assertEqual(([10, 12], Decimal("55.00")), (twelfths(t), t["taggeld"]))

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


class AuslandTests(unittest.TestCase):
    def test_lstr_example_by_24_hours_splits_abroad_and_domestic_twelfths(self):
        # Rz 726: 24/12 in total, 16/12 abroad (Germany 35,30), the remaining 8/12 at 30,00.
        t = trip(FRANKFURT.format(n="", m=""), header=AUSLAND)
        self.assertEqual([12, 4, 8], twelfths(t))
        self.assertEqual((Decimal("67.07"), 24), (t["taggeld"], t["zwoelftel"]))      # 47,07 + 20,00
        self.assertIn("Ausland DE 16/12 zu 35,30 = 47,07, Inland 8/12 zu 30,00 = 20,00", t["hinweise"][0])

    def test_lstr_example_by_calendar_days_leaves_nothing_for_the_domestic_part(self):
        t = trip(FRANKFURT.format(n="", m=""), "kalendertag", header=AUSLAND)
        self.assertEqual(([12, 12], Decimal("70.60")), (twelfths(t), t["taggeld"]))

    def test_flight_counts_from_the_austrian_airport(self):
        # Rz 728: 5:00 to 16:30, departure 8:00, arrival 15:00 -> 7/12 abroad, 5/12 domestic.
        t = trip("A;04.03.2030 05:00;04.03.2030 16:30;Paris;;;FR;04.03.2030 08:00;04.03.2030 15:00;\n",
                 header=AUSLAND)
        self.assertEqual(([7, 5], Decimal("33.38")), (twelfths(t), t["taggeld"]))      # 20,88 + 12,50
        self.assertEqual("FR Paris und Straßburg", t["auslandssatz"].bezeichnung)

    def test_up_to_three_hours_abroad_is_a_domestic_trip(self):
        t = trip("A;04.03.2030 08:00;04.03.2030 16:00;Passau;;;DE;04.03.2030 09:30;04.03.2030 12:30;\n",
                 header=AUSLAND)
        self.assertEqual((8, Decimal(20), None), (t["zwoelftel"], t["taggeld"], t["auslandssatz"]))
        self.assertIn("Inlandsreise (LStR Rz 726)", t["hinweise"][0])

    def test_flat_night_rate_abroad_only_without_receipt(self):
        t = trip(FRANKFURT.format(n="nein", m=""), header=AUSLAND)
        self.assertEqual((1, Decimal("27.90")), (t["naechte"], t["naechtigung"]))
        t = trip(FRANKFURT.format(n="ja", m=""), header=AUSLAND)
        self.assertEqual(Decimal(0), t["naechtigung"])
        t = trip("A;04.03.2030 07:00;06.03.2030 18:00;Linz;nein;;DE;05.03.2030 08:00;05.03.2030 20:00;nein\n",
                 header=AUSLAND)
        self.assertEqual(Decimal(34), t["naechtigung"])                 # both nights in Austria: 2 x 17,00

    def test_meals_abroad_one_keeps_the_rate_two_leave_a_third(self):
        # Rz 729: one business meal per period no reduction, two meals a third of the rate.
        one = trip(FRANKFURT.format(n="", m="1/0"), header=AUSLAND)
        self.assertEqual(Decimal("67.07"), one["taggeld"])
        two = trip(FRANKFURT.format(n="", m="2/0"), header=AUSLAND)
        self.assertEqual((Decimal("23.53"), Decimal("43.54")), (two["kuerzung"], two["taggeld"]))  # 35,30 -> 11,77
        self.assertTrue(any("Inlandsanteil" in g for g in two["offen"]))

    def test_city_and_border_town_rates(self):
        row = "A;04.03.2030 06:00;04.03.2030 20:00;{ziel};;;{land};04.03.2030 07:00;04.03.2030 19:00;{gz}\n"
        cases = (("Mailand", "IT", "", "IT Rom und Mailand", "40.60"), ("Bratislava", "SK", "", "SK Preßburg", "31.00"),
                 ("Passau", "Deutschland", "ja", "DE Grenzorte", "30.70"), ("Köln", "DE", "nein", "DE", "35.30"),
                 ("Krakau", "PL", "ja", "PL", "32.70"), ("Washington DC", "us", "", "US New York und Washington", "65.40"))
        for ziel, land, gz, label, rate in cases:
            with self.subTest(ziel=ziel):
                t = trip(row.format(ziel=ziel, land=land, gz=gz), header=AUSLAND)
                self.assertEqual((label, Decimal(rate)), (t["auslandssatz"].bezeichnung, t["auslandssatz"].taggeld))

    def test_missing_border_town_answer_is_an_open_point(self):
        row = "A;04.03.2030 06:00;04.03.2030 20:00;Zürich;;;CH;04.03.2030 07:00;04.03.2030 19:00;\n"
        self.assertIn("Grenzort?", reason(row, header=AUSLAND))

    def test_unknown_country_is_an_open_point(self):
        row = "A;04.03.2030 06:00;04.03.2030 20:00;Oslo;;;{land};04.03.2030 07:00;04.03.2030 19:00;\n"
        for land in ("NO", "Norwegen", "Atlantis"):
            with self.subTest(land=land):
                self.assertIn("nicht in der Tabelle", reason(row.format(land=land), header=AUSLAND))

    def test_missing_or_misplaced_border_crossing_is_an_open_point(self):
        row = "A;04.03.2030 06:00;04.03.2030 20:00;Prag;;;CZ;{hin};{zurueck};nein\n"
        for hin, zurueck, text in (("", "04.03.2030 19:00", "Grenzübertritts fehlt"),
                                   ("04.03.2030 07:00", "", "Grenzübertritts fehlt"),
                                   ("04.03.2030", "04.03.2030 19:00", "Uhrzeit fehlt"),
                                   ("04.03.2030 05:00", "04.03.2030 19:00", "Reihenfolge"),
                                   ("04.03.2030 19:00", "04.03.2030 07:00", "Reihenfolge")):
            with self.subTest(hin=hin, zurueck=zurueck):
                self.assertIn(text, reason(row.format(hin=hin, zurueck=zurueck), header=AUSLAND))
        self.assertIn("grenzort", reason(row.format(hin="04.03.2030 07:00", zurueck="04.03.2030 19:00")
                                         .replace(";nein", ";vielleicht"), header=AUSLAND))

    def test_short_calendar_day_abroad_is_an_open_point(self):
        row = "A;04.03.2030 06:00;05.03.2030 20:00;Prag;;;CZ;04.03.2030 22:00;05.03.2030 19:00;nein\n"
        self.assertIn("Kalendertag im Ausland", reason(row, header=AUSLAND, abrechnung="kalendertag"))

    def test_country_names_and_codes(self):
        self.assertEqual(["DE", "GB", "AT", "US", None],
                         [reisekosten.land_code(v) for v in ("deutschland", "Großbritannien", "Österreich", "USA", "XX")])

    def test_rate_table_is_complete_and_sourced(self):
        table = reisekosten.auslandssaetze()
        required = {"DE", "IT", "CH", "CZ", "SK", "HU", "SI", "FR", "NL", "BE", "PL", "GB", "US"}
        self.assertLessEqual(required, {s.land for s in table})
        self.assertTrue(all(s.quelle.startswith("VO BGBl. II Nr. 434/2001") for s in table))
        self.assertEqual(1, sum(1 for s in table if s.land == "DE" and not s.ort))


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
        self.assertEqual([Decimal(14950), Decimal(50), Decimal(150), Decimal(150)], [t["kilometergeld"] for t in trips])
        self.assertEqual(1, len(offen))
        self.assertIn("Jahresgrenze Kilometergeld 15000,00", offen[0]["grund"])
        self.assertIn("100,00 nicht steuerfrei", offen[0]["grund"])

    def test_passenger_surcharge_does_not_raise_the_yearly_limit(self):
        # LStR Rz 711: the limit is 30 000 km x 0,50 = 15 000 Euro and passengers count against it.
        rows = ("A;04.03.2030 07:00;04.03.2030 18:00;X;20000;1;;;\n"
                "A;05.03.2030 07:00;05.03.2030 18:00;Y;10000;;;;\n")
        trips, offen = run(rows)
        self.assertEqual([Decimal(13000), Decimal(2000)], [t["kilometergeld"] for t in trips])
        self.assertIn("3000,00 nicht steuerfrei", offen[0]["grund"])

    def test_thousands_separator_is_read_as_kilometres(self):
        t = trip("A;04.03.2030 07:30;04.03.2030 09:00;Linz;1.250;;;;\n")
        self.assertEqual((Decimal(1250), Decimal("625.00")), (t["reise"].km, t["kilometergeld"]))
        self.assertIn("km", reason("A;04.03.2030 08:00;04.03.2030 18:00;Linz;-5;;;;\n"))

    def test_passengers_without_km_are_an_open_point(self):
        self.assertIn("ohne km", reason("A;04.03.2030 07:00;04.03.2030 18:00;X;;2;;;\n"))


class SaetzeTests(unittest.TestCase):
    def test_rates_follow_the_start_of_the_trip(self):
        t = trip("A;04.03.2024 07:00;05.03.2024 13:00;Linz;100;1;nein;;\n")     # 30 h
        self.assertEqual((Decimal("39.60"), Decimal(15), Decimal("47.00")),
                         (t["taggeld"], t["naechtigung"], t["kilometergeld"]))   # 26,40 x 18/12; 0,42 + 0,05
        self.assertEqual(Decimal(12600), t["saetze"].km_grenze_euro)            # 30 000 km x 0,42

    def test_trip_across_a_rate_change_is_an_open_point(self):
        self.assertIn("Satzänderung", reason("A;31.12.2024 18:00;01.01.2025 12:00;Linz;;;;;\n"))
        self.assertIn("vor 01.01.2023", reason("A;04.03.2022 07:00;04.03.2022 18:00;Linz;;;;;\n"))

    def test_rate_table_is_sorted_and_complete(self):
        starts = [s.ab for s in reisekosten.SAETZE]
        self.assertEqual(sorted(starts), starts)
        self.assertEqual(Decimal(30), reisekosten.saetze_am(starts[-1]).taggeld)


class OffenTests(unittest.TestCase):
    def test_abroad_without_country_or_border_crossing_is_an_open_point(self):
        self.assertIn("Grenzübertritts fehlt", reason("A;04.03.2030 07:00;04.03.2030 18:00;München;;;;;DE\n"))
        self.assertIn("Spalte land fehlt", reason("A;04.03.2030 07:00;04.03.2030 18:00;Passau, DE;;;;;\n"))
        self.assertIn("Spalte land fehlt", reason("A;04.03.2030 07:00;04.03.2030 18:00;Zürich (Schweiz);;;;;\n"))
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
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))
        self.addCleanup(shutil.rmtree, self.folder)

    def call(self, case: Path = CASE, **arguments) -> dict:
        shutil.copyfile(case / "reisen.csv", self.folder / "reisen.csv")
        reply = mcp.call_tool(mcp.server("bmd"), "reisekosten_berechnen",
                              {"reisen": str(self.folder / "reisen.csv"), **arguments})
        self.assertFalse(reply["isError"], reply["content"])
        return reply["structuredContent"]

    def assert_matches_good_example(self, case: Path) -> None:
        for name in ("reisekosten.md", "reisebuchungen.csv"):
            with self.subTest(datei=name):
                self.assertEqual((case / "beispiel_gut" / name).read_text(encoding="utf-8"),
                                 (self.folder / name).read_text(encoding="utf-8"))

    def test_eval_case_matches_the_good_example(self):
        result = self.call(jahr=2030, konten=KONTEN)
        self.assertEqual("489,90", result["summen"]["steuerfrei"])
        self.assertTrue(result["buchungen"]["passed"])
        self.assert_matches_good_example(CASE)

    def test_eval_case_abroad_matches_the_good_example(self):
        result = self.call(CASE_AUSLAND, jahr=2030, konten=KONTEN)
        self.assertTrue(result["buchungen"]["passed"])
        self.assertIn("Ausland:", result["rechtsgrundlage"])
        self.assert_matches_good_example(CASE_AUSLAND)
        self.assertEqual(["mcp__agentkit-bmd__reisekosten_berechnen"], pruefung.fall(CASE_AUSLAND)["werkzeuge"])

    def test_without_accounts_no_booking_file_and_an_open_point(self):
        (self.folder / reisekosten.CSV_NAME).write_text("alt", encoding="utf-8")
        result = self.call(abrechnung="kalendertag")
        self.assertIsNone(result["buchungen"]["datei"])
        self.assertFalse((self.folder / reisekosten.CSV_NAME).exists())
        self.assertIn("Konten der Kanzlei fehlen", result["offene_punkte"][-1]["grund"])
        self.assertIn("Kalendertage", (self.folder / reisekosten.MD_NAME).read_text(encoding="utf-8"))

    def test_bad_arguments_fail_in_german(self):
        shutil.copyfile(CASE / "reisen.csv", self.folder / "reisen.csv")
        for arguments, message in (({"jahr": "zwanzig"}, "jahr"), ({"jahr": True}, "jahr"),
                                   ({"abrechnung": "monat"}, "abrechnung")):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(Fehler, message):
                reisekosten.tool({"reisen": str(self.folder / "reisen.csv"), **arguments})


if __name__ == "__main__":
    unittest.main()
