"""Synthetic export contracts. No external files or integrations."""
import csv
from io import StringIO
import json
import unittest

from agentkit.risiko.forderungen import pruefen
from betrieb.importer import normalisieren, profil_vorschlag

STANDARD = "kunde;beleg;offen;faellig;strittig;mahnstopp"
EXTERN = ("Debitor;Beleg-Nr.;Offener Betrag;Fällig am;Strittig;Mahnsperre;"
          "Zahlungszusage;Letzte Mahnung;Währung;Freitext")
DATEN = 'Müller GmbH;AR-100;1.800,50;24.03.2026;nein;ja;;;EUR;"Vertraulich; 123"'
TAG = "2026-03-26"


def export(header=EXTERN, row=DATEN, encoding="utf-8"):
    return (header + "\r\n" + row + "\r\n").encode(encoding)


class ImportTests(unittest.TestCase):
    def test_vorschlag_verwendet_ausschliesslich_kopf(self):
        data = export()
        suggestion = profil_vorschlag(data)
        self.assertEqual(suggestion, profil_vorschlag(export(row="anderer Inhalt")))
        self.assertEqual(suggestion, json.loads(json.dumps(suggestion)))
        self.assertEqual("Beleg-Nr.", suggestion["zuordnung"]["beleg"])
        self.assertEqual("Mahnsperre", suggestion["zuordnung"]["mahnstopp"])
        self.assertEqual("#10", suggestion["spalten"][-1])
        for private in ("Müller", "AR-100", "Vertraulich", "1.800", "Freitext"):
            self.assertNotIn(private, json.dumps(suggestion, ensure_ascii=False))
        with self.assertRaises(ValueError):
            profil_vorschlag(export(header=DATEN))

    def test_ausgabe_ist_kompatibel_und_behaelt_mahnsperren(self):
        for encoding in ("utf-8-sig", "cp1252"):
            data = export(encoding=encoding)
            profile = profil_vorschlag(data, encoding)
            result = normalisieren(data, profile)
            self.assertNotIn("Vertraulich", result)
            report = pruefen(result, TAG)
            self.assertEqual("1800.50", report["offen"])
            self.assertEqual("Müller GmbH", report["posten"][0]["kunde"])
            self.assertEqual("klaeren", report["posten"][0]["aktion"])
            self.assertIsNone(report["posten"][0]["entwurf"])
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            profil_vorschlag(export(encoding="cp1252"))
        with self.assertRaises(ValueError):
            profil_vorschlag(export(), "utf-7")

    def test_standard_ohne_profil_keine_tausender_oder_unbekannten_felder(self):
        for amount in ("1800.50", "1800,50", "1800,5"):
            data = export(STANDARD, f'"A; B";R1;{amount};2026-03-01;False;NEIN', "utf-8-sig")
            self.assertEqual("1800.50", pruefen(normalisieren(data), TAG)["nachfassen"])
            self.assertEqual(normalisieren(data), normalisieren(data, profil_vorschlag(data)))
        for data in (export(), export(STANDARD, "AB;R1;1.000;2026-03-01;nein;nein"),
                     export(STANDARD + ";extra", "AB;R1;1;2026-03-01;nein;nein;XX")):
            with self.assertRaises(ValueError):
                normalisieren(data)

    def test_geaenderte_reihenfolge_auch_ignorierter_felder_gesperrt(self):
        profile = profil_vorschlag(export())
        for header in (EXTERN.replace("Freitext", "Notiz"), EXTERN.replace("Debitor", "debitor"),
                       EXTERN.replace("Debitor;Beleg-Nr.", "Beleg-Nr.;Debitor"),
                       EXTERN + ";neu", EXTERN.replace(";Freitext", "")):
            with self.subTest(header=header), self.assertRaises(ValueError):
                normalisieren(export(header), profile)
        with self.assertRaises(ValueError):
            normalisieren(export(), {k: v for k, v in profile.items() if k != "kopf_sha256"})

    def test_keine_stillen_annahmen_zu_sperren_oder_waehrung(self):
        data = export()
        profile = profil_vorschlag(data)
        for key in ("mahnstopp", "strittig", "waehrung", "letzte_mahnung", "zusage"):
            mapping = profile["zuordnung"].copy()
            del mapping[key]
            with self.assertRaises(ValueError):
                normalisieren(data, {**profile, "zuordnung": mapping})
        for row in (DATEN.replace("nein;ja", "nein;"), DATEN.replace("nein;ja", ";ja"),
                    DATEN.replace("nein;ja", "0;1"), DATEN.replace("EUR", "USD"), DATEN.replace("EUR", "")):
            with self.assertRaises(ValueError):
                normalisieren(export(row=row), profile)

    def test_manuelles_mapping_mit_eigenen_schaltern(self):
        header = EXTERN.replace("Mahnsperre", "Sperrstatus OP")
        data = export(header, DATEN.replace("nein;ja", "0;J"))
        profile = profil_vorschlag(data)
        self.assertNotIn("mahnstopp", profile["zuordnung"])
        with self.assertRaises(ValueError):
            normalisieren(data, profile)
        profile["zuordnung"]["mahnstopp"] = "#6"
        profile["schalter"] = {"strittig": {"1": "ja", "0": "nein"}, "mahnstopp": {"J": "ja", "N": "nein"}}
        result = normalisieren(data, profile)
        self.assertEqual("klaeren", pruefen(result, TAG)["posten"][0]["aktion"])
        profile["schalter"]["mahnstopp"][""] = "nein"
        with self.assertRaises(ValueError):
            normalisieren(data, profile)

    def test_betraege_und_komma_csv(self):
        for amount, expected in (("9.876.543,21", "9876543.21"), ("1.234", "1234.00"),
                                 ("10,2", "10.20"), ("0,00", "0.00")):
            data = export(row=DATEN.replace("1.800,50", amount))
            self.assertEqual(expected, pruefen(normalisieren(data, profil_vorschlag(data)), TAG)["offen"])
        data = export(EXTERN.replace(";", ","), '"A, AG",R1,"1,240.55",2026-03-24,nein,nein,,,EUR,Text')
        profile = profil_vorschlag(data)
        profile["dezimalzeichen"] = "."
        table = list(csv.DictReader(StringIO(normalisieren(data, profile)), delimiter=";"))
        self.assertEqual(("A, AG", "1240.55"), (table[0]["kunde"], table[0]["offen"]))
        for amount in ("1.80", "1,234", "2.00.000", "1.000,005", "-1", "3e2", "+2", "700 USD", "NaN"):
            data = export(row=DATEN.replace("1.800,50", amount))
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                normalisieren(data, profil_vorschlag(data))

    def test_defekte_csv_und_profile_ohne_daten_in_fehlern(self):
        profile = profil_vorschlag(export())
        for data in (export(row=""), export(row=DATEN + ";mehr"), export(row=DATEN + '"'),
                     export(row=DATEN + "\r\n" + DATEN), export(row=DATEN.replace("24.03", "31.02")),
                     export(row=DATEN.replace("AR-100", "")), b"x" * 2_000_001, b"", b"\x00"):
            with self.assertRaises(ValueError) as error:
                normalisieren(data, profile)
            self.assertNotIn("Müller", str(error.exception))
            self.assertNotIn("AR-100", str(error.exception))
        for bad in ([], {}, {**profile, "zuordnung": []}, {**profile, "trennzeichen": []},
                    {**profile, "spalten": [{}]}, {**profile, "schalter": None},
                    {**profile, "dezimalzeichen": "?"}, {**profile, "unbekannt": 1}):
            with self.assertRaises(ValueError):
                normalisieren(export(), bad)

    def test_keine_mehrdeutigen_zuordnungen(self):
        for header in (EXTERN + ";Debitor", EXTERN + ";DEBITOR", EXTERN + ";", EXTERN + ";Kunde"):
            with self.assertRaises(ValueError):
                profil_vorschlag(export(header))
        p = profil_vorschlag(export())
        p["zuordnung"]["mahnstopp"] = "Strittig"
        with self.assertRaises(ValueError):
            normalisieren(export(), p)

    def test_tabulator_und_maximale_zeilenzahl(self):
        data = (STANDARD.replace(";", "\t") + "\n"
                + "".join(f"A\tR{n}\t10\t2026-03-01\tja\tnein\n" for n in range(5000))).encode()
        self.assertEqual(5001, len(normalisieren(data).splitlines()))
        with self.assertRaisesRegex(ValueError, "5000"):
            normalisieren(data + b"A\tR5000\t0\t2026-03-01\tja\tnein\n")

    def test_aenderung_der_sperren_oder_zusage_wird_fachlich_wirksam(self):
        data = export(row=DATEN.replace("nein;ja;;;", "nein;nein;27.03.2026;02.03.2026;"))
        p = profil_vorschlag(data)
        report = pruefen(normalisieren(data, p), TAG)
        self.assertEqual("zusage", report["posten"][0]["aktion"])
        self.assertEqual("2026-03-27", report["posten"][0]["zusage"])
        bad = {**p, "schalter": {"mahnstopp": {"ja": "nein", "nein": "ja"}}}
        with self.assertRaises(ValueError):
            normalisieren(data, bad)
