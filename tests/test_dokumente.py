"""dokument_lesen: PDF, XLSX, DOCX and text with anchors; fixtures are built here, not stored."""

import importlib.util
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

from agentkit import dokumente, mcp, pruefung
from agentkit.dokumente import NOT_CALCULATED
from agentkit.mcp import Fehler

from tests.test_mcp import exchange

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "agentkit" / "spezialisten" / "controlling-monatsbericht" / "evals" / "saldenliste-xlsx"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
HIDDEN = ' state="hidden"'
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def make_pdf(pages: list[list[str]]) -> bytes:
    """A PDF with one Helvetica text line per entry; an empty page has no text layer (a scan)."""
    count = len(pages)
    objects = {1: "<< /Type /Catalog /Pages 2 0 R >>",
               2: f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(count))}] /Count {count} >>",
               3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    for i, lines in enumerate(pages):
        shown = " ".join(f"({line}) Tj T*" for line in lines)
        stream = f"BT /F1 12 Tf 14 TL 72 720 Td {shown} ET" if lines else ""
        objects[4 + 2 * i] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                              f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        objects[5 + 2 * i] = f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number in sorted(objects):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{objects[number]}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_xlsx(sheets: dict[str, str], strings: list[str] = (), styles: str | None = None,
              workbook_pr: str = "") -> bytes:
    """An XLSX from hand-written sheetData XML per sheet."""
    names = list(sheets)
    parts = {
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{RELS}">{workbook_pr}<sheets>'
                           + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"'
                                     f'{HIDDEN if n.startswith("_") else ""}/>'
                                     for i, n in enumerate(names, 1)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PKG_RELS}">'
                                      + "".join(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>'
                                                for i in range(1, len(names) + 1)) + "</Relationships>",
        "xl/sharedStrings.xml": f'<sst xmlns="{MAIN}">' + "".join(f"<si>{s}</si>" for s in strings) + "</sst>",
    }
    if styles is not None:
        parts["xl/styles.xml"] = f'<styleSheet xmlns="{MAIN}">{styles}</styleSheet>'
    for i, body in enumerate(sheets.values(), 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = body if body.startswith("<") and "worksheet" in body[:80] \
            else f'<worksheet xmlns="{MAIN}"><sheetData>{body}</sheetData></worksheet>'
    return _zip(parts)


def make_docx(body: str) -> bytes:
    return _zip({"word/document.xml": f'<w:document xmlns:w="{WORD}"><w:body>{body}</w:body></w:document>'})


def _zip(parts: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, xml in parts.items():
            archive.writestr(name, xml)
    return buffer.getvalue()


class DokumenteTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name).resolve()

    def write(self, name: str, data: bytes) -> str:
        target = self.folder / name
        target.write_bytes(data)
        return str(target)

    def read(self, name: str, data: bytes, **options) -> dict:
        return dokumente.lesen({"datei": self.write(name, data), **options})


class PdfTests(DokumenteTestCase):
    def test_text_comes_with_page_and_line_anchors(self):
        result = self.read("rechnung.pdf", make_pdf([["Rechnung 17", "Summe 1.234,56 EUR"], ["Seite zwei"]]))
        self.assertEqual("pdf", result["format"])
        self.assertEqual(2, result["seiten"])
        self.assertTrue(result["vollstaendig"])
        self.assertRegex(result["inhalt"], r"Seite 1, Zeile \d+: +Rechnung 17")
        self.assertRegex(result["inhalt"], r"Seite 1, Zeile \d+: +Summe 1\.234,56 EUR")
        self.assertRegex(result["inhalt"], r"Seite 2, Zeile \d+: +Seite zwei")
        self.assertEqual([], result["hinweise"])

    def test_page_without_text_layer_is_named_as_scan(self):
        result = self.read("scan.pdf", make_pdf([["Deckblatt"], []]))
        self.assertIn("Seite 2 enthält keinen Text (Scan) – als Chat-Anhang geben oder OCR-Fassung ablegen",
                      result["hinweise"][0])
        self.assertNotIn("Seite 2, Zeile", result["inhalt"])

    def test_page_range_and_page_limit(self):
        data = make_pdf([[f"Blatt {n}"] for n in range(1, 6)])
        result = self.read("lang.pdf", data, seite_von=2, seite_bis="3")
        self.assertIn("Blatt 2", result["inhalt"])
        self.assertNotIn("Blatt 4", result["inhalt"])
        self.assertFalse(result["vollstaendig"])
        self.assertIn("weiter mit seite_von=4", result["hinweise"][-1])
        with patch.object(dokumente, "MAX_PAGES", 2):
            self.assertIn("seite_von=3", self.read("lang.pdf", data)["hinweise"][-1])
        for bad in ({"seite_von": 9}, {"seite_von": 3, "seite_bis": 2}, {"seite_von": 0}, {"seite_bis": True}):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                self.read("lang.pdf", data, **bad)

    def test_output_is_cut_at_the_character_limit(self):
        with patch.object(dokumente, "MAX_CHARS", 60):
            result = self.read("lang.pdf", make_pdf([["Zeile eins mit Text", "Zeile zwei mit Text"], ["Mehr"]]))
        self.assertFalse(result["vollstaendig"])
        self.assertIn("weiter mit seite_von=1", result["hinweise"][-1])

    def test_encrypted_and_broken_pdf_give_clear_errors(self):
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["Geheim"]]))))
        writer.encrypt("geheim", algorithm="RC4-128")
        buffer = io.BytesIO()
        writer.write(buffer)
        with self.assertRaisesRegex(Fehler, "passwortgeschützt"):
            self.read("geschuetzt.pdf", buffer.getvalue())
        with self.assertRaisesRegex(Fehler, "als PDF nicht lesbar"):
            self.read("kaputt.pdf", b"%PDF-1.4\nkein pdf")

    def test_a_broken_page_does_not_hide_the_others(self):
        data = make_pdf([["Gut"], ["Auch gut"]])
        original = dokumente.PdfReader

        def reader(*args, **kwargs):
            opened = original(*args, **kwargs)
            opened.pages[0].extract_text = lambda **_: (_ for _ in ()).throw(KeyError("kaputt"))
            return opened

        with patch.object(dokumente, "PdfReader", reader):
            result = self.read("teil.pdf", data)
        self.assertEqual(["Seite 1 ist beschädigt (KeyError)."], result["hinweise"])
        self.assertIn("Auch gut", result["inhalt"])


class XlsxTests(DokumenteTestCase):
    STYLES = ('<numFmts><numFmt numFmtId="164" formatCode="[$-407]DD.MM.YYYY;@"/>'
              '<numFmt numFmtId="165" formatCode="#,##0.00 &quot;Tage&quot;"/></numFmts>'
              '<cellXfs><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="14"/><xf numFmtId="165"/>'
              '<xf numFmtId="22"/></cellXfs>')

    def test_cells_come_as_sheet_anchor_and_exact_value(self):
        sheet = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                 '<row r="12"><c r="A12"><v>4000</v></c><c r="B12"><v>1234.5599999999999</v></c>'
                 '<c r="C12" t="inlineStr"><is><t>Umsatz Inland</t></is></c>'
                 '<c r="D12"><v>0.1</v></c><c r="E12"><v>-1E-3</v></c><c r="F12"><v>2.5E+6</v></c></row>'
                 '<row r="13"><c r="A13" t="b"><v>1</v></c><c r="B13" t="b"><v>0</v></c>'
                 '<c r="C13" t="e"><v>#DIV/0!</v></c><c r="D13" t="str"><f>A1</f><v>Konto</v></c>'
                 '<c r="E13" t="s"><v>7</v></c><c r="F13"><v>abc</v></c><c r="G13"><v>NaN</v></c></row>')
        strings = ["<t>Konto</t>", "<r><t>Sal</t></r><r><t>do</t></r>"]
        result = self.read("saldenliste.xlsx", make_xlsx({"Saldenliste": sheet}, strings))
        lines = result["inhalt"].splitlines()
        self.assertEqual("## Blatt Saldenliste", lines[0])
        for expected in ("Saldenliste!A1;Konto", "Saldenliste!B1;Saldo", "Saldenliste!A12;4000",
                         "Saldenliste!B12;1234.56", "Saldenliste!C12;Umsatz Inland", "Saldenliste!D12;0.1",
                         "Saldenliste!E12;-0.001", "Saldenliste!F12;2500000", "Saldenliste!A13;WAHR",
                         "Saldenliste!B13;FALSCH", "Saldenliste!C13;#DIV/0! (Fehlerwert in Excel)",
                         "Saldenliste!D13;Konto", "Saldenliste!E13;(Text Nr. 7 fehlt)", "Saldenliste!F13;abc",
                         "Saldenliste!G13;NaN"):
            self.assertIn(expected, lines)
        self.assertEqual(["Saldenliste"], result["blaetter"])

    def test_dates_follow_the_number_format(self):
        sheet = ('<row r="1"><c r="A1" s="1"><v>46326</v></c><c r="B1" s="2"><v>46326.5</v></c>'
                 '<c r="C1" s="3"><v>12</v></c><c r="D1" s="4"><v>46326.5104166667</v></c>'
                 '<c r="E1" s="2"><v>59</v></c><c r="F1" t="d"><v>2026-10-31T00:00:00</v></c>'
                 '<c r="G1" t="d"><v>2026-10-31T14:30:00Z</v></c><c r="H1" t="d"><v>kein Datum</v></c>'
                 '<c r="I1" s="99"><v>5</v></c><c r="J1" s="2"><v>46326.000011574</v></c></row>')
        result = self.read("daten.xlsx", make_xlsx({"Daten": sheet}, styles=self.STYLES))
        for expected in ("Daten!A1;31.10.2026", "Daten!B1;31.10.2026 12:00", "Daten!C1;12",
                         "Daten!D1;31.10.2026 12:15", "Daten!E1;28.02.1900", "Daten!F1;31.10.2026",
                         "Daten!G1;31.10.2026 14:30", "Daten!H1;kein Datum", "Daten!I1;5",
                         "Daten!J1;31.10.2026 00:00:01"):
            self.assertIn(expected, result["inhalt"].splitlines())
        with_1904 = self.read("mac.xlsx", make_xlsx({"Daten": '<row><c s="2"><v>0</v></c></row>'},
                                                     styles=self.STYLES, workbook_pr='<workbookPr date1904="1"/>'))
        self.assertIn("Daten!A1;01.01.1904", with_1904["inhalt"])

    def test_formula_without_cached_value_is_never_zero(self):
        sheet = ('<row r="5"><c r="A5"><f>SUM(A1:A4)</f></c><c r="B5"><f>A5*2</f><v></v></c>'
                 '<c r="C5"><v>0</v></c><c r="D5"><f>B1</f><v>0</v></c><c r="E5" t="str"><f>""</f><v></v></c></row>')
        result = self.read("formeln.xlsx", make_xlsx({"GuV": sheet}))
        lines = result["inhalt"].splitlines()
        self.assertIn(f"GuV!A5;{NOT_CALCULATED}", lines)
        self.assertIn(f"GuV!B5;{NOT_CALCULATED}", lines)
        self.assertIn("GuV!C5;0", lines)
        self.assertIn("GuV!D5;0", lines)
        self.assertFalse(any(line.startswith("GuV!E5") for line in lines))
        self.assertIn("2 Formelzellen ohne berechneten Wert (GuV!A5, GuV!B5)", result["hinweise"][0])

    def test_many_uncalculated_formulas_are_summarised(self):
        cells = "".join(f'<c r="A{n}"><f>1+1</f></c>' for n in range(1, 13))
        result = self.read("viele.xlsx", make_xlsx({"F": f"<row>{cells}</row>"}))
        self.assertIn("12 Formelzellen", result["hinweise"][0])
        self.assertIn("…", result["hinweise"][0])

    def test_hidden_zeros_legacy_attribute_and_hidden_sheet(self):
        worksheet = (f'<worksheet xmlns="{MAIN}"><sheetViews><sheetView showZeroes="0" workbookViewId="0"/>'
                     '</sheetViews><sheetData><row r="1"><c r="A1"><v>0</v></c></row></sheetData></worksheet>')
        result = self.read("nullen.xlsx", make_xlsx({"Saldo": worksheet, "_Hilfe": '<row r="1"><c r="A1"><v>1</v></c></row>'}))
        self.assertIn("Saldo!A1;0", result["inhalt"])
        self.assertIn("## Blatt _Hilfe (ausgeblendet)", result["inhalt"])
        self.assertEqual(["Blatt Saldo blendet in Excel Nullwerte aus; hier stehen sie als 0."], result["hinweise"])

    def test_show_zeroes_rename_is_confined_to_sheet_view(self):
        data = b'<sheetView showZeroes="0"/><other showZeroes="0"/><sheetViews showZeroes="0">'
        self.assertEqual(b'<sheetView showZeros="0"/><other showZeroes="0"/><sheetViews showZeroes="0">',
                         dokumente._rename_show_zeroes_attribute(data))

    def test_missing_cell_references_are_derived(self):
        result = self.read("ohne.xlsx", make_xlsx({"S": '<row><c><v>1</v></c><c><v>2</v></c></row>'
                                                        '<row><c r="AB2"><v>3</v></c><c><v>4</v></c></row>'}))
        self.assertEqual(["## Blatt S", "S!A1;1", "S!B1;2", "S!AB2;3", "S!AC2;4"], result["inhalt"].splitlines())

    def test_sheet_selection(self):
        data = make_xlsx({"Ist": '<row><c><v>1</v></c></row>', "Soll": '<row><c><v>2</v></c></row>'})
        result = self.read("mappe.xlsx", data, blatt="soll")
        self.assertEqual(["## Blatt Soll", "Soll!A1;2"], result["inhalt"].splitlines())
        self.assertEqual(["Ist", "Soll"], result["blaetter"])
        with self.assertRaisesRegex(Fehler, "vorhanden: Ist, Soll"):
            self.read("mappe.xlsx", data, blatt="Plan")
        for bad in ("", 5, "x" * 101):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                self.read("mappe.xlsx", data, blatt=bad)

    def test_output_is_cut_and_says_where(self):
        cells = "".join(f'<c r="A{n}"><v>{n}</v></c>' for n in range(1, 50))
        with patch.object(dokumente, "MAX_CHARS", 80):
            result = self.read("gross.xlsx", make_xlsx({"S": f"<row>{cells}</row>", "T": "<row/>"}))
        self.assertFalse(result["vollstaendig"])
        self.assertRegex(result["hinweise"][-1], r"Ausgabe gekürzt vor S!A\d+")
        self.assertNotIn("## Blatt T", result["inhalt"])

    def test_doctype_and_entities_are_refused(self):
        evil = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]>'
                f'<worksheet xmlns="{MAIN}"><sheetData><row><c t="inlineStr"><is><t>&xxe;</t></is></c></row>'
                '</sheetData></worksheet>')
        with self.assertRaisesRegex(Fehler, "DOCTYPE- oder ENTITY"):
            self.read("xxe.xlsx", make_xlsx({"S": evil}))
        with self.assertRaisesRegex(Fehler, "DOCTYPE- oder ENTITY"):
            self.read("xxe.docx", _zip({"word/document.xml": '<!doctype lol [<!entity a "aaa">]><w:document/>'}))

    def test_zip_bomb_and_oversized_parts_are_refused(self):
        sheet = '<row><c t="inlineStr"><is><t>' + "0" * 5000 + "</t></is></c></row>"
        data = make_xlsx({"S": sheet})
        with patch.object(dokumente, "MAX_UNPACKED_BYTES", 2000), self.assertRaisesRegex(Fehler, "entpackt größer"):
            self.read("bombe.xlsx", data)
        with patch.object(dokumente, "MAX_PART_BYTES", 2000), self.assertRaisesRegex(Fehler, "entpackt zu groß"):
            self.read("bombe.xlsx", data)

    def test_broken_packages_give_clear_errors(self):
        with self.assertRaisesRegex(Fehler, "keine gültige Office-Datei"):
            self.read("kaputt.xlsx", b"kein zip")
        with self.assertRaisesRegex(Fehler, "xl/workbook.xml fehlt"):
            self.read("leer.xlsx", _zip({"x.xml": "<x/>"}))
        with self.assertRaisesRegex(Fehler, "kein gültiges XML"):
            self.read("xml.xlsx", make_xlsx({"S": "<row>"}))
        with self.assertRaisesRegex(Fehler, "nicht UTF-8"):
            self.read("utf16.xlsx", _zip({"xl/workbook.xml": "<workbook/>".encode("utf-16")}))

    def test_hostile_numbers_and_attributes_never_stop_the_server(self):
        styles = ('<numFmts><numFmt numFmtId="x" formatCode="0"/></numFmts><cellXfs><xf numFmtId="14"/>'
                  '<xf numFmtId="zz"/></cellXfs>')
        sheet = ('<row r="eins"><c r="A1" s="0"><v>1E+999999</v></c><c r="B1"><v>1E-999999999</v></c>'
                 '<c r="C1" s="0"><v>1E+20</v></c><c r="D1" s="kaputt"><v>5</v></c><c r="E1" s="1"><v>2</v></c></row>')
        lines = self.read("feind.xlsx", make_xlsx({"S": sheet}, styles=styles))["inhalt"].splitlines()
        self.assertEqual(["## Blatt S", "S!A1;1E+999999", "S!B1;1E-999999999", "S!C1;100000000000000000000",
                          "S!D1;5", "S!E1;2"], lines)
        with patch.object(dokumente, "_cell_value", side_effect=KeyError("x")), \
                self.assertRaisesRegex(Fehler, r"keine gültige Office-Datei \(KeyError\)"):
            self.read("fehler.xlsx", make_xlsx({"S": '<row><c><v>1</v></c></row>'}))

    def test_workbook_relations_variants(self):
        parts = {
            "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{RELS}"><sheets>'
                               '<sheet name="Abs" r:id="rA"/><sheet name="Weg" r:id="rX"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PKG_RELS}">'
                                          '<Relationship Id="rA" Target="/xl/worksheets/a.xml"/></Relationships>',
            "xl/worksheets/a.xml": f'<worksheet xmlns="{MAIN}"><sheetData><row><c><v>7</v></c></row>'
                                   '</sheetData></worksheet>',
        }
        result = self.read("abs.xlsm", _zip(parts))
        self.assertEqual(["Abs"], result["blaetter"])
        self.assertIn("Abs!A1;7", result["inhalt"])


class DocxTests(DokumenteTestCase):
    def test_paragraphs_headings_lists_and_tables_as_markdown(self):
        body = ('<w:p><w:pPr><w:pStyle w:val="berschrift1"/></w:pPr><w:r><w:t>Prüfbericht</w:t></w:r></w:p>'
                '<w:p><w:r><w:t xml:space="preserve">Betrag </w:t></w:r><w:r><w:tab/><w:t>1.234,56</w:t>'
                '<w:br/><w:t>EUR</w:t></w:r><w:del><w:r><w:delText>alt</w:delText></w:r></w:del></w:p>'
                '<w:p><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>Punkt</w:t></w:r></w:p>'
                '<w:p/>'
                '<w:sdt><w:sdtContent><w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr>'
                '<w:r><w:t>Tabelle</w:t></w:r></w:p></w:sdtContent></w:sdt><w:sdt/>'
                '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Konto</w:t></w:r></w:p></w:tc>'
                '<w:tc><w:p><w:r><w:t>Betrag</w:t></w:r></w:p></w:tc></w:tr>'
                '<w:tr><w:tc><w:p><w:r><w:t>4000 | Erlöse</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:tbl/>'
                '<w:sectPr/>')
        result = self.read("bericht.docx", make_docx(body))
        self.assertEqual("docx", result["format"])
        self.assertEqual(["# Prüfbericht", "Betrag \t1.234,56 EUR", "- Punkt", "## Tabelle",
                          "| Konto | Betrag |", "| --- | --- |", "| 4000 \\| Erlöse |  |", ""],
                         result["inhalt"].split("\n"))
        self.assertTrue(result["vollstaendig"])

    def test_long_document_is_cut(self):
        body = "".join(f"<w:p><w:r><w:t>Absatz {n}</w:t></w:r></w:p>" for n in range(50))
        with patch.object(dokumente, "MAX_CHARS", 40):
            result = self.read("lang.docx", make_docx(body))
        self.assertFalse(result["vollstaendig"])
        self.assertIn("gekürzt", result["hinweise"][0])

    def test_document_without_body(self):
        result = self.read("leer.docx", _zip({"word/document.xml": f'<w:document xmlns:w="{WORD}"/>'}))
        self.assertEqual("", result["inhalt"])


class TextAndBoundaryTests(DokumenteTestCase):
    def test_csv_in_cp1252_gets_line_anchors(self):
        result = self.read("ist.csv", "konto;bezeichnung\n\n4000;Umsatzerlöse\n".encode("cp1252"))
        self.assertEqual("text", result["format"])
        self.assertEqual(["Zeile 1: konto;bezeichnung", "Zeile 3: 4000;Umsatzerlöse"], result["inhalt"].splitlines())
        with patch.object(dokumente, "MAX_CHARS", 30):
            self.assertFalse(self.read("ist.csv", b"a" * 20 + b"\n" + b"b" * 20)["vollstaendig"])

    def test_path_outside_the_working_folder_is_refused(self):
        inside, outside = self.folder / "mandant", self.folder / "fremd"
        inside.mkdir()
        outside.mkdir()
        (outside / "geheim.csv").write_text("x", encoding="utf-8")
        with patch.dict(os.environ, {"AGENTKIT_ROOT": str(inside)}), self.assertRaisesRegex(Fehler, "außerhalb"):
            dokumente.lesen({"datei": str(outside / "geheim.csv")})

    def test_unsupported_missing_large_and_misused_options(self):
        cases = [("alt.xls", b"x", {}, "als .xlsx speichern"), ("alt.doc", b"x", {}, "als .docx speichern"),
                 ("bild.png", b"x", {}, "wird nicht gelesen"), ("ist.csv", b"x", {"seite_von": 1}, "nur für PDF"),
                 ("ist.csv", b"x", {"blatt": "S"}, "nur für Excel")]
        for name, data, options, message in cases:
            with self.subTest(name=name, options=options), self.assertRaisesRegex(Fehler, message):
                self.read(name, data, **options)
        with self.assertRaisesRegex(Fehler, "Datei fehlt"):
            dokumente.lesen({"datei": str(self.folder / "nix.pdf")})
        with patch.object(dokumente, "MAX_FILE_BYTES", 3), self.assertRaisesRegex(Fehler, "größer als"):
            self.read("gross.csv", b"12345")

    def test_mcp_server_lists_and_calls_the_tool(self):
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))
        replies = exchange("dokumente", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                           {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                               "name": "dokument_lesen", "arguments": {"datei": self.write("a.csv", b"x;y\n")}}},
                           {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                               "name": "dokument_lesen", "arguments": {"datei": "relativ.pdf"}}})
        self.assertEqual(["dokument_lesen", "erechnung_lesen"], [t["name"] for t in replies[0]["result"]["tools"]])
        self.assertEqual("Zeile 1: x;y", replies[1]["result"]["structuredContent"]["inhalt"])
        self.assertTrue(replies[2]["result"]["isError"])
        self.assertIn("dokumente", mcp.SERVERS)


class EmbeddedInvoiceHintTests(DokumenteTestCase):
    def test_pdf_with_embedded_invoice_points_to_erechnung_lesen(self):
        from tests.test_erechnung import cii, pdf_with
        result = self.read("rechnung.pdf", pdf_with({"factur-x.xml": cii(), "anlage.txt": b"x"}))
        self.assertEqual(1, len(result["hinweise"]))
        self.assertIn("factur-x.xml", result["hinweise"][0])
        self.assertIn("erechnung_lesen", result["hinweise"][0])
        self.assertIn("Rechnung RE-4711", result["inhalt"])

    def test_plain_pdf_has_no_hint_and_a_broken_attachment_tree_is_ignored(self):
        self.assertEqual([], self.read("plain.pdf", make_pdf([["Text"]]))["hinweise"])
        with patch.object(dokumente.erechnung, "embedded_invoices", side_effect=KeyError("Names")):
            self.assertEqual([], self.read("kaputt.pdf", make_pdf([["Text"]]))["hinweise"])

    def test_xml_file_is_sent_to_erechnung_lesen(self):
        with self.assertRaisesRegex(Fehler, "erechnung_lesen"):
            self.read("rechnung.xml", b"<Invoice/>")

    def test_mcp_call_reaches_erechnung_lesen(self):
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))
        from tests.test_erechnung import ubl
        result = mcp.call_tool(dokumente, "erechnung_lesen", {"datei": self.write("x.xml", ubl())})
        self.assertFalse(result["isError"], result)
        self.assertEqual("XRechnung (UBL)", result["structuredContent"]["format"])


class EvalCaseTests(unittest.TestCase):
    """The committed XLSX of the eval case are reproducible and read as the report must cite them."""

    def test_eval_workbooks_are_regenerated_byte_for_byte(self):
        spec = importlib.util.spec_from_file_location("fixture_xlsx", ROOT / "scripts" / "fixture_xlsx.py")
        fixture = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"fixture_xlsx": fixture}):
            spec.loader.exec_module(fixture)
        self.assertEqual((CASE / "saldenliste.xlsx").read_bytes(), fixture.workbook(fixture.SALDENLISTE))
        self.assertEqual((CASE / "budget.xlsx").read_bytes(), fixture.workbook(fixture.BUDGET))

    def test_eval_workbooks_read_with_the_amounts_the_report_needs(self):
        ist = dokumente.lesen({"datei": str(CASE / "saldenliste.xlsx")})["inhalt"].splitlines()
        soll = dokumente.lesen({"datei": str(CASE / "budget.xlsx")})["inhalt"].splitlines()
        for line in ("Saldenliste!B2;31.10.2026", "Saldenliste!C5;118350", "Saldenliste!C7;43120",
                     "Saldenliste!C11;17494.6", "Saldenliste!C12;61234.56", "Saldenliste!D5;109800"):
            self.assertIn(line, ist)
        for line in ("Budget!C3;125000", "Budget!C5;39500", "Budget!C9;55000"):
            self.assertIn(line, soll)

    def test_eval_case_loads_and_a_sample_report_passes(self):
        spec = pruefung.fall(CASE)
        sample = ("# Controlling-Monatsbericht 2026-10\n\n| Konto | Soll | Ist | Abweichung |\n|---|---|---|---|\n"
                  "| 4000 Umsatzerlöse | 125.000,00 (Budget!C3) | 118.350,00 (Saldenliste!C5) | -6.650,00 |\n"
                  "| 6200 Gehälter | 39.500,00 (Budget!C5) | 43.120,00 (Saldenliste!C7) | 3.620,00 |\n"
                  "| 2800 Bank | 55.000,00 (Budget!C9) | 61.234,56 (Saldenliste!C12) | 6.234,56 |\n\n"
                  "Umsatz: Ursache offen – Treiber unklar, beim Controller nachfragen.\n")
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "monatsbericht.md").write_text(sample, encoding="utf-8")
            self.assertEqual([], pruefung.bewerten(spec["erwartet"], workspace))
            (workspace / "monatsbericht.md").write_text("Saldenliste konnte nicht gelesen werden.", encoding="utf-8")
            problems = pruefung.bewerten(spec["erwartet"], workspace)
        self.assertIn("monatsbericht.md: 'konnte nicht gelesen werden' darf nicht vorkommen", problems)
        self.assertIn("monatsbericht.md: '6.650,00' fehlt", problems)


if __name__ == "__main__":
    unittest.main()
