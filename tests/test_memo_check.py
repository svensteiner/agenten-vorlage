"""Every number in a memo must be backed by the data; invented ones are named."""

import unittest

from agentkit import kennzahlen, memo_check

from tests.test_kennzahlen import MUSTER, single_year

RESULT = kennzahlen.analyse(MUSTER)


def problems(text, result=RESULT, notes=""):
    return memo_check.check(text, result, notes)


class MemoCheckTests(unittest.TestCase):
    def test_backed_numbers_in_many_spellings_pass(self):
        text = ("# Memo\n\n## 1. Lage\n\n1. Der Umsatz sank um 7,7 % auf 2,4 Mio. EUR (Vorjahr 2.600.000 Euro).\n"
                "2. EBITDA 460 TEUR auf 270.000 €, also -190.000 EUR; EUR 1,54 Mio. Bilanzsumme.\n"
                "Eigenkapitalquote 9,7 % (16,3 %), das sind -6,6 Prozentpunkte und knapp über der 8-%-Schwelle.\n"
                "Tilgungsdauer 6,3 Jahre, 15-Jahre-Grenze nicht erreicht. Laut § 22 Abs 1 Z 1 URG, "
                "zahlen.csv Zeile 14 und Zeilen 10-21, Punkt 3. Stand 01.12.2026, Geschäftsjahr 2026, "
                "3 neue Mitarbeiter.\n"
                "| Umsatz | 2.600.000 | 2.400.000 |\n")
        self.assertEqual([], problems(text))

    def test_invented_numbers_are_caught_whatever_the_unit(self):
        cases = {
            "Die Marge liegt bei 14,2 %.": "14,2 %",
            "Gewinn € 99.000.": "€ 99.000",
            "von 9.999.000 auf 2.400.000 EUR": "9.999.000",
            "rund 9.999.999 Euro": "9.999.999 Euro",
            "ein Plus von 99 Prozentpunkten": "99 Prozentpunkten",
            "in 77 Jahren getilgt": "77 Jahren",
            "7 Millionen Euro Umsatz": "7 Millionen",
            "Umsatz 3 Mrd.": "3 Mrd.",
            "zwischen 33 und 44 Prozent": "33",
            "| Personal | 123.456 |": "123.456",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertIn(expected, problems(text))

    def test_units_do_not_cross(self):
        self.assertEqual(["15 EUR"], problems("Gebühr 15 EUR."))  # 15 is the URG threshold in years
        self.assertEqual(["9,7 Jahre"], problems("9,7 Jahre"))   # 9,7 is a percentage

    def test_invented_duration_in_years_is_caught(self):
        self.assertEqual(["30 Jahren"], problems("seit 30 Jahren am Markt"))

    def test_english_decimal_point_is_refused(self):
        self.assertEqual(["12.5 % (Dezimalpunkt statt Komma)"], problems("Marge 12.5 %"))

    def test_sign_must_match(self):
        loss = kennzahlen.analyse(single_year(sonstiger_aufwand="400.000", eigenkapital="40.000",
                                              bankverbindlichkeiten="560.000"))
        result = loss["kennzahlen"]["aktuell"]["jahresergebnis"]
        self.assertEqual(-150000, result)
        self.assertEqual(["150.000 EUR (Wert ist negativ: Minus oder Wort wie Verlust fehlt)"],
                         problems("Jahresergebnis 150.000 EUR.", loss))
        self.assertEqual([], problems("Jahresergebnis -150.000 EUR.", loss))
        self.assertEqual([], problems("Jahresergebnis −150.000 EUR.", loss))
        self.assertEqual([], problems("Ein Verlust von 150.000 EUR.", loss))
        self.assertEqual(["-2.400.000 EUR (Wert ist positiv, Minus falsch)"], problems("Umsatz -2.400.000 EUR"))

    def test_numbers_from_the_notes_are_backed(self):
        notes = "Kontokorrentrahmen auf 333.000 EUR erhöht."
        self.assertEqual(["333.000 EUR"], problems("Rahmen 333.000 EUR."))
        self.assertEqual([], problems("Rahmen 333.000 EUR.", notes=notes))

    def test_broken_result_is_not_silently_passed(self):
        self.assertEqual(["Daten fehlerhaft, Memo nicht prüfbar"], problems("x", {"problems": ["kaputt"]}))


if __name__ == "__main__":
    unittest.main()
