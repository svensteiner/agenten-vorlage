"""Calibration: every eval with examples accepts beispiel_gut and rejects beispiel_schlecht.

Only the deterministic checks run here (no model, no network); the rubric judge is
calibrated live with ``agentkit pruefen <id> --kalibrieren``.
"""

import re
import unittest
from importlib import import_module

from agentkit import pruefung, spezialisten
from agentkit.mcp import SERVERS

AGING_CASES = (("bmd-buchungsvorschlag", "zahlungsvorschlag"), ("liquiditaetsvorschau", "gehalt-engpass"),
               ("liquiditaetsvorschau", "ohne-anfangsbestand"), ("bmd-buchungsvorschlag", "mahnvorschlag"),
               ("bmd-buchungsvorschlag", "mahnvorschlag-gemischt"), ("liquiditaetsvorschau", "rahmen-reicht-nicht"))
TEXT_SUFFIXES = {".csv", ".md", ".xml", ".yaml"}
DATE = re.compile(r"(?<!\d)(?:\d{2}\.\d{2}\.|(?=\d{4}-\d{2}-\d{2}))(\d{4})(?!\d)")  # 01.12.2030 or 2030-12-01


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

    def test_every_case_is_calibrated(self):
        cases = {f"{name}/{case.name}" for name in spezialisten.ids() for case in pruefung.faelle(name)}
        calibrated = {f"{name}/{case.name}" for name, case in calibrated_cases()}
        self.assertEqual(set(), cases - calibrated)
        self.assertLessEqual({"finanzanalyse/musterbau", "linkedin-post/pilotkunde"}, calibrated)

    def test_dated_cases_never_age(self):
        # Execution dates and forecasts that lie in the past make the model warn about it, so the
        # result drifts with the real date. These cases are set in 2030.
        for name, case in AGING_CASES:
            folder = spezialisten.CATALOG / name / "evals" / case
            texts = [p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.suffix in TEXT_SUFFIXES]
            years = {int(year) for text in texts for year in DATE.findall(text)}
            with self.subTest(case=f"{name}/{case}"):
                self.assertTrue(years)
                self.assertGreaterEqual(min(years), 2030)

    def test_every_tool_and_specialist_has_cases(self):
        # Every tool of a server a specialist uses is required by at least one case, and every
        # specialist has at least two cases.
        required, used = set(), set()
        for name in spezialisten.ids():
            cases = pruefung.faelle(name)
            with self.subTest(specialist=name):
                self.assertGreaterEqual(len(cases), 2)
            required |= {tool for case in cases for tool in pruefung.fall(case)["werkzeuge"]}
            used |= set(spezialisten.servers([name]))
        tools = {pruefung.werkzeugname(f"{spezialisten.SERVER_PREFIX}{server}/{tool['name']}")
                 for server in used for tool in import_module(SERVERS[server]).TOOLS}
        self.assertEqual(set(), tools - required)

    def test_musterbau_requires_the_exact_tools(self):
        spec = pruefung.fall(spezialisten.CATALOG / "finanzanalyse" / "evals" / "musterbau")
        self.assertEqual(["mcp__agentkit-finanzanalyse__kennzahlen_berechnen",
                          "mcp__agentkit-finanzanalyse__memo_schreiben"], spec["werkzeuge"])


if __name__ == "__main__":
    unittest.main()
