import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from agentkit import tabellen
from agentkit.mcp import Fehler

EXTRA = "hat mehr Spalten als die Kopfzeile – ist ein Semikolon im Text oder eine Spalte verschoben?"


class CsvTests(unittest.TestCase):
    def test_delimiter_follows_the_header_line(self):
        self.assertEqual(";", tabellen.delimiter("﻿a;b\n1,2"))
        self.assertEqual(",", tabellen.delimiter("a,b\n1;2"))
        self.assertEqual(",", tabellen.delimiter(""))

    def test_rows_skip_blank_lines_and_keep_line_numbers(self):
        header, rows = tabellen.csv_rows("﻿ Name ;Betrag\n\nA;1\n;\nB\n")
        self.assertEqual(["name", "betrag"], header)
        self.assertEqual([(3, ["A", "1"]), (5, ["B"])], rows)
        self.assertEqual(([], []), tabellen.csv_rows(""))

    def test_record_pads_missing_cells(self):
        self.assertEqual({"a": "1", "b": ""}, tabellen.as_record(["a", "b"], [" 1 "]))

    def test_read_table_names_file_and_line(self):
        rows, problems = tabellen.read_table("x.csv", "a;b\n1;2\n", ("a", "b"))
        self.assertEqual([{"a": "1", "b": "2", "_zeile": "x.csv Zeile 2"}], rows)
        self.assertEqual([], problems)
        rows, problems = tabellen.read_table("x.csv", "a\n1\n", ("a", "b"), ("c",))
        self.assertEqual([], rows)
        self.assertEqual(["x.csv: Spalte fehlt: b (Kopfzeile a;b;c)"], problems)

    def test_row_with_more_cells_than_the_header_refuses_the_file(self):
        content = "a;b\n1;2\n3;4\n5;6;x\n7;8;;y\n"
        rows, problems = tabellen.read_table("x.csv", content, ("a", "b"))
        self.assertEqual([], rows)
        self.assertEqual([f"x.csv Zeile 4 {EXTRA}", f"x.csv Zeile 5 {EXTRA}"], problems)

    def test_empty_trailing_cells_from_excel_are_allowed(self):
        rows, problems = tabellen.read_table("x.csv", "a;b;\n1;2;\n3;4;; \n", ("a", "b"))
        self.assertEqual([], problems)
        self.assertEqual([("1", "2"), ("3", "4")], [(row["a"], row["b"]) for row in rows])
        header, cells = tabellen.csv_rows("a,b\n1,2,,\n", ",")
        self.assertEqual([], tabellen.too_many_cells(header, cells))
        header, cells = tabellen.csv_rows("a,b\n1,2,3\n", ",")
        self.assertEqual([f"Zeile 2 {EXTRA}"], tabellen.too_many_cells(header, cells))

    def test_load_reports_extra_cells_as_problem_of_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "x.csv").write_text("name;betrag\nMüller; Bau;100\n", encoding="utf-8")
            problems: list[str] = []
            self.assertIsNone(tabellen.load(folder, "x.csv", ("name", "betrag"), (), problems))
            self.assertEqual([f"x.csv Zeile 2 {EXTRA}"], problems)

    def test_load_reads_cp1252_and_skips_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            problems: list[str] = []
            self.assertIsNone(tabellen.load(folder, "fehlt.csv", ("a",), (), problems))
            (folder / "x.csv").write_bytes("name\nMüller\n".encode("cp1252"))
            self.assertEqual("Müller", tabellen.load(folder, "x.csv", ("name",), (), problems)[0]["name"])
            self.assertIsNone(tabellen.load(folder, "x.csv", ("konto",), (), problems))
            self.assertEqual(["x.csv: Spalte fehlt: konto (Kopfzeile konto)"], problems)

    def test_records_drop_rows_with_problems(self):
        rows = [{"betrag": "1,00", "datum": "", "_zeile": "x.csv Zeile 2"},
                {"betrag": "x", "datum": "01.01.2026", "_zeile": "x.csv Zeile 3"},
                {"betrag": "2,00", "_zeile": "x.csv Zeile 4"}]
        problems: list[str] = []
        parsed = tabellen.records(rows, {"betrag": tabellen.parse_any_amount}, problems,
                                  {"datum": tabellen.parse_date})
        self.assertEqual([{"betrag": Decimal("1.00"), "datum": None, "_zeile": "x.csv Zeile 2"},
                          {"betrag": Decimal("2.00"), "datum": None, "_zeile": "x.csv Zeile 4"}], parsed)
        self.assertEqual(["x.csv Zeile 3, betrag: 'x' ist kein Betrag wie 1.200,00"], problems)
        self.assertEqual([], tabellen.records(None, {}, problems))

    def test_missing_required_field_is_a_problem(self):
        problems: list[str] = []
        self.assertIsNone(tabellen.field({"_zeile": "x.csv Zeile 2"}, "konto", str, problems))
        self.assertEqual(["x.csv Zeile 2: konto fehlt"], problems)


class ValueTests(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(date(2026, 12, 15), tabellen.parse_date(" 15.12.2026 "))
        self.assertEqual(date(2026, 12, 15), tabellen.parse_date("2026-12-15"))
        self.assertIsNone(tabellen.match_date("15.12.26"))
        with self.assertRaisesRegex(ValueError, "kein Datum wie 15.12.2026"):
            tabellen.parse_date("morgen")
        with self.assertRaisesRegex(ValueError, "zwischen 1900 und 2100"):
            tabellen.parse_date("01.01.1899")

    def test_amounts_german_and_english(self):
        self.assertEqual(Decimal("-1200.00"), tabellen.parse_any_amount("-1.200,00 EUR"))
        self.assertEqual(Decimal("1200"), tabellen.parse_any_amount("1.200"))
        with self.assertRaisesRegex(ValueError, "kein Betrag"):
            tabellen.parse_any_amount("1.2.3,4,5")

    def test_json_round_trip(self):
        data = {"a": [Decimal("1.5"), date(2026, 1, 2)], "b": (None, "x")}
        self.assertEqual({"a": ["1.5", "2026-01-02"], "b": [None, "x"]}, tabellen.jsonable(data))
        self.assertEqual([(Decimal("1.5"), "eur")], tabellen.pool_from_json([["1.5", "eur"]]))


class FileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def test_datei_checks_suffix_and_size(self):
        source = self.folder / "a.csv"
        source.write_text("x;y\n", encoding="utf-8")
        self.assertEqual(source, tabellen.datei({"datei": str(source)}, "datei", ".csv", 100))
        with self.assertRaisesRegex(Fehler, "Keine XML-Datei"):
            tabellen.datei({"datei": str(source)}, "datei", ".xml", 100)
        with self.assertRaisesRegex(Fehler, "größer als 0 MB"):
            tabellen.datei({"datei": str(source)}, "datei", ".csv", 1)

    def test_read_text_never_raises_on_bytes_undefined_in_cp1252(self):
        source = self.folder / "a.csv"
        source.write_bytes(b"name\nM\xfcller\x81\n")
        self.assertEqual("name\nMüller�\n", tabellen.read_text(source))
        source.write_bytes("﻿name\nMüller\n".encode("utf-8"))
        self.assertEqual("name\nMüller\n", tabellen.read_text(source))

    def test_workspace_copy_and_result_folder(self):
        (self.folder / "a.csv").write_text("x", encoding="utf-8")
        workspace = tabellen.new_workspace(self.folder / "Ergebnis" / "1")
        with self.assertRaisesRegex(Fehler, "gibt es schon"):
            tabellen.new_workspace(workspace)
        tabellen.copy_inputs(self.folder, workspace, ("a.csv", "b.csv"))
        self.assertEqual(["a.csv"], sorted(p.name for p in workspace.iterdir()))
        self.assertEqual(workspace, tabellen.result_folder(str(workspace), "Ergebnis", ("a.csv",), "t"))
        with self.assertRaisesRegex(Fehler, "Kein Ergebnisordner von t; zuerst t aufrufen."):
            tabellen.result_folder(str(workspace), "Ergebnis", ("b.csv",), "t")
        with self.assertRaisesRegex(Fehler, "Kein Ergebnisordner"):
            tabellen.result_folder(str(self.folder), "Ergebnis", (), "t")

    def test_write_result_refuses_empty_and_long_text(self):
        target = self.folder / "text.md"

        def write(content):
            return tabellen.write_result(target, content, "Text", 10, check=lambda *_: {"bestanden": True}, key="text")

        self.assertEqual(str(target), write("Inhalt")["text"])
        self.assertEqual("Inhalt", target.read_text(encoding="utf-8"))
        for content in (None, " ", "x" * 11):
            with self.subTest(content=content), self.assertRaisesRegex(Fehler, "Text fehlt oder ist länger als 10"):
                write(content)


if __name__ == "__main__":
    unittest.main()
