"""Write the XLSX files of the eval case controlling-monatsbericht/saldenliste-xlsx.

Standard library only and deterministic (fixed ZIP timestamps), so the committed files can be
regenerated and compared byte for byte: ``python scripts/fixture_xlsx.py``.
Cells are str (shared string), Decimal (number), date (date style) or Formel (with cached value).
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

CASE = Path(__file__).resolve().parents[1] / "agentkit" / "spezialisten" / "controlling-monatsbericht" / "evals" / "saldenliste-xlsx"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
STAMP = (2026, 11, 2, 8, 0, 0)
DATE_STYLE, AMOUNT_STYLE = 1, 2


@dataclass(frozen=True)
class Formel:
    formula: str
    value: Decimal


def _column(index: int) -> str:
    letters = ""
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _cell(ref: str, value, strings: list[str]) -> str:
    if isinstance(value, str):
        if value not in strings:
            strings.append(value)
        return f'<c r="{ref}" t="s"><v>{strings.index(value)}</v></c>'
    if isinstance(value, date):
        serial = (value - date(1899, 12, 30)).days
        return f'<c r="{ref}" s="{DATE_STYLE}"><v>{serial}</v></c>'
    if isinstance(value, Formel):
        return f'<c r="{ref}" s="{AMOUNT_STYLE}"><f>{escape(value.formula)}</f><v>{value.value}</v></c>'
    return f'<c r="{ref}" s="{AMOUNT_STYLE}"><v>{value}</v></c>'


def _sheet(rows: list[list], strings: list[str]) -> str:
    body = []
    for number, row in enumerate(rows, start=1):
        cells = "".join(_cell(f"{_column(i)}{number}", v, strings) for i, v in enumerate(row, start=1) if v is not None)
        if cells:
            body.append(f'<row r="{number}">{cells}</row>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{MAIN}">'
            f'<sheetData>{"".join(body)}</sheetData></worksheet>')


def workbook(sheets: dict[str, list[list]]) -> bytes:
    """A minimal but valid XLSX with shared strings, a date style and an amount style."""
    strings: list[str] = []
    sheet_xml = [_sheet(rows, strings) for rows in sheets.values()]
    names = list(sheets)
    parts = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType='
                      '"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                      for i in range(1, len(names) + 1))
            + '<Override PartName="/xl/sharedStrings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{PKG_RELS}">'
            f'<Relationship Id="rId1" Type="{RELS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{MAIN}" xmlns:r="{RELS}">'
            "<sheets>" + "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>'
                                 for i, n in enumerate(names, start=1)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{PKG_RELS}">'
            + "".join(f'<Relationship Id="rId{i}" Type="{RELS}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                      for i in range(1, len(names) + 1))
            + f'<Relationship Id="rId{len(names) + 1}" Type="{RELS}/styles" Target="styles.xml"/>'
            f'<Relationship Id="rId{len(names) + 2}" Type="{RELS}/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        "xl/styles.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="{MAIN}">'
            '<numFmts count="1"><numFmt numFmtId="164" formatCode="DD.MM.YYYY"/></numFmts>'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            '<borders count="1"><border/></borders>'
            '<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="164" applyNumberFormat="1"/>'
            '<xf numFmtId="4" applyNumberFormat="1"/></cellXfs></styleSheet>',
    }
    for i, xml in enumerate(sheet_xml, start=1):
        parts[f"xl/worksheets/sheet{i}.xml"] = xml
    parts["xl/sharedStrings.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<sst xmlns="{MAIN}" count="{len(strings)}" '
        f'uniqueCount="{len(strings)}">' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, xml in parts.items():
            info = zipfile.ZipInfo(name, STAMP)
            info.create_system = 0  # ZipInfo defaults to 3 off Windows; pin it for identical bytes
            archive.writestr(info, xml.encode("utf-8"), zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def _d(value: str) -> Decimal:
    return Decimal(value)


SALDENLISTE = {"Saldenliste": [
    ["Saldenliste Oktober 2026 – Musterhandel GmbH (synthetische Testdaten)"],
    ["Stichtag", date(2026, 10, 31)],
    ["Beträge in EUR, Erlöse und Aufwände positiv"],
    ["Konto", "Bezeichnung", "Saldo 10/2026", "Saldo 10/2025"],
    [_d("4000"), "Umsatzerlöse 20 %", _d("118350"), _d("109800")],
    [_d("5000"), "Wareneinsatz", _d("46900"), _d("44100")],
    [_d("6200"), "Gehälter", _d("43120"), _d("39900")],
    [_d("7400"), "Miet- und Pachtaufwand", _d("4500"), _d("4400")],
    [_d("7650"), "Werbeaufwand", _d("6150"), _d("5800")],
    [_d("7790"), "Spesen des Geldverkehrs", _d("185.4"), _d("160.2")],
    ["Ergebnis", None, Formel("C5-SUM(C6:C10)", _d("17494.6")), Formel("D5-SUM(D6:D10)", _d("15439.8"))],
    [_d("2800"), "Bank Raiffeisen", _d("61234.56"), _d("48010")],
]}

BUDGET = {"Budget": [
    ["Budget 2026 – Musterhandel GmbH (synthetische Testdaten)"],
    ["Konto", "Bezeichnung", "Budget 10/2026"],
    [_d("4000"), "Umsatzerlöse 20 %", _d("125000")],
    [_d("5000"), "Wareneinsatz", _d("48000")],
    [_d("6200"), "Gehälter", _d("39500")],
    [_d("7400"), "Miet- und Pachtaufwand", _d("4500")],
    [_d("7650"), "Werbeaufwand", _d("6000")],
    [_d("7790"), "Spesen des Geldverkehrs", _d("200")],
    [_d("2800"), "Bank Raiffeisen", _d("55000")],
]}


def main() -> None:
    (CASE / "saldenliste.xlsx").write_bytes(workbook(SALDENLISTE))
    (CASE / "budget.xlsx").write_bytes(workbook(BUDGET))


if __name__ == "__main__":
    main()
