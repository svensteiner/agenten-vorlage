"""Hostile inputs at every MCP tool: a correct result or a German ``Fehler``, never a traceback.

Every tool of every server in ``mcp.SERVERS`` needs an entry in ``SPECS``; a new tool without one
fails ``test_every_tool_has_hostile_cases``. Each case runs through the real ``mcp.call_tool`` in a
temporary folder that is the only one ``AGENTKIT_ROOT`` allows. An amount or date cell must be
refused or read exactly like its plain spelling (``1.234,56`` like ``1234,56``): the two results are
compared. ``python -m tests.test_feindliche_eingaben`` prints the matrix tool x input -> outcome.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from unittest.mock import patch

from agentkit import bmd, camt, dokumente, erechnung, erechnung_xml, kennzahlen, mahnung, mcp, tabellen, uva

EVALS = Path(mcp.__file__).resolve().parent / "spezialisten"
BMD = EVALS / "bmd-buchungsvorschlag" / "evals"
LIQUIDITY = EVALS / "liquiditaetsvorschau" / "evals" / "gehalt-engpass"
CLOSING = EVALS / "monatsabschluss" / "evals" / "sonderzahlungen-juni"
FIGURES = EVALS / "finanzanalyse" / "evals" / "musterbau" / "zahlen.csv"
MARCH = EVALS / "uva-vorbereitung" / "evals" / "maerz-standardzuordnung" / "buchungen.csv"
WORKBOOK = EVALS / "controlling-monatsbericht" / "evals" / "saldenliste-xlsx" / "saldenliste.xlsx"
CONTRACT = EVALS / "controlling-monatsbericht" / "evals" / "wartungsvertrag-docx" / "Wartungsvertrag-Klimaanlage.docx"
TOO_BIG = 25_000_000  # above every limit of the tools (2, 5, 10 and 20 MB)
BOMB_PART = 60_000_000  # above dokumente.MAX_PART_BYTES, about 60 KB compressed
HUGE_CELL = 200_000  # above the field limit of the csv module (131072)
FIXED_TIME = (2026, 1, 1, 0, 0, 0)

# One of these words is in every message to the model; the other pattern marks Python or English text.
GERMAN = re.compile(r"\b(ist|nicht|fehlt|kein|keine|bitte|angeben|größer|liegt|außerhalb|Datei|Zeile|Spalte|"
                    r"prüfen|enthält|Ordner|zuerst|gültig|zugänglich|abgelehnt|wird)\b", re.IGNORECASE)
NOT_GERMAN = re.compile(r"Interner Fehler|Errno|No such file|Permission denied|Traceback|has no attribute|"
                        r"syntax error|not well-formed|no element found|mismatched tag|invalid literal|"
                        r"could not convert|unsupported operand|NoneType|field larger")
EMPTY_NOTE = re.compile(r"leer|keine (Buchungs|Konto)?zeile", re.IGNORECASE)

# case: (cell, the same value in its plain spelling); None means the cell must be refused.
AMOUNTS = {"betrag_tausender": ("1.234,56", "1234,56"), "betrag_negativ": ("-1.234,56", "-1234,56"),
           "betrag_klammer": ("(1.234,56)", "-1234,56"), "betrag_punkt": ("1234.56", "1234,56"),
           "betrag_text": ("zwölfhundert", None)}
DATES = {"datum_kurz": ("1.3.2030", "01.03.2030"), "datum_iso": ("2030-03-01", "01.03.2030"),
         "datum_ungueltig": ("31.02.2030", None)}
SAME_AS_VALID = {"cp1252", "bom", "komma", "zu_viele_spalten_leer"}  # same result as the valid file, or refused
MUST_FAIL = {"fehlt", "relativ", "aussen", "zu_gross", "kein_xml", "kein_zip", "zip_bombe", "doctype",
             "ordner_fehlt", "ordner_relativ", "ordner_aussen", "kein_ergebnisordner", "text_leer", "text_zu_lang",
             "text_keine_zeichenkette", "keine_zeichenkette", "ausgabe_ordner_fehlt"}

PATHS = ("fehlt", "relativ", "aussen", "zu_gross")
CSV_CASES = (*PATHS, "leer", "nur_kopfzeile", "cp1252", "bom", "komma", "zu_viele_spalten", "zu_viele_spalten_leer",
             "zu_wenige_spalten", "riesenzelle", "nullbyte", *AMOUNTS, *DATES)
# dokument_lesen shows any separator and every cell as text
TEXT_CASES = tuple(case for case in CSV_CASES if case not in ("komma", "zu_viele_spalten_leer"))
EXTRA_CELLS = "mehr Spalten als die Kopfzeile"
XML_CASES = (*PATHS, "leer", "kein_xml", "doctype", "cp1252", "bom")
OFFICE_CASES = (*PATHS, "leer", "kein_zip", "zip_bombe", "doctype")
WRITER_CASES = ("ordner_fehlt", "ordner_relativ", "ordner_aussen", "kein_ergebnisordner", "text_leer",
                "text_zu_lang", "text_keine_zeichenkette", "text_feindlich")
STRING_CASES = ("leer", "zu_lang", "keine_zeichenkette", "umlaute", "steuerzeichen")


@dataclass(frozen=True)
class Spec:
    """One tool with a valid input folder; the hostile inputs replace ``target``."""

    tool: str
    server: str
    files: dict[str, Path]
    arguments: Callable[[Path], dict]
    cases: tuple[str, ...]
    target: str | None = None
    argument: str | None = None  # the argument naming ``target``; None for folder tools
    amount: str | None = None
    date: str | None = None
    row: int = 1  # the data row whose cells are changed
    kind: str = "csv"


def _run(server: str, tool: str, arguments: dict) -> dict:
    return mcp.call_tool(mcp.server(server), tool, arguments)


def _folder(**extra) -> Callable[[Path], dict]:
    return lambda folder: {"ordner": str(folder), **extra}


def _file(argument: str, name: str, **extra) -> Callable[[Path], dict]:
    """Arguments with the file ``name``; extra values starting with @ are files of the folder too."""
    def build(folder: Path) -> dict:
        return {argument: str(folder / name),
                **{k: str(folder / v[1:]) if str(v).startswith("@") else v for k, v in extra.items()}}
    return build


def _written(server: str, tool: str, **arguments) -> Callable[[Path], dict]:
    """Writer tools: run the computing tool first and use its result folder."""
    def build(folder: Path) -> dict:
        result = _run(server, tool, {"ordner": str(folder), **arguments})
        if result["isError"]:
            raise AssertionError(result["content"][0]["text"])
        return {"ergebnisordner": result["structuredContent"]["ergebnisordner"], "text": "# Bericht\n"}
    return build


def _all(folder: Path) -> dict[str, Path]:
    return {p.name: p for p in folder.glob("*.csv")}


_PAYER = {"auftraggeber_iban": "AT79 2011 1000 1234 5678", "auftraggeber_name": "Tischlerei Huber e.U."}
_BANK = {"auszug.xml": BMD / "bankabstimmung" / "kontoauszug-2026-11.xml",
         "offene_posten.csv": BMD / "bankabstimmung" / "offene_posten.csv"}
_FINANCE = {"unternehmen": "Musterbau GmbH", "jahr": "2026"}
_CLOSE = {"unternehmen": "Muster GmbH", "monat": "06.2026"}

SPECS = (
    Spec("eingang_pruefen", "risiko", {"eingang.xml": EVALS / "eingangsrechnung/evals/standard/eingang.xml"},
         _file("datei", "eingang.xml"), XML_CASES, "eingang.xml", "datei", kind="xml"),
    Spec("forderungen_pruefen", "risiko", {"posten.csv": EVALS / "forderungsagent/evals/tagesliste/posten.csv"},
         _file("datei", "posten.csv", stichtag="2026-12-10"), PATHS, "posten.csv", "datei"),
    Spec("auftrag_pruefen", "risiko", {"auftrag.json": EVALS / "auftragspruefung/evals/rahmen/auftrag.json"},
         _file("datei", "auftrag.json"), PATHS, "auftrag.json", "datei"),
    Spec("kennzahlen_berechnen", "finanzanalyse", {"zahlen.csv": FIGURES}, _folder(**_FINANCE), CSV_CASES,
         "zahlen.csv", amount="aktuell"),
    Spec("memo_schreiben", "finanzanalyse", {"zahlen.csv": FIGURES},
         _written("finanzanalyse", "kennzahlen_berechnen", **_FINANCE), WRITER_CASES, kind="writer"),
    Spec("liquiditaet_berechnen", "finanzanalyse", _all(LIQUIDITY), _folder(unternehmen="Tischlerei Huber"),
         CSV_CASES, "offene_posten.csv", amount="betrag", date="faellig"),
    Spec("liquiditaet_berechnen", "finanzanalyse", _all(LIQUIDITY), _folder(unternehmen="Tischlerei Huber"),
         CSV_CASES, "bank.csv", amount="kontostand", date="datum"),
    Spec("vorschau_schreiben", "finanzanalyse", _all(LIQUIDITY),
         _written("finanzanalyse", "liquiditaet_berechnen", unternehmen="Tischlerei Huber"), WRITER_CASES,
         kind="writer"),
    Spec("bmd_import_pruefen", "bmd", {"buchungen.csv": MARCH}, _file("datei", "buchungen.csv"), CSV_CASES,
         "buchungen.csv", "datei", amount="betrag", date="belegdatum"),
    Spec("kontoauszug_lesen", "bmd", {"auszug.xml": _BANK["auszug.xml"]}, _file("datei", "auszug.xml"), XML_CASES,
         "auszug.xml", "datei", kind="xml"),
    Spec("iban_pruefen", "bmd", {}, lambda folder: {"iban": "AT61 1904 3002 3457 3201"}, STRING_CASES,
         argument="iban", kind="string"),
    Spec("bank_abgleichen", "bmd", _BANK,
         _file("kontoauszug", "auszug.xml", offene_posten="@offene_posten.csv", ausgabe="@abstimmung.md"),
         (*CSV_CASES, "ausgabe_ordner_fehlt"), "offene_posten.csv", "offene_posten", amount="betrag",
         date="faellig"),
    Spec("bank_abgleichen", "bmd", _BANK, _file("kontoauszug", "auszug.xml", offene_posten="@offene_posten.csv"),
         XML_CASES, "auszug.xml", "kontoauszug", kind="xml"),
    Spec("uva_berechnen", "bmd", {"buchungen.csv": MARCH}, _file("buchungen", "buchungen.csv", zeitraum="03.2026"),
         CSV_CASES, "buchungen.csv", "buchungen", amount="betrag", date="belegdatum", row=2),
    Spec("zahlungsvorschlag", "bmd", _all(BMD / "zahlungsvorschlag"),
         _file("offene_posten", "offene_posten.csv", stichtag="30.11.2030", ausfuehrung="29.11.2030",
               lieferantenstamm="@lieferantenstamm.csv", **_PAYER),
         CSV_CASES, "offene_posten.csv", "offene_posten", amount="betrag", date="faellig"),
    Spec("mahnvorschlag", "bmd", _all(BMD / "mahnvorschlag"),
         _file("offene_posten", "offene_posten.csv", stichtag="15.07.2030", basiszinssatz="1,53"),
         CSV_CASES, "offene_posten.csv", "offene_posten", amount="betrag", date="faellig"),
    Spec("reisekosten_berechnen", "bmd", _all(BMD / "reisekosten"), _file("reisen", "reisen.csv"), CSV_CASES,
         "reisen.csv", "reisen", amount="km"),
    Spec("dokument_lesen", "dokumente", {"posten.csv": BMD / "mahnvorschlag" / "offene_posten.csv"},
         _file("datei", "posten.csv"), TEXT_CASES, "posten.csv", "datei"),
    Spec("dokument_lesen", "dokumente", {"saldenliste.xlsx": WORKBOOK}, _file("datei", "saldenliste.xlsx"),
         OFFICE_CASES, "saldenliste.xlsx", "datei", kind="office"),
    Spec("dokument_lesen", "dokumente", {"vertrag.docx": CONTRACT}, _file("datei", "vertrag.docx"), OFFICE_CASES,
         "vertrag.docx", "datei", kind="office"),
    Spec("erechnung_lesen", "dokumente", {"rechnung.xml": BMD / "erechnung" / "belege" / "hp-2026-1187.xml"},
         _file("datei", "rechnung.xml"), XML_CASES, "rechnung.xml", "datei", kind="xml"),
    Spec("abgrenzungen_berechnen", "abschluss", _all(CLOSING), _folder(**_CLOSE), CSV_CASES, "personal.csv",
         amount="brutto", date="eintritt"),
    Spec("abschluss_schreiben", "abschluss", _all(CLOSING), _written("abschluss", "abgrenzungen_berechnen", **_CLOSE),
         WRITER_CASES, kind="writer"),
)


# --- hostile inputs --------------------------------------------------------------------------------

def zip_bytes(parts: dict[str, bytes]) -> bytes:
    """A ZIP that is byte-identical on every system (fixed time, MS-DOS attributes)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.create_system = 0
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return buffer.getvalue()


DOCTYPE = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x "x">]><r>&x;</r>'


def _rows(content: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.lstrip("﻿")), delimiter=";"))


def _join(rows: list[list[str]], delimiter: str = ";") -> str:
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter, lineterminator="\n").writerows(rows)
    return buffer.getvalue()


def _set_cell(content: str, row: int, column: str, value: str) -> str:
    rows = _rows(content)
    rows[row][[cell.strip().lower() for cell in rows[0]].index(column)] = value
    return _join(rows)


def _with_text(rows: list[list[str]], row: int, suffix: str) -> str:
    """Row ``row`` with ``suffix`` added to its last cell."""
    changed = [list(r) for r in rows]
    changed[row][-1] += suffix
    return _join(changed)


def _csv_variant(case: str, content: str, spec: Spec) -> bytes | None:
    rows, row = _rows(content), spec.row
    variants = {
        "leer": lambda: b"",
        "nur_kopfzeile": lambda: _join(rows[:1]).encode("utf-8"),
        "cp1252": lambda: content.encode("cp1252"),
        "bom": lambda: b"\xef\xbb\xbf" + content.encode("utf-8"),
        "komma": lambda: _join(rows, ",").encode("utf-8"),
        "zu_viele_spalten": lambda: _join([*rows[:row], rows[row] + ["x", "y"], *rows[row + 1:]]).encode("utf-8"),
        # Excel ends exported rows with ';': empty trailing cells are no shifted column
        "zu_viele_spalten_leer": lambda: _join([*rows[:row], rows[row] + ["", ""], *rows[row + 1:]]).encode("utf-8"),
        "zu_wenige_spalten": lambda: _join([*rows[:row], rows[row][:2], *rows[row + 1:]]).encode("utf-8"),
        "riesenzelle": lambda: _with_text(rows, row, "x" * HUGE_CELL).encode("utf-8"),
        "nullbyte": lambda: _with_text(rows, row, "\x00").encode("utf-8"),
    }
    if case in variants:
        return variants[case]()
    column = spec.amount if case in AMOUNTS else spec.date if case in DATES else None
    if column is None:
        return None
    return _set_cell(content, row, column, (AMOUNTS.get(case) or DATES[case])[0]).encode("utf-8")


def _binary_variant(case: str, source: Path, spec: Spec) -> bytes | None:
    if spec.kind == "xml":
        text = source.read_bytes().decode("utf-8-sig")
        variants = {"leer": b"", "kein_xml": b"Das ist keine XML-Datei.\n", "doctype": DOCTYPE,
                    "cp1252": text.replace("</", "<!-- Größe -->\n</", 1).encode("cp1252", errors="replace"),
                    "bom": b"\xef\xbb\xbf" + text.encode("utf-8")}
        return variants.get(case)
    with zipfile.ZipFile(source) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    main = "word/document.xml" if "word/document.xml" in parts else "xl/workbook.xml"
    variants = {"leer": lambda: b"", "kein_zip": lambda: b"PK\x03\x04 kaputt",
                "zip_bombe": lambda: zip_bytes({**parts, main: b" " * BOMB_PART}),
                "doctype": lambda: zip_bytes({**parts, main: DOCTYPE})}
    return variants[case]() if case in variants else None


def _path_case(case: str, folder: Path, outside: Path, spec: Spec, arguments: dict) -> dict:
    target, key = folder / spec.target, spec.argument or "ordner"
    if case == "fehlt":
        target.unlink()
    elif case == "relativ":
        return {**arguments, key: f"../{spec.target if spec.argument else folder.name}"}
    elif case == "aussen" and spec.argument:
        shutil.copyfile(target, outside / spec.target)
        return {**arguments, key: str(outside / spec.target)}
    elif case == "aussen":
        shutil.copytree(folder, outside / "kopie")
        return {**arguments, key: str(outside / "kopie")}
    elif case == "zu_gross":
        with target.open("r+b") as handle:
            handle.truncate(TOO_BIG)
    elif case == "ausgabe_ordner_fehlt":
        return {**arguments, "ausgabe": str(folder / "gibt-es-nicht" / "abstimmung.md")}
    return arguments


def _place(case: str, folder: Path, outside: Path, spec: Spec) -> dict:
    """Put the hostile input in place; returns the arguments of the call."""
    arguments = spec.arguments(folder)
    if case == "gueltig":
        return arguments
    if case in PATHS or case == "ausgabe_ordner_fehlt":
        return _path_case(case, folder, outside, spec, arguments)
    target = folder / spec.target
    data = (_csv_variant(case, tabellen.read_text(target), spec) if spec.kind == "csv"
            else _binary_variant(case, target, spec))
    if data is None:
        raise unittest.SkipTest(f"{spec.tool}: {case} trifft auf {spec.target} nicht zu")
    target.write_bytes(data)
    return arguments


def _writer_arguments(case: str, good: dict, folder: Path, outside: Path) -> dict:
    variants = {
        "gueltig": {},
        "ordner_fehlt": {"ergebnisordner": str(Path(good["ergebnisordner"]).parent / "gibt-es-nicht")},
        "ordner_relativ": {"ergebnisordner": "../Analyse"},
        "ordner_aussen": {"ergebnisordner": str(outside)},
        "kein_ergebnisordner": {"ergebnisordner": str(folder)},
        "text_leer": {"text": "   "},
        "text_zu_lang": {"text": "x" * 70_000},
        "text_keine_zeichenkette": {"text": ["Liste"]},
        "text_feindlich": {"text": "1.234,56 und (1.234,56) und 1234.56 am 31.02.2030 \x00 ../x"},
    }
    return {**good, **variants[case]}


def _string_arguments(case: str, spec: Spec) -> dict:
    values = {"gueltig": "AT61 1904 3002 3457 3201", "leer": "", "zu_lang": "AT" + "1" * 200,
              "keine_zeichenkette": 1234, "umlaute": "ÄÖ12 ÜÜÜÜ", "steuerzeichen": "AT61\x00 1904\n3002"}
    return {spec.argument: values[case]}


def _normalized(value, root: str):
    """Strings without the temporary folder and the time stamp of result folders."""
    if isinstance(value, str):
        return re.sub(r"\d{8}-\d{6}", "<zeit>", value.replace(root, "<root>"))
    if isinstance(value, dict):
        return {k: _normalized(v, root) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalized(v, root) for v in value]
    return value


def run_case(spec: Spec, case: str, cell: tuple[str, str] | None = None) -> dict:
    """The result of one hostile input in a fresh folder; ``cell`` = (column, value) changes one cell first."""
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
        root, outside = Path(tmp).resolve(), Path(other).resolve()
        folder = root / "Mandant"
        folder.mkdir()
        for name, source in spec.files.items():
            shutil.copyfile(source, folder / name)
        if cell is not None:
            target = folder / spec.target
            target.write_text(_set_cell(tabellen.read_text(target), spec.row, *cell), encoding="utf-8")
        with patch.dict(os.environ, {"AGENTKIT_ROOT": str(root)}):
            if spec.kind == "writer":
                arguments = _writer_arguments(case, spec.arguments(folder), folder, outside)
            elif spec.kind == "string":
                arguments = _string_arguments(case, spec)
            else:
                arguments = _place(case, folder, outside, spec)
            result = _run(spec.server, spec.tool, arguments)
        return _normalized(result, str(root))


# --- expectations ----------------------------------------------------------------------------------

def _text(result: dict) -> str:
    return result["content"][0]["text"]


def _error_problem(text: str) -> str | None:
    if not text.startswith("Fehler: ") or NOT_GERMAN.search(text) or not GERMAN.search(text):
        return f"keine deutsche Fehlermeldung: {text[:300]!r}"
    return None


def _cell_problem(spec: Spec, case: str, result: dict) -> str | None:
    raw, plain = AMOUNTS.get(case) or DATES[case]
    if raw in json.dumps(result["structuredContent"], ensure_ascii=False):
        return None  # named as a problem of its row
    if plain is None:
        return f"{raw!r} weder abgelehnt noch als Problem genannt"
    reference = run_case(spec, "gueltig", cell=(spec.amount if case in AMOUNTS else spec.date, plain))
    if reference["structuredContent"] != result["structuredContent"]:
        return f"{raw!r} anders gelesen als {plain!r}"
    return None


def problem(spec: Spec, case: str, result: dict) -> str | None:
    """Why the result breaks the contract, or None."""
    if (case == "zu_viele_spalten" and spec.tool != "dokument_lesen"
            and f"Zeile {spec.row + 1} hat {EXTRA_CELLS}" not in _text(result)):
        return "Zeile mit überzähligen Zellen stillschweigend übernommen"
    if result["isError"]:
        return _error_problem(_text(result))
    if case in MUST_FAIL:
        return "ohne Fehler angenommen"
    if case == "leer" and not EMPTY_NOTE.search(_text(result)):
        return "leere Datei ohne Hinweis angenommen"
    if case == "komma" and "Komma" in _text(result):
        return None  # listed as a problem of the file
    if case in SAME_AS_VALID:
        reference = run_case(spec, "gueltig")["structuredContent"]
        actual = dict(result["structuredContent"])
        if spec.tool == "eingang_pruefen":
            # Byte-level evidence must differ, the assessment must be identical.
            if reference.pop("eingabe_sha256") == actual.pop("eingabe_sha256"):
                return "Geänderte Dateibytes nicht erkannt"
        if reference != actual:
            return "Ergebnis hängt von Zeichenkodierung oder Trennzeichen ab"
    if case == "zu_wenige_spalten" and f"Zeile {spec.row + 1}" not in _text(result):
        return "unvollständige Zeile stillschweigend übergangen"
    if case in AMOUNTS or case in DATES:
        return _cell_problem(spec, case, result)
    return None


def outcome(result: dict) -> str:
    if result["isError"]:
        return _text(result).splitlines()[0][:120]
    data = result["structuredContent"]
    return " ".join(["Ergebnis"] + [f"{key}={data[key]}" for key in ("passed", "bestanden", "alles_ok") if key in data])


def matrix() -> list[str]:
    """Tool x input -> outcome, one line each; a contract break is marked with !!."""
    lines = []
    for spec in SPECS:
        for case in spec.cases:
            try:
                result = run_case(spec, case)
            except unittest.SkipTest:
                continue
            verdict = problem(spec, case, result)
            lines.append(f"{spec.tool} [{spec.target or spec.argument or 'text'}] x {case} -> {outcome(result)}"
                         + (f"  !! {verdict}" if verdict else ""))
    return lines


class FeindlicheEingabenTests(unittest.TestCase):
    def test_every_tool_has_hostile_cases(self):
        listed = {(name, tool["name"]) for name in mcp.SERVERS for tool in mcp.server(name).TOOLS}
        self.assertEqual(listed, {(spec.server, spec.tool) for spec in SPECS})

    def test_valid_inputs_give_results(self):
        for spec in SPECS:
            with self.subTest(tool=spec.tool, target=spec.target):
                result = run_case(spec, "gueltig")
                self.assertFalse(result["isError"], _text(result)[:300])

    def test_hostile_inputs(self):
        for spec in SPECS:
            for case in spec.cases:
                with self.subTest(tool=spec.tool, target=spec.target, case=case):
                    try:
                        result = run_case(spec, case)
                    except unittest.SkipTest:
                        continue
                    self.assertIsNone(problem(spec, case, result), _text(result)[:500])

    def test_matrix_lists_every_case(self):
        with patch.object(sys.modules[__name__], "SPECS", [s for s in SPECS if s.tool == "iban_pruefen"]):  # iban_pruefen: fast, no files
            lines = matrix()
        self.assertEqual(len(STRING_CASES), len(lines))
        self.assertTrue(all(" -> " in line and "!!" not in line for line in lines), lines)

    def test_zip_fixture_is_identical_everywhere(self):
        first = zip_bytes({"a.xml": b"<a/>"})
        self.assertEqual(first, zip_bytes({"a.xml": b"<a/>"}))
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            info = archive.infolist()[0]
        self.assertEqual((FIXED_TIME, 0), (info.date_time, info.create_system))


def _module(error: Exception):
    def call(name, arguments):
        raise error
    spec = {"name": "x", "inputSchema": {"required": [], "properties": {}}}
    return type("Werkzeuge", (), {"TOOLS": [spec], "call": staticmethod(call)})


class BehebungenTests(unittest.TestCase):
    """One regression test per fix the matrix found."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))

    def test_os_error_is_a_german_sentence(self):
        result = mcp.call_tool(_module(FileNotFoundError(2, "No such file or directory", "C:/x/a.md")), "x", {})
        self.assertTrue(result["isError"])
        self.assertIn("C:/x/a.md ist nicht zugänglich (FileNotFoundError)", _text(result))
        self.assertIsNone(_error_problem(_text(result)))

    def test_unexpected_exception_keeps_the_server_running(self):
        message = {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "x", "arguments": {}}}
        with patch("sys.stderr", io.StringIO()) as log:
            reply = mcp.handle(_module(KeyError("spalte")), "test", message)
        self.assertTrue(reply["result"]["isError"])
        self.assertIn("Interner Fehler im Werkzeug x (KeyError)", _text(reply["result"]))
        self.assertIn("Traceback", log.getvalue())

    def test_table_files_have_a_size_limit(self):
        source = self.folder / "zahlen.csv"
        source.write_text("position;vorjahr;aktuell\n", encoding="utf-8")
        with patch.object(tabellen, "MAX_TABLE_BYTES", 10), self.assertRaisesRegex(mcp.Fehler, "größer als"):
            tabellen.read_text(source)

    def test_comma_file_and_broken_csv_are_named(self):
        with self.assertRaisesRegex(mcp.Fehler, "^bank.csv ist mit Komma getrennt, erwartet wird Semikolon"):
            tabellen.csv_rows("konto,datum\nA,1\n", name="bank.csv")
        self.assertEqual((["a", "b"], [(2, ["1", "2"])]), tabellen.csv_rows("a,b\n1,2\n", ","))
        with self.assertRaisesRegex(mcp.Fehler, "keine lesbare CSV-Datei"):
            tabellen.csv_rows("a;b\n" + "x" * HUGE_CELL + ";1\n")

    def test_empty_table_says_so(self):
        self.assertEqual(([], ["x.csv: Datei ist leer (Kopfzeile a;b)"]),
                         tabellen.read_table("x.csv", "\ufeff ", ("a", "b")))
        with self.assertRaisesRegex(ValueError, "Datei ist leer"):
            uva.compute("", uva.parse_period("03.2026"), bmd._default_rules())
        with self.assertRaisesRegex(mcp.Fehler, "offene Posten: Datei ist leer"):
            mahnung.offene_posten("offene_posten.csv", "")

    def test_missing_file_and_wrong_suffix_differ(self):
        (self.folder / "a.txt").write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(mcp.Fehler, "^Keine CSV-Datei gefunden: .*vorhandenen Datei"):
            tabellen.datei({"datei": str(self.folder / "fehlt.csv")}, "datei", ".csv", 100)
        with self.assertRaisesRegex(mcp.Fehler, "^Keine CSV-Datei: "):
            tabellen.datei({"datei": str(self.folder / "a.txt")}, "datei", ".csv", 100)

    def test_import_check_lists_a_comma_file_as_problem(self):
        problems = bmd.check_import("satzart,konto\n0,2000\n")["problems"]
        self.assertEqual(1, len(problems))
        self.assertIn("mit Komma getrennt", problems[0])

    def test_figures_name_comma_and_broken_files(self):
        self.assertIn("mit Komma getrennt", kennzahlen.read_figures("position,vorjahr,aktuell\n")[1][0])
        problems = kennzahlen.read_figures("position;vorjahr;aktuell\numsatz;" + "1" * HUGE_CELL + "\n")[1]
        self.assertEqual(["Datei " + kennzahlen.BROKEN_CSV], problems)

    def test_xml_errors_name_line_and_column_in_german(self):
        with self.assertRaisesRegex(camt.CamtError, r"^Kein gültiges XML \(Zeile 1, Spalte 0\); den Kontoauszug"):
            camt.parse_camt_xml(b"kein xml")
        with self.assertRaisesRegex(mcp.Fehler, r"^r\.xml ist kein gültiges XML \(Zeile 1, Spalte 8\); die Orig"):
            erechnung.parse_xml(b"<a><b></a>", "r.xml")
        with self.assertRaisesRegex(mcp.Fehler, r"^r\.xml ist leer; die Originaldatei"):
            erechnung.parse_xml(b" \n", "r.xml")
        with patch.object(erechnung_xml, "MAX_XML_BYTES", 2), self.assertRaisesRegex(mcp.Fehler, "größer als"):
            erechnung.parse_xml(b"    ", "r.xml")  # size first: no copy of a huge file just to strip it
        with self.assertRaisesRegex(mcp.Fehler, r"^x\.xlsx: a\.xml ist kein gültiges XML \(Zeile 1, Spalte 8\); "):
            dokumente._parse(b"<a><b></a>", "x.xlsx: a.xml")

    def test_empty_text_file_gets_a_note(self):
        source = self.folder / "leer.csv"
        source.write_text("\n \n", encoding="utf-8")
        self.assertEqual(["Die Datei ist leer oder enthält nur Leerzeilen."],
                         dokumente._read_text(source)["hinweise"])


if __name__ == "__main__":
    print("\n".join(matrix()))
