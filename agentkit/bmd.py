"""Deterministic check of a BMD NTCS booking import before anyone imports it.

The format is the common semicolon CSV of the BMD booking import: one row per booking,
amounts gross with decimal comma, dates TT.MM.JJJJ, ``buchcode`` 1 = Soll and 2 = Haben,
``betrag`` and ``buchcode`` refer to ``konto``. Column order is free because each office
defines its own import layout; tax codes and booking symbols are installation specific and
therefore only checked for presence. The check never touches BMD itself.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

REQUIRED = ("satzart", "konto", "gkonto", "belegnr", "belegdatum", "buchsymbol", "buchcode",
            "prozent", "steuercode", "betrag", "steuer", "text")
AUSTRIAN_RATES = (0, 10, 13, 20)
TOLERANCE = Decimal("0.01")
_ACCOUNT = re.compile(r"^\d{1,9}$")
_AMOUNT = re.compile(r"^-?[0-9]{1,14}(,[0-9]{1,2})?$")


def _fmt(value: Decimal) -> str:
    return f"{value:.2f}".replace(".", ",")


def _amount(raw: str, field: str, problems: list[str], where: str) -> Decimal | None:
    if "." in raw and "," not in raw:
        problems.append(f"{where}: {field} '{raw}' braucht Dezimalkomma, z. B. {raw.replace('.', ',')}")
        return None
    if not _AMOUNT.match(raw):
        problems.append(f"{where}: {field} '{raw}' ist kein Betrag wie 120,00")
        return None
    try:
        return Decimal(raw.replace(",", "."))
    except InvalidOperation:  # pragma: no cover - the pattern already excludes this
        problems.append(f"{where}: {field} '{raw}' ist kein Betrag")
        return None


def _check_row(row: dict[str, str], where: str, rates: tuple[int, ...], problems: list[str]) -> Decimal | None:
    for field in ("konto", "gkonto"):
        if not _ACCOUNT.match(row[field]):
            problems.append(f"{where}: {field} '{row[field]}' muss eine Kontonummer sein")
    try:
        datetime.strptime(row["belegdatum"], "%d.%m.%Y")
    except ValueError:
        problems.append(f"{where}: belegdatum '{row['belegdatum']}' ist kein Datum TT.MM.JJJJ")
    if row["buchcode"] not in {"1", "2"}:
        problems.append(f"{where}: buchcode '{row['buchcode']}' muss 1 (Soll) oder 2 (Haben) sein")
    for field in ("belegnr", "buchsymbol", "text"):
        if not row[field]:
            problems.append(f"{where}: {field} fehlt")
    rate = int(row["prozent"]) if re.fullmatch(r"[0-9]{1,2}", row["prozent"]) else None
    if rate not in rates:
        allowed = ", ".join(str(r) for r in rates)
        problems.append(f"{where}: prozent '{row['prozent']}' ist kein erlaubter Steuersatz ({allowed})")
    gross = _amount(row["betrag"], "betrag", problems, where)
    tax = _amount(row["steuer"], "steuer", problems, where)
    if gross is not None and gross == 0:
        problems.append(f"{where}: betrag ist 0")
    if gross is not None and tax is not None and rate in rates:
        expected = (abs(gross) * rate / (100 + rate)).quantize(TOLERANCE)
        if abs(abs(tax) - expected) > TOLERANCE:
            problems.append(f"{where}: steuer {_fmt(tax)} passt nicht zu {rate} % aus brutto "
                            f"{_fmt(gross)} (erwartet {_fmt(expected)})")
    return gross


def check_import(text: str, rates: tuple[int, ...] = AUSTRIAN_RATES, *, strict: bool = False) -> dict:
    try:
        return _check_import(text, rates, strict=strict)
    except csv.Error:
        return {"rows": 0, "betrag_summe": "0,00", "problems": ["CSV-Format ungültig"]}


def _check_import(text: str, rates: tuple[int, ...], *, strict: bool) -> dict:
    """Return ``{"rows", "betrag_summe", "problems"}``; an empty problem list means importable."""
    text = text.lstrip("﻿")
    if not text.strip():
        return {"rows": 0, "betrag_summe": "0,00", "problems": ["Datei ist leer"]}
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
    header = [name.strip().lower() for name in next(reader)]
    if len(set(header)) != len(header):
        return {"rows": 0, "betrag_summe": "0,00", "problems": ["Doppelte Spalten"]}
    missing = [name for name in REQUIRED if name not in header]
    if missing:
        return {"rows": 0, "betrag_summe": "0,00",
                "problems": [f"Pflichtspalte fehlt: {name}" for name in missing]}
    problems: list[str] = []
    seen: dict[tuple[str, str, str], int] = {}
    total = Decimal(0)
    rows = 0
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        rows += 1
        where = f"Zeile {line_no}"
        if len(values) != len(header):
            problems.append(f"{where}: {len(values)} statt {len(header)} Spalten")
            continue
        row = {name: values[i].strip() for i, name in enumerate(header)}
        gross = _check_row(row, where, rates, problems)
        if gross is not None:
            total += gross
            if strict and row["prozent"] in {str(r) for r in rates} and _AMOUNT.fullmatch(row["steuer"]):
                tax = Decimal(row["steuer"].replace(",", "."))
                rate = int(row["prozent"])
                expected = (gross * rate / (100 + rate)).quantize(TOLERANCE)
                if tax != expected:
                    problems.append(f"{where}: Steuerbetrag oder Vorzeichen stimmt nicht centgenau")
        key = (row["belegnr"], row["konto"], _fmt(gross) if gross is not None else row["betrag"])
        if key in seen:
            problems.append(f"{where}: Doppelte Buchung wie Zeile {seen[key]} "
                            f"(belegnr {key[0]}, konto {key[1]}, betrag {key[2]})")
        else:
            seen[key] = line_no
    if not rows:
        problems.append("Keine Buchungszeilen")
    return {"rows": rows, "betrag_summe": _fmt(total), "problems": problems}


TOOLS = [
    {"name": "bmd_import_pruefen",
     "description": "Prüft eine BMD-NTCS-Importdatei (Semikolon-CSV) auf Pflichtspalten, Beträge, Steuersätze, "
                    "Datum und doppelte Buchungen. Liefert passed=false mit jedem Problem; dann die Datei korrigieren "
                    "und erneut prüfen, bis passed=true ist.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {"datei": {"type": "string",
                                              "description": "Vollständiger Pfad der Importdatei, z. B. ...\buchungen.csv"}}}},
]
MAX_IMPORT_BYTES = 5_000_000


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError as exc:
            from .mcp import Fehler
            raise Fehler("CSV-Kodierung ungültig.") from exc


def call(name: str, arguments: dict) -> dict:
    from .mcp import Fehler, bounded_read, path

    source = path(arguments.get("datei"), "datei")
    if source.suffix.lower() != ".csv" or not source.is_file():
        raise Fehler(f"Keine CSV-Datei: {source}")
    result = check_import(decode(bounded_read(source, MAX_IMPORT_BYTES)), strict=True)
    return {**result, "passed": not result["problems"], "datei": str(source)}
