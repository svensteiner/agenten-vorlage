"""Financial ratios and the URG test, computed without a model."""

import unittest
from decimal import Decimal
from pathlib import Path

from agentkit import kennzahlen

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "agentkit" / "library" / "plugins" / "finanzanalyse" / "evals" / "musterbau"
MUSTER = (FIXTURE / "zahlen.csv").read_text(encoding="utf-8")


def single_year(**override):
    rows = {"umsatz": "1.000.000", "materialaufwand": "400.000", "personalaufwand": "300.000",
            "abschreibungen": "50.000", "sonstiger_aufwand": "150.000", "anlagevermoegen": "500.000",
            "liquide_mittel": "100.000", "eigenkapital": "200.000", "bankverbindlichkeiten": "400.000"}
    rows.update(override)
    return "position;vorjahr;aktuell\n" + "".join(f"{k};;{v}\n" for k, v in rows.items())


class KennzahlenTests(unittest.TestCase):
    def test_amounts_need_german_format(self):
        self.assertEqual(Decimal("1350000.50"), kennzahlen.parse_amount("1.350.000,50"))
        self.assertEqual(Decimal("-5000"), kennzahlen.parse_amount("-5.000"))
        for bad in ("1350.50", "1,350,000", "12a"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kennzahlen.parse_amount(bad)

    def test_sample_company_ratios(self):
        result = kennzahlen.analyse(MUSTER)
        self.assertEqual([], result["problems"])
        now, before = result["kennzahlen"]["aktuell"], result["kennzahlen"]["vorjahr"]
        self.assertEqual(Decimal(270000), now["ebitda"])
        self.assertEqual(Decimal(150000), now["ebit"])
        self.assertEqual(Decimal(85000), now["jahresergebnis"])
        self.assertEqual(Decimal(460000), before["ebitda"])
        self.assertEqual(Decimal(1540000), now["bilanzsumme"])
        self.assertEqual("9.74", f"{now['eigenkapitalquote']:.2f}")
        self.assertEqual(Decimal(790000), now["nettoverschuldung"])
        self.assertEqual("6.34", f"{now['schuldentilgungsdauer']:.2f}")
        self.assertEqual("-7.69", f"{result['veraenderung']['umsatz']['prozent']:.2f}")
        self.assertFalse(result["urg"]["reorganisationsbedarf_vermutet"])

    def test_urg_presumption_needs_both_thresholds(self):
        loss = kennzahlen.analyse(single_year(
            sonstiger_aufwand="400.000", eigenkapital="40.000", bankverbindlichkeiten="560.000"))
        self.assertEqual([], loss["problems"])
        self.assertIsNone(loss["kennzahlen"]["aktuell"]["schuldentilgungsdauer"])
        self.assertTrue(loss["urg"]["reorganisationsbedarf_vermutet"])
        self.assertIn("Vermutung eines Reorganisationsbedarfs", kennzahlen.report(loss, "X", "2026"))
        self.assertIn("nicht tilgbar", kennzahlen.report(loss, "X", "2026"))
        low_equity_only = kennzahlen.analyse(single_year(eigenkapital="40.000", bankverbindlichkeiten="560.000"))
        self.assertTrue(low_equity_only["urg"]["eigenmittelquote_unter_8"])
        self.assertFalse(low_equity_only["urg"]["reorganisationsbedarf_vermutet"])

    def test_input_problems_are_listed_not_guessed(self):
        self.assertIn("Kopfzeile", kennzahlen.analyse("a;b;c\n")["problems"][0])
        bad = single_year(eigenkapital="999.000") + "umsatz;;1\nkasse;;5\n"
        problems = " | ".join(kennzahlen.analyse(bad)["problems"])
        self.assertIn("umsatz doppelt", problems)
        self.assertIn("unbekannte Position 'kasse'", problems)
        unbalanced = kennzahlen.analyse(single_year(eigenkapital="999.000"))
        self.assertIn("Bilanz geht nicht auf", " ".join(unbalanced["problems"]))
        missing = kennzahlen.analyse(single_year().replace("umsatz;;1.000.000\n", ""))
        self.assertIn("Pflichtposition fehlt: umsatz", " ".join(missing["problems"]))

    def test_percent_change_only_where_it_means_something(self):
        before = single_year(sonstiger_aufwand="100.000")  # profit
        after = single_year(sonstiger_aufwand="400.000", eigenkapital="40.000", bankverbindlichkeiten="560.000")
        text = "position;vorjahr;aktuell\n" + "".join(
            f"{a.split(';')[0]};{a.split(';')[2]};{b.split(';')[2]}\n"
            for a, b in zip(before.splitlines()[1:], after.splitlines()[1:]))
        result = kennzahlen.analyse(text)
        self.assertEqual([], result["problems"])
        changes = result["veraenderung"]
        self.assertIsNone(changes["jahresergebnis"]["prozent"])  # profit to loss: no percentage
        self.assertIsNone(changes["eigenkapitalquote"]["prozent"])  # a ratio changes in points only
        self.assertIsNotNone(changes["umsatz"]["prozent"])
        report = kennzahlen.report(result, "X", "2026")
        self.assertIn("nicht aussagekräftig", report)
        self.assertIn("über 15 Jahre: ja (nicht tilgbar)", report)

    def test_report_is_a_table_of_all_ratios(self):
        text = kennzahlen.report(kennzahlen.analyse(MUSTER), "Musterbau GmbH", "2026")
        self.assertIn("| EBITDA | 460.000 EUR | 270.000 EUR |", text)
        self.assertIn("| Eigenkapitalquote | 16,3 % | 9,7 % |", text)
        self.assertIn("Keine Vermutung", text)


if __name__ == "__main__":
    unittest.main()
