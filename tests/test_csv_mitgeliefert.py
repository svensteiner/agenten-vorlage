"""Every CSV shipped in agentkit (eval cases, skills, examples) loads through the tool that reads it.

A row with more non-empty cells than its header is refused since the rule in ``tabellen``; this
test keeps every shipped file inside that rule and loadable by its real reader.
"""
import unittest
from pathlib import Path

import agentkit
from agentkit import (abschluss, abstimmung, bmd, kennzahlen, liquiditaet, mahnung, reisekosten, reisekosten_saetze,
                      tabellen, uva, zahlungen)

PACKAGE = Path(agentkit.__file__).parent
SHIPPED = sorted(PACKAGE.rglob("*.csv"))
TEXT_ONLY = {"ist.csv", "soll.csv"}  # controlling-monatsbericht reads them with dokument_lesen as text


def _no_extra_cells(problems: list[str]) -> list[str]:
    return [problem for problem in problems if kennzahlen.EXTRA_CELLS in problem]


def _case(path: Path) -> str:
    return path.relative_to(PACKAGE).parts[3] if path.relative_to(PACKAGE).parts[0] == "spezialisten" else ""


class ShippedCsvTests(unittest.TestCase):
    def setUp(self):
        self.covered: set[Path] = set()

    def load(self, path: Path) -> str:
        self.covered.add(path)
        return tabellen.read_text(path)

    def test_there_are_shipped_csv_files(self):
        self.assertGreater(len(SHIPPED), 50)

    def test_every_csv_keeps_to_the_header_width(self):
        for path in SHIPPED:
            with self.subTest(datei=str(path.relative_to(PACKAGE))):
                content = tabellen.read_text(path)
                header, rows = tabellen.csv_rows(content, tabellen.delimiter(content), path.name)
                self.assertEqual([], tabellen.too_many_cells(header, rows))
                self.assertEqual([], tabellen.read_table(path.name, content, ())[1])

    def test_every_csv_loads_through_its_tool(self):
        folder_tools = {"liquiditaetsvorschau": liquiditaet.read_inputs, "monatsabschluss": abschluss.read_inputs}
        for folder in sorted({path.parent for path in SHIPPED}):
            parts = folder.relative_to(PACKAGE).parts  # spezialisten/<id>/evals/<fall>
            if len(parts) == 4 and parts[0] == "spezialisten" and parts[1] in folder_tools:
                with self.subTest(ordner=str(folder.relative_to(PACKAGE))):
                    folder_tools[parts[1]](folder)
                    self.covered.update(folder.glob("*.csv"))
        for path in SHIPPED:
            if path in self.covered:
                continue
            with self.subTest(datei=str(path.relative_to(PACKAGE))):
                self.load_one(path)
        missing = [str(p.relative_to(PACKAGE)) for p in SHIPPED if p not in self.covered and p.name not in TEXT_ONLY]
        self.assertEqual([], missing, "CSV ohne Werkzeug im Test")

    def load_one(self, path: Path) -> None:
        name, case = path.name, _case(path)
        if name == "posten.csv" and "forderungsagent" in path.parts:
            from agentkit.risiko.forderungen import pruefen
            self.assertTrue(pruefen(self.load(path), "2026-12-10")["posten"])
        elif name == "offene_posten.csv" and case == "zahlungsvorschlag":
            self.assertEqual([], zahlungen.offene_posten(name, self.load(path))[1])
        elif name == "offene_posten.csv" and case.startswith("mahnvorschlag"):
            self.assertEqual([], mahnung.offene_posten(name, self.load(path))[1])
        elif name == "offene_posten.csv" and case == "bankabstimmung":
            self.assertEqual([], abstimmung.offene_posten(self.load(path))[1])
        elif name == "lieferantenstamm.csv":
            self.assertEqual([], _no_extra_cells(zahlungen.lieferantenstamm(name, self.load(path))[1]))
        elif name in ("buchungen.csv", "reisebuchungen.csv"):
            content = self.load(path)
            self.assertEqual([], _no_extra_cells(bmd.check_import(content)["problems"]))
            abstimmung.posten_aus_buchungen(content)
        elif name == "reisen.csv":
            self.assertTrue(reisekosten.tabelle(name, self.load(path)))
        elif name == "zahlen.csv":
            self.assertEqual([], _no_extra_cells(kennzahlen.read_figures(self.load(path))[1]))
        elif name in ("standardzuordnung.csv", "zuordnung.csv"):
            self.assertTrue(uva.parse_mapping(self.load(path)))
        elif name == "auslandssaetze.csv":
            self.load(path)
            reisekosten_saetze.auslandssaetze.cache_clear()
            rates = reisekosten_saetze.auslandssaetze()
            # the source holds a semicolon; it was cut off while the cell was not quoted
            self.assertTrue(all("; LStR 2002 Rz 1405" in rate.quelle for rate in rates))


if __name__ == "__main__":
    unittest.main()
