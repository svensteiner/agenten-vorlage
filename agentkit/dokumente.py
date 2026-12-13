"""Read customer documents (PDF, Excel, Word, CSV) with an anchor on every line or cell.

OpenWorker's ``read_file`` decodes every file as UTF-8, so a PDF receipt or an XLSX trial
balance reaches the model as garbage. ``dokument_lesen`` returns text a report can cite:
``Seite 2, Zeile 14: ...`` for PDFs, ``Blatt!B12;Wert`` for workbooks, ``Zeile 3: ...`` for
CSV and text. Cell numbers stay exact: Decimal strings rounded to the 15 significant digits
Excel shows, never floats. A formula without a cached value is reported as such, never as 0.

XLSX and DOCX are parsed with the standard library only. XML parts with DOCTYPE or ENTITY
declarations are refused (XXE, entity expansion) and unpacked sizes are capped (zip bombs).
"""
from __future__ import annotations

import posixpath
import re
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader

from . import erechnung
from .kennzahlen import decode_text
from .mcp import Fehler, bounded_read, path

MAX_FILE_BYTES = 20_000_000
MAX_PART_BYTES = 50_000_000
MAX_UNPACKED_BYTES = 200_000_000
MAX_CHARS = 120_000
MAX_PAGES = 30
EXCEL_DIGITS = 15
EXCEL_EXPONENT = 308  # Excel stores IEEE doubles; larger exponents are not numbers it wrote
LAST_EXCEL_SERIAL = 2958465  # 31.12.9999
NOT_CALCULATED = "Wert nicht berechnet – Datei in Excel öffnen und speichern"
TEXT_SUFFIXES = (".csv", ".txt", ".md")
OLD_FORMATS = {".xls": ".xlsx", ".doc": ".docx"}
_DECLARATION = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_CELL_REF = re.compile(r"^([A-Z]{1,3})(\d+)$")
_HEADING = re.compile(r"(?:heading|berschrift)\s*(\d)", re.IGNORECASE)
_FORMAT_NOISE = re.compile(r'"[^"]*"|\[[^\]]*\]|\\.')
# Built-in number formats that show a date (14-17, 22) or an East Asian date (27-36, 50-58).
_DATE_FORMAT_IDS = frozenset([14, 15, 16, 17, 22, *range(27, 37), *range(50, 59)])

# Ported from microsoft/markitdown, converters/_xlsx_converter.py at 34539c8 (MIT License,
# Copyright (c) Microsoft Corporation; see THIRD_PARTY_NOTICES.md). Some producers write
# the legacy attribute "showZeroes" on <sheetView> where the schema calls it "showZeros".
# The rename is confined to <sheetView> start tags.
_SHEET_VIEW_START_TAG = re.compile(rb"<sheetView(?=[\s/>])[^>]*>")
_SHOW_ZEROES_ATTRIBUTE = re.compile(rb"(?<=[\s])showZeroes(\s*=)")


def _rename_show_zeroes_attribute(data: bytes) -> bytes:
    return _SHEET_VIEW_START_TAG.sub(
        lambda match: _SHOW_ZEROES_ATTRIBUTE.sub(rb"showZeros\1", match.group(0)), data)


TOOLS = [
    {"name": "dokument_lesen",
     "description": "Liest PDF, Excel (.xlsx/.xlsm), Word (.docx) und CSV/Text mit Anker je Zeile oder Zelle: "
                    "'Seite 2, Zeile 14: …' bei PDF, 'Blatt!B12;Wert' bei Excel (Zahlen exakt mit Dezimalpunkt, Datum TT.MM.JJJJ), "
                    "'Zeile 3: …' bei CSV. Diese Anker im Bericht als Beleg angeben. Excel-, PDF- und Word-Dateien "
                    "immer hiermit lesen, nie mit read_file.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {
                         "datei": {"type": "string", "description": "Vollständiger Pfad, z. B. ...\\saldenliste.xlsx"},
                         "seite_von": {"type": "integer", "minimum": 1, "description": "Nur PDF: erste Seite"},
                         "seite_bis": {"type": "integer", "minimum": 1, "description": "Nur PDF: letzte Seite"},
                         "blatt": {"type": "string", "description": "Nur Excel: nur dieses Blatt lesen"}}}},
    *erechnung.TOOLS,
]


class _Package:
    """An Office ZIP package whose parts are read with a size budget and parsed without DTDs."""

    def __init__(self, archive: zipfile.ZipFile, label: str):
        self.archive, self.label = archive, label
        self.names = set(archive.namelist())
        self.budget = MAX_UNPACKED_BYTES
        if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED_BYTES:
            raise Fehler(f"{label} ist entpackt größer als {MAX_UNPACKED_BYTES // 1_000_000} MB; nicht gelesen.")

    def raw(self, name: str) -> bytes | None:
        if name not in self.names:
            return None
        with self.archive.open(name) as handle:
            data = handle.read(min(MAX_PART_BYTES, self.budget) + 1)
        self.budget -= len(data)
        if len(data) > MAX_PART_BYTES or self.budget < 0:
            raise Fehler(f"{self.label}: {name} ist entpackt zu groß; nicht gelesen.")
        return data

    def xml(self, name: str, required: bool = True, repair=None) -> ElementTree.Element | None:
        data = self.raw(name)
        if data is None:
            if required:
                raise Fehler(f"{self.label}: Teil {name} fehlt; Datei in Office öffnen und neu speichern.")
            return None
        return _parse(repair(data) if repair else data, f"{self.label}: {name}")


def _parse(data: bytes, where: str) -> ElementTree.Element:
    """XML without DTD, with namespace prefixes removed from tags and attributes."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Fehler(f"{where} ist nicht UTF-8-kodiert; Datei in Office öffnen und neu speichern.") from exc
    if _DECLARATION.search(text):
        raise Fehler(f"{where} enthält DOCTYPE- oder ENTITY-Deklarationen; aus Sicherheitsgründen nicht gelesen.")
    try:
        root = ElementTree.fromstring(text.lstrip("﻿"))  # nosec B314 - DOCTYPE/ENTITY rejected above
    except ElementTree.ParseError as exc:
        line, column = exc.position
        raise Fehler(f"{where} ist kein gültiges XML (Zeile {line}, Spalte {column}); Datei in Office öffnen "
                     "und neu speichern.") from exc
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
        if any("}" in key for key in element.attrib):
            element.attrib = {key.rsplit("}", 1)[-1]: value for key, value in element.attrib.items()}
    return root


class _Output:
    """Collects lines up to MAX_CHARS; ``full`` turns False once something was left out."""

    def __init__(self):
        self.lines: list[str] = []
        self.size = 0
        self.full = True

    def add(self, line: str) -> bool:
        if not self.full or self.size + len(line) + 1 > MAX_CHARS:
            self.full = False
            return False
        self.lines.append(line)
        self.size += len(line) + 1
        return True

    def text(self) -> str:
        return "\n".join(self.lines)


# --- Excel ---------------------------------------------------------------------------------

def _rich_text(node: ElementTree.Element | None) -> str:
    if node is None:
        return ""
    return "".join(t.text or "" for t in node.findall("t") + node.findall("r/t"))


def _is_date_format(code: str) -> bool:
    cleaned = _FORMAT_NOISE.sub("", code).lower()
    return "d" in cleaned or "y" in cleaned


def _date_styles(package: _Package) -> list[bool]:
    """Per cellXfs index: does the style show a date?"""
    styles = package.xml("xl/styles.xml", required=False)
    if styles is None:
        return []
    custom = {_index(f.get("numFmtId")): f.get("formatCode", "") for f in styles.iter("numFmt")}
    flags = []
    for xf in styles.findall("cellXfs/xf"):
        number = max(_index(xf.get("numFmtId")), 0)
        flags.append(_is_date_format(custom[number]) if number in custom else number in _DATE_FORMAT_IDS)
    return flags


def _sheets(package: _Package) -> tuple[list[dict], bool]:
    workbook = package.xml("xl/workbook.xml")
    relations = package.xml("xl/_rels/workbook.xml.rels")
    targets = {r.get("Id"): r.get("Target", "") for r in relations.iter("Relationship")}
    date1904 = any(p.get("date1904") in ("1", "true") for p in workbook.iter("workbookPr"))
    sheets = []
    for sheet in workbook.iter("sheet"):
        target = targets.get(sheet.get("id"))
        if not target:
            continue
        part = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        sheets.append({"name": sheet.get("name", "?"), "part": part,
                       "hidden": sheet.get("state") in ("hidden", "veryHidden")})
    return sheets, date1904


def _number_text(value: Decimal) -> str:
    """Exact decimal text as Excel shows it: at most 15 significant digits, no exponent."""
    if value.is_zero():
        return "0"
    if abs(value.adjusted()) > EXCEL_EXPONENT:
        return format(value, "E")
    step = Decimal(1).scaleb(value.adjusted() - EXCEL_DIGITS + 1)
    if value.as_tuple().exponent < step.as_tuple().exponent:
        value = value.quantize(step)
    return format(value.normalize(), "f")


def _serial_date(serial: Decimal, date1904: bool) -> str:
    """Excel serial number as TT.MM.JJJJ, with time when the serial has a fraction."""
    if serial > LAST_EXCEL_SERIAL:
        return _number_text(serial)
    days = int(serial)
    if date1904:
        base = datetime(1904, 1, 1)
    else:  # Excel counts the non-existent 29.02.1900, so serials from 60 on are one day ahead
        base = datetime(1899, 12, 30) if days >= 60 else datetime(1899, 12, 31)
    seconds = int(((serial - days) * 86400).to_integral_value())
    moment = base + timedelta(days=days, seconds=seconds)
    if not seconds:
        return moment.strftime("%d.%m.%Y")
    return moment.strftime("%d.%m.%Y %H:%M:%S" if moment.second else "%d.%m.%Y %H:%M")


def _iso_date(raw: str) -> str:
    try:
        moment = datetime.fromisoformat(raw.rstrip("Z"))
    except ValueError:
        return raw
    return moment.strftime("%d.%m.%Y" if moment.time() == datetime.min.time() else "%d.%m.%Y %H:%M")


def _cell_value(cell: ElementTree.Element, strings: list[str], dates: list[bool], date1904: bool) -> str | None:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return _rich_text(cell.find("is"))
    formula = cell.find("f") is not None
    node = cell.find("v")
    raw = None if node is None else (node.text or "")
    if kind == "str" and raw is not None:
        return raw
    if raw is None or not raw.strip():
        return NOT_CALCULATED if formula else None
    if kind == "s":
        index = int(raw) if raw.strip().isdigit() else -1
        return strings[index] if 0 <= index < len(strings) else f"(Text Nr. {raw} fehlt)"
    if kind == "b":
        return "WAHR" if raw.strip() == "1" else "FALSCH"
    if kind == "e":
        return f"{raw} (Fehlerwert in Excel)"
    if kind == "d":
        return _iso_date(raw.strip())
    try:
        number = Decimal(raw.strip())
    except InvalidOperation:
        return raw
    if not number.is_finite():
        return raw
    style = _index(cell.get("s"))
    if 0 <= style < len(dates) and dates[style] and number >= 0:
        return _serial_date(number, date1904)
    return _number_text(number)


def _index(raw: str | None) -> int:
    """A non-negative integer attribute; -1 when it is missing or malformed."""
    raw = (raw or "").strip()
    return int(raw) if raw.isdigit() and len(raw) < 10 else -1


def _column_letters(number: int) -> str:
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _column_number(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def _cells(sheet: ElementTree.Element):
    """(reference, cell) for every cell; references are derived when a producer omits them."""
    row_number = 0
    for row in sheet.iter("row"):
        given = _index(row.get("r"))
        row_number = given if given > 0 else row_number + 1
        column = 0
        for cell in row.findall("c"):
            match = _CELL_REF.match(cell.get("r", ""))
            column = _column_number(match.group(1)) if match else column + 1
            yield f"{_column_letters(column)}{row_number}", cell


def _zeros_hidden(sheet: ElementTree.Element) -> bool:
    return any(view.get("showZeros") in ("0", "false") for view in sheet.iter("sheetView"))


def _read_xlsx(package: _Package, blatt: str | None) -> dict:
    sheets, date1904 = _sheets(package)
    names = [s["name"] for s in sheets]
    if blatt is not None:
        sheets = [s for s in sheets if s["name"].casefold() == blatt.casefold()]
        if not sheets:
            raise Fehler(f"Blatt {blatt!r} gibt es nicht; vorhanden: {', '.join(names)}")
    strings_root = package.xml("xl/sharedStrings.xml", required=False)
    strings = [_rich_text(si) for si in strings_root.findall("si")] if strings_root is not None else []
    context = (strings, _date_styles(package), date1904)
    output, notes = _Output(), []
    for sheet in sheets:
        if output.full:
            root = package.xml(sheet["part"], repair=_rename_show_zeroes_attribute)
            notes += _write_sheet(sheet, root, context, output)
    return {"format": "xlsx", "blaetter": names, "inhalt": output.text(), "hinweise": notes,
            "vollstaendig": output.full}


def _write_sheet(sheet: dict, root: ElementTree.Element, context: tuple, output: _Output) -> list[str]:
    """Add one sheet's cells as ``Blatt!B12;Wert`` lines; returns the notes for it."""
    name, notes, uncalculated = sheet["name"], [], []
    output.add(f"## Blatt {name}{' (ausgeblendet)' if sheet['hidden'] else ''}")
    if _zeros_hidden(root):
        notes.append(f"Blatt {name} blendet in Excel Nullwerte aus; hier stehen sie als 0.")
    for reference, cell in _cells(root):
        value = _cell_value(cell, *context)
        if value in (None, ""):
            continue
        if value == NOT_CALCULATED:
            uncalculated.append(f"{name}!{reference}")
        if not output.add(f"{name}!{reference};{' '.join(value.split())}"):
            notes.append(f"Ausgabe gekürzt vor {name}!{reference}; Blätter einzeln mit 'blatt' lesen.")
            break
    if uncalculated:
        shown = ", ".join(uncalculated[:10]) + (" …" if len(uncalculated) > 10 else "")
        notes.append(f"{len(uncalculated)} Formelzellen ohne berechneten Wert ({shown}): {NOT_CALCULATED}.")
    return notes


# --- Word ----------------------------------------------------------------------------------

def _paragraph_text(paragraph: ElementTree.Element) -> str:
    parts = []
    for node in paragraph.iter():
        if node.tag == "t":
            parts.append(node.text or "")
        elif node.tag == "tab":
            parts.append("\t")
        elif node.tag in ("br", "cr"):
            parts.append(" ")
    return "".join(parts).strip()


def _paragraph_line(paragraph: ElementTree.Element) -> str:
    text = _paragraph_text(paragraph)
    style = paragraph.find("pPr/pStyle")
    heading = _HEADING.search(style.get("val", "")) if style is not None else None
    if text and heading:
        return "#" * min(int(heading.group(1)), 6) + " " + text
    if text and paragraph.find("pPr/numPr") is not None:
        return "- " + text
    return text


def _table_lines(table: ElementTree.Element) -> list[str]:
    rows = [[" ".join(filter(None, (_paragraph_text(p) for p in cell.iter("p")))).replace("|", "\\|")
             for cell in row.findall("tc")] for row in table.findall("tr")]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    return [lines[0], "|" + " --- |" * width, *lines[1:], ""]


def _blocks(container: ElementTree.Element):
    for block in container:
        if block.tag in ("p", "tbl"):
            yield block
        elif block.tag == "sdt":
            content = block.find("sdtContent")
            if content is not None:
                yield from _blocks(content)


def _read_docx(package: _Package) -> dict:
    body = package.xml("word/document.xml").find("body")
    output = _Output()
    for block in _blocks(body if body is not None else ElementTree.Element("body")):
        lines = _table_lines(block) if block.tag == "tbl" else [_paragraph_line(block)]
        if not all(output.add(line) for line in lines if line or block.tag == "tbl"):
            break
    notes = [] if output.full else ["Ausgabe gekürzt; das Dokument ist länger als das Zeichenlimit."]
    return {"format": "docx", "inhalt": output.text(), "hinweise": notes, "vollstaendig": output.full}


# --- PDF -----------------------------------------------------------------------------------

def _page_number(value: object, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise Fehler(f"{name} muss eine Seitenzahl ab 1 sein.")
    return value


def _pdf_reader(source: Path) -> PdfReader:
    try:
        reader = PdfReader(str(source), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise Fehler(f"{source.name} ist passwortgeschützt; bitte eine ungeschützte Fassung ablegen.")
        len(reader.pages)
    except Fehler:
        raise
    except Exception as exc:  # pypdf raises many types for broken or exotic files
        raise Fehler(f"{source.name} ist als PDF nicht lesbar ({type(exc).__name__}); "
                     "bitte neu als PDF speichern oder als Chat-Anhang geben.") from exc
    return reader


def _embedded_invoice_notes(reader: PdfReader) -> list[str]:
    """Point to erechnung_lesen when the PDF carries a ZUGFeRD, Factur-X or XRechnung XML."""
    try:
        names = erechnung.embedded_invoices(reader)
    except Exception:  # a broken attachment tree must not hide the page text
        return []
    return [f"Enthält die E-Rechnung {name} als Anhang: Beträge, UID und IBAN exakt mit erechnung_lesen "
            "lesen, nicht aus dem Seitentext." for name in names]


def _read_pdf(source: Path, von: int | None, bis: int | None) -> dict:
    reader = _pdf_reader(source)
    total = len(reader.pages)
    first = von or 1
    if first > total:
        raise Fehler(f"{source.name} hat nur {total} Seiten.")
    last = min(bis or total, total, first + MAX_PAGES - 1)
    if last < first:
        raise Fehler("seite_bis liegt vor seite_von.")
    output, notes = _Output(), _embedded_invoice_notes(reader)
    for number in range(first, last + 1):
        try:
            text = reader.pages[number - 1].extract_text(extraction_mode="layout") or ""
        except Exception as exc:  # one broken page must not hide the others
            text = None
            notes.append(f"Seite {number} ist beschädigt ({type(exc).__name__}).")
        lines = [(i, line.rstrip()) for i, line in enumerate((text or "").splitlines(), start=1) if line.strip()]
        if text is not None and not lines:
            notes.append(f"Seite {number} enthält keinen Text (Scan) – als Chat-Anhang geben oder OCR-Fassung ablegen.")
        added = output.add(f"## Seite {number}") and all(
            output.add(f"Seite {number}, Zeile {i}: {line}") for i, line in lines)
        if not added:
            notes.append(f"Ausgabe gekürzt in Seite {number}; weiter mit seite_von={number}.")
            break
    else:
        if last < total:
            output.full = False
            notes.append(f"Seiten {first}–{last} von {total} gelesen; weiter mit seite_von={last + 1}.")
    return {"format": "pdf", "seiten": total, "inhalt": output.text(), "hinweise": notes,
            "vollstaendig": output.full}


# --- Text ----------------------------------------------------------------------------------

def _read_text(source: Path) -> dict:
    output = _Output()
    for number, line in enumerate(decode_text(bounded_read(source, MAX_FILE_BYTES)).splitlines(), start=1):
        if line.strip() and not output.add(f"Zeile {number}: {line.rstrip()}"):
            break
    notes = [] if output.full else ["Ausgabe gekürzt; die Datei ist länger als das Zeichenlimit."]
    if not output.lines:
        notes.append("Die Datei ist leer oder enthält nur Leerzeilen.")
    return {"format": "text", "inhalt": output.text(), "hinweise": notes, "vollstaendig": output.full}


# --- Entry point ---------------------------------------------------------------------------

def _office(source: Path, reader, *args) -> dict:
    try:
        with zipfile.ZipFile(source) as archive:
            return reader(_Package(archive, source.name), *args)
    except Fehler:
        raise
    except (zipfile.BadZipFile, ValueError, ArithmeticError, LookupError, RuntimeError, NotImplementedError,
            EOFError) as exc:  # encrypted or exotic ZIPs and malformed parts must not stop the server
        raise Fehler(f"{source.name} ist keine gültige Office-Datei ({type(exc).__name__}); "
                     "in Office öffnen und neu speichern.") from exc


def _source(arguments: dict) -> Path:
    source = path(arguments.get("datei"), "datei")
    if not source.is_file():
        raise Fehler(f"Datei fehlt: {source}")
    if source.stat().st_size > MAX_FILE_BYTES:
        raise Fehler(f"{source.name} ist größer als {MAX_FILE_BYTES // 1_000_000} MB; bitte aufteilen.")
    return source


def _options(arguments: dict, suffix: str) -> tuple[int | None, int | None, str | None]:
    von = _page_number(arguments.get("seite_von"), "seite_von")
    bis = _page_number(arguments.get("seite_bis"), "seite_bis")
    blatt = arguments.get("blatt")
    blatt = None if blatt is None else _sheet_name(blatt)
    if (von or bis) and suffix != ".pdf":
        raise Fehler("seite_von und seite_bis gelten nur für PDF-Dateien.")
    if blatt and suffix not in (".xlsx", ".xlsm"):
        raise Fehler("blatt gilt nur für Excel-Dateien.")
    return von, bis, blatt


def _sheet_name(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 100:
        raise Fehler("blatt muss ein Blattname sein, z. B. Saldenliste.")
    return value.strip()


def lesen(arguments: dict) -> dict:
    """Read one document; the result names the file, its format, the anchored text and notes."""
    source = _source(arguments)
    suffix = source.suffix.lower()
    von, bis, blatt = _options(arguments, suffix)
    if suffix in OLD_FORMATS:
        raise Fehler(f"Altes Format {suffix}: bitte in Office als {OLD_FORMATS[suffix]} speichern.")
    if suffix == ".pdf":
        result = _read_pdf(source, von, bis)
    elif suffix in (".xlsx", ".xlsm"):
        result = _office(source, _read_xlsx, blatt)
    elif suffix == ".docx":
        result = _office(source, _read_docx)
    elif suffix in TEXT_SUFFIXES:
        result = _read_text(source)
    elif suffix == ".xml":
        raise Fehler(f"{source.name}: XML-Dateien (E-Rechnungen) mit erechnung_lesen lesen.")
    else:
        raise Fehler(f"{source.name}: Format {suffix or 'ohne Endung'} wird nicht gelesen; "
                     "möglich sind .pdf, .xlsx, .xlsm, .docx, .csv, .txt, .md.")
    return {"datei": str(source), **result}


def call(name: str, arguments: dict) -> dict:
    return erechnung.lesen(arguments) if name == "erechnung_lesen" else lesen(arguments)
