"""Calibration: every eval with examples accepts beispiel_gut and rejects beispiel_schlecht.

Only the deterministic checks run here (no model, no network); the rubric judge is
calibrated live with ``agentkit pruefen <id> --kalibrieren``.
"""

import unittest

from agentkit import pruefung, spezialisten


def calibrated_cases():
    return [(name, case) for name in spezialisten.ids() for case in pruefung.faelle(name)
            if all((case / example).is_dir() for example in pruefung.BEISPIELE)]


class EvalCalibrationTests(unittest.TestCase):
    def test_good_example_passes_and_bad_example_fails(self):
        for name, case in calibrated_cases():
            erwartet = pruefung.fall(case)["erwartet"]
            with self.subTest(case=f"{name}/{case.name}"):
                self.assertEqual([], pruefung.bewerten(erwartet, case / "beispiel_gut"))
                self.assertNotEqual([], pruefung.bewerten(erwartet, case / "beispiel_schlecht"))

    def test_core_cases_are_calibrated(self):
        names = {f"{name}/{case.name}" for name, case in calibrated_cases()}
        self.assertLessEqual({"finanzanalyse/musterbau", "linkedin-post/pilotkunde"}, names)

    def test_musterbau_requires_the_exact_tools(self):
        spec = pruefung.fall(spezialisten.CATALOG / "finanzanalyse" / "evals" / "musterbau")
        self.assertEqual(["mcp__agentkit-finanzanalyse__kennzahlen_berechnen",
                          "mcp__agentkit-finanzanalyse__memo_schreiben"], spec["werkzeuge"])


if __name__ == "__main__":
    unittest.main()
