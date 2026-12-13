"""Shared helpers of the tool modules: CSV tables, amounts, dates, input files and result folders.

Every message is German because it goes back to the model as a ``Fehler`` or a listed problem.
"""
from __future__ import annotations

import csv
import io
import json
import re
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .kennzahlen import BROKEN_CSV, COMMA_SEPARATED, EXTRA_CELLS, comma_separated, decode_text, extra_cells
from .mcp import Fehler, bounded_read, inside, path

FIRST_YEAR, LAST_YEAR = 1900, 2100
DATE_PATTERNS = ("%d.%m.%Y", "%Y-%m-%d")
MAX_TABLE_BYTES = 5_000_000
_MIXED_AMOUNT = re.compile(r"-?\d+(\.\d{1,2})?")
_THOUSANDS_ONLY = re.compile(r"-?\d{1,3}(\.\d{3})+")


# --- files -----------------------------------------------------------------------------------------

def datei(arguments: dict, key: str, suffix: str, limit: int) -> Path:
    """The absolute path in ``arguments[key]``: an existing file with ``suffix`` below ``limit`` bytes."""
    source = path(arguments.get(key), key)
    if source.suffix.lower() != suffix:
        raise Fehler(f"Keine {suffix[1:].upper()}-Datei: {source}")
    if not source.is_file():
        raise Fehler(f"Keine {suffix[1:].upper()}-Datei gefunden: {source}; den vollständigen Pfad einer "
                     "vorhandenen Datei angeben.")
    if source.stat().st_size > limit:
        raise Fehler(f"Datei ist größer als {limit // 1_000_000} MB.")
    return source


def read_text(source: Path) -> str:
    """UTF-8 with or without BOM, else cp1252 as Excel writes CSV on Windows; at most MAX_TABLE_BYTES."""
    if source.stat().st_size > MAX_TABLE_BYTES:
        raise Fehler(f"{source.name} ist größer als {MAX_TABLE_BYTES // 1_000_000} MB; bitte aufteilen.")
    return decode_text(bounded_read(source, MAX_TABLE_BYTES))


# --- CSV -------------------------------------------------------------------------------------------

def delimiter(content: str) -> str:
    """Semicolon when the header line has one, else comma."""
    lines = content.lstrip("﻿").splitlines()
    return ";" if lines and ";" in lines[0] else ","


def csv_rows(content: str, separator: str = ";", name: str = "Die Datei") -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Lower-case header and the non-blank rows with their line number (the header is line 1).

    A semicolon file saved with commas and a file the csv module cannot split raise ``Fehler``."""
    if separator == ";" and comma_separated(content):
        raise Fehler(f"{name} ist {COMMA_SEPARATED}.")
    try:
        rows = list(csv.reader(io.StringIO(content.lstrip("﻿"), newline=""), delimiter=separator, strict=True))
    except csv.Error as exc:
        raise Fehler(f"{name} {BROKEN_CSV}.") from exc
    header = [cell.strip().lower() for cell in rows[0]] if rows else []
    names = [name for name in header if name]
    if len(set(names)) != len(names):
        raise Fehler(f"{name} enthält doppelte Spaltennamen.")
    return header, [(line_no, values) for line_no, values in enumerate(rows[1:], start=2)
                    if any(v.strip() for v in values)]


def too_many_cells(header: list[str], rows: list[tuple[int, list[str]]]) -> list[str]:
    """``Zeile N hat mehr Spalten …`` for every row with non-empty cells beyond the header, which a
    semicolon in the text or a shifted column leaves; empty trailing cells (Excel's closing ';') pass."""
    return [f"Zeile {line_no} {EXTRA_CELLS}" for line_no, values in rows if extra_cells(values, len(header))]


def as_record(header: list[str], values: list[str]) -> dict[str, str]:
    """One row as {column: stripped value}; missing trailing cells are empty."""
    return {column: (values[i].strip() if i < len(values) else "") for i, column in enumerate(header)}


def read_table(name: str, content: str, required: tuple[str, ...],
               optional: tuple[str, ...] = ()) -> tuple[list[dict], list[str]]:
    """Rows as dicts of stripped strings, or no rows and the problems; every problem names the file
    (and the line). A row with more non-empty cells than the header refuses the whole file."""
    if not content.lstrip("﻿").strip():
        return [], [f"{name}: Datei ist leer (Kopfzeile {';'.join(required + optional)})"]
    header, rows = csv_rows(content, name=name)
    missing = [column for column in required if column not in header]
    if missing:
        return [], [f"{name}: Spalte fehlt: {', '.join(missing)} (Kopfzeile {';'.join(required + optional)})"]
    overflow = too_many_cells(header, rows)
    if overflow:
        return [], [f"{name} {problem}" for problem in overflow]
    return [{**as_record(header, values), "_zeile": f"{name} Zeile {line_no}"} for line_no, values in rows], []


def load(folder: Path, name: str, required: tuple[str, ...], optional: tuple[str, ...],
         problems: list[str]) -> list[dict] | None:
    """The rows of ``folder/name``; None when the file is missing or its header is incomplete."""
    source = inside(folder, folder / name)
    if not source.is_file():
        return None
    rows, header_problems = read_table(name, read_text(source), required, optional)
    problems += header_problems
    return None if header_problems else rows


def field(record: dict, column: str, parse, problems: list[str], *, optional: bool = False):
    """``parse(record[column])``; an empty or bad cell is a problem naming file, line and column."""
    raw = record.get(column, "")
    if not raw:
        if not optional:
            problems.append(f"{record['_zeile']}: {column} fehlt")
        return None
    try:
        return parse(raw)
    except ValueError as exc:
        problems.append(f"{record['_zeile']}, {column}: {exc}")
        return None


def records(rows: list[dict] | None, required: dict, problems: list[str], optional: dict | None = None) -> list[dict]:
    """Parse every row by its columns ({column: parser}); an empty optional cell stays None.
    Rows with problems are dropped, the problems name file and line."""
    parsed = []
    for row in rows or []:
        before = len(problems)
        item = {column: field(row, column, parse, problems) for column, parse in required.items()}
        item.update({column: field(row, column, parse, problems, optional=True)
                     for column, parse in (optional or {}).items()})
        if len(problems) == before:
            parsed.append({**item, "_zeile": row["_zeile"]})
    return parsed


# --- values ----------------------------------------------------------------------------------------

def match_date(value: str) -> date | None:
    """``TT.MM.JJJJ`` or ``JJJJ-MM-TT``; None for anything else."""
    for pattern in DATE_PATTERNS:
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None


def parse_date(raw: str) -> date:
    """A date between 1900 and 2100; raises ValueError otherwise."""
    day = match_date(raw.strip())
    if day is None:
        raise ValueError(f"'{raw}' ist kein Datum wie 15.12.2026")
    if not FIRST_YEAR <= day.year <= LAST_YEAR:
        raise ValueError(f"'{raw}' liegt nicht zwischen {FIRST_YEAR} und {LAST_YEAR}")
    return day


def parse_any_amount(raw: str) -> Decimal:
    """``2.400,00``, ``2400,00``, ``2400.00`` or ``-415,2``; raises ValueError otherwise."""
    value = re.sub(r"[\s€]|EUR", "", raw)
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    elif _THOUSANDS_ONLY.fullmatch(value):
        value = value.replace(".", "")
    if not _MIXED_AMOUNT.fullmatch(value):
        raise ValueError(f"'{raw}' ist kein Betrag wie 1.200,00")
    return Decimal(value)


# --- result folders --------------------------------------------------------------------------------

def jsonable(value):
    """Decimals and dates as strings, recursively, so the result can be saved as JSON."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


def save_json(target: Path, data: dict) -> None:
    target.write_text(json.dumps(jsonable(data), ensure_ascii=False), encoding="utf-8")


def pool_from_json(raw: list) -> list[tuple[Decimal, str]]:
    """The saved (value, kind) pairs of a number check back as Decimals."""
    return [(Decimal(value), kind) for value, kind in raw]


def new_workspace(workspace: Path) -> Path:
    inside(workspace.parent.parent, workspace)
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise Fehler(f"{workspace} gibt es schon; in einer Sekunde erneut aufrufen.") from exc
    return workspace


def copy_inputs(folder: Path, workspace: Path, names: tuple[str, ...]) -> None:
    """Copy every input file that exists, so the result folder documents what was computed."""
    for name in names:
        source = inside(folder, folder / name)
        if source.is_file():
            (workspace / name).write_bytes(bounded_read(source, MAX_TABLE_BYTES))


def result_folder(value: object, results: str, files: tuple[str, ...], tool: str) -> Path:
    """A result folder of ``tool``: below a folder named ``results`` and holding ``files``."""
    workspace = path(value, "ergebnisordner")
    if workspace.parent.name != results or not all(inside(workspace, workspace / name).is_file() for name in files):
        raise Fehler(f"Kein Ergebnisordner von {tool}; zuerst {tool} aufrufen.")
    return workspace


def write_result(target: Path, content: object, label: str, limit: int, *, check, key: str) -> dict:
    """Write the model's text; empty, too long or a link as target is refused."""
    if not isinstance(content, str) or not content.strip() or len(content) > limit:
        raise Fehler(f"{label} fehlt oder ist länger als {limit} Zeichen.")
    inside(target.parent, target)
    result = check(target.parent, content)
    if not result["bestanden"]:
        return {key: None, **result}
    handle = tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False, encoding="utf-8")
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(content)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return {key: str(target), **result}
