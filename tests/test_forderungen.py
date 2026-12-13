"""Reine, stichtagsbezogene Prüfung synthetischer Forderungen."""
from decimal import localcontext
import json
import unittest

from agentkit.mcp import Fehler
from agentkit.risiko.forderungen import pruefen

KOPF = "kunde;beleg;offen;faellig;zusage;strittig;mahnstopp;letzte_mahnung\n"
KURZ = "kunde;beleg;offen;faellig;strittig;mahnstopp\n"
TAG = "2024-03-01"


def zeile(beleg="AB-01", offen="100.00", faellig="29.02.2024", zusage="", strittig="nein",
          stopp="false", letzte="", kunde="Muster GmbH"):
    return ";".join((kunde, beleg, offen, faellig, zusage, strittig, stopp, letzte)) + "\n"


class ForderungenTests(unittest.TestCase):
    def test_prioritaet_und_stichtag(self):
        for params, action, grund in [
            (dict(strittig="ja", stopp="true", faellig=TAG), "klaeren", "Mahnstopp"),
            (dict(strittig="TRUE", zusage=TAG), "klaeren", "strittig"),
            (dict(stopp="Ja", letzte=TAG), "klaeren", "Mahnstopp"),
            (dict(faellig=TAG, zusage=TAG), "warten", "Zahlungsziel"),
            (dict(faellig="02.03.2024"), "warten", "Zahlungsziel"),
            (dict(zusage=TAG, letzte=TAG), "zusage", "abwarten"),
            (dict(zusage="02.03.2024"), "zusage", "abwarten"),
            (dict(zusage="29.02.2024", letzte="24.02.2024"), "warten", "sieben Tage"),
            (dict(letzte=TAG), "warten", "sieben Tage"),
            (dict(letzte="23.02.2024"), "nachfassen", "Zahlungsziel"),
            (dict(zusage="29.02.2024"), "nachfassen", "verstrichen"),
        ]:
            with self.subTest(params=params):
                result = pruefen(KOPF + zeile(**params), TAG)
                item, = result["posten"]
                self.assertEqual(action, item["aktion"])
                self.assertIn(grund, item["grund"])
                self.assertEqual(result["nachfassen"], "100.00" if action == "nachfassen" else "0.00")
                if action == "nachfassen":
                    self.assertIn("AB-01", item["entwurf"])
                    self.assertIn("100,00 EUR", item["entwurf"])
                    self.assertIn("01.03.2024", item["entwurf"])
                else:
                    self.assertIsNone(item["entwurf"])

    def test_sortierung_geld_und_nullposten(self):
        rows = (zeile("R-99", "0", strittig="ja") + zeile("B", "1.1") + zeile("A", "1,10")
                + zeile("D", "2,05") + zeile("E", "0.01", zusage="29.02.2024")
                + zeile("F", "99", letzte=TAG) + zeile("G", "200", stopp="ja")
                + zeile("H", "130", zusage=TAG) + zeile("I", "0.1", zusage="2024-02-28"))
        result = pruefen(KOPF + rows, "01.03.2024")
        self.assertEqual([p["beleg"] for p in result["posten"]], list("IEDABGHF"))
        self.assertEqual(result["anzahl"], 8)
        self.assertEqual(result["offen"], "433.36")
        self.assertEqual(result["nachfassen"], "4.36")
        self.assertEqual(result["stichtag"], TAG)
        self.assertEqual(result["posten"][0]["faellig"], "2024-02-29")
        self.assertEqual(result["posten"][0]["zusage"], "2024-02-28")
        self.assertIsNone(result["posten"][2]["zusage"])
        self.assertEqual(result, json.loads(json.dumps(result)))

    def test_alle_bezahlt(self):
        self.assertEqual(pruefen(KOPF + zeile(offen="0,00"), TAG),
                         dict(stichtag=TAG, anzahl=0, offen="0.00", nachfassen="0.00", posten=[]))

    def test_komma_csv_mit_bom_und_dezimalkomma(self):
        csv = ('\ufeff Kunde ,BELEG,offen,faellig,STRITTIG,mahnstopp,waehrung\r\n\r\n'
               '"Mu\u0308ller, GmbH",R/001,"123,45",2024-02-01, NEIN ,false,EUR\r\n')
        item, = pruefen(csv, TAG)["posten"]
        self.assertEqual(item["kunde"], "Müller, GmbH")
        self.assertEqual(item["offen"], "123.45")
        self.assertIsNone(item["zusage"])

    def test_unvollstaendige_und_widerspruechliche_csv(self):
        for data in [None, b"", "", KOPF, KURZ + ";;;;;\n", KOPF + zeile().strip() + ";extra",
                     KOPF + '"ohne Ende', KOPF + "A;B;C", KOPF.replace("kunde", "fake") + zeile(),
                     KOPF.replace("zusage", "beleg") + zeile(), KOPF.replace("mahnstopp", "andere") + zeile(),
                     KOPF.replace("strittig", "andere") + zeile(), KOPF + zeile(kunde="A\0B"),
                     KURZ.strip() + ";waehrung\nA;B;1;01.01.2024;nein;nein;USD",
                     KOPF + zeile(kunde='"A\nB"'), "x" * 2_000_001]:
            with self.assertRaises(Fehler):
                pruefen(data, TAG)

    def test_strenge_werte_keine_klardaten_in_fehlern(self):
        for field, values in {
            "offen": ["", "+1", "-0", "-1", "1.001", "1.000,00", "1e2", "NaN", "1 EUR", "1" * 13],
            "strittig": ["", "0", "y"], "stopp": ["1", "", "N"],
            "letzte": ["2024-03-02", "29.02.2023"], "zusage": ["später", "20240301"],
            "faellig": ["", "31.04.2024", "1.2.2024", "2024-1-01"],
            "beleg": ["", "a" * 65, "=SUMME", "A\tB"], "kunde": ["", "A" * 161, "X\tY"],
        }.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(Fehler) as error:
                    pruefen(KOPF + zeile(**{field: value}), TAG)
                self.assertNotIn("Muster GmbH", str(error.exception))
        for day in ("2024-02-30", "0000-01-01", "30.2.2024", None, 1):
            with self.assertRaises(Fehler):
                pruefen(KOPF + zeile(), day)

    def test_doppelte_nummer_auch_nach_nullsaldo(self):
        for left, right in [("A", "a"), ("A", " A "), ("Ä1", "A\u03081")]:
            with self.assertRaisesRegex(Fehler, "Doppelte"):
                pruefen(KOPF + zeile(left, "0") + zeile(right, kunde="Zweite GmbH"), TAG)

    def test_5000_mit_hohen_betraegen_und_niedriger_umgebungspraezision(self):
        data = KOPF + "".join(zeile(str(i), "999999999999.99") for i in range(5000))
        with localcontext() as ctx:
            ctx.prec = 4
            result = pruefen(data, TAG)
        self.assertEqual("4999999999999950.00", result["offen"])
        self.assertEqual(5000, result["anzahl"])
        with self.assertRaisesRegex(Fehler, "5000"):
            pruefen(data + zeile("Extra", "0"), TAG)
