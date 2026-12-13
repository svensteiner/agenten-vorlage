"""Financial ratios from a balance sheet and income statement, computed without a model.

Input is ``zahlen.csv`` with the columns ``position;vorjahr;aktuell``, German number format
(``1.350.000,00``), expenses as positive amounts. The prior-year column may be left empty
for a first analysis. The ratios include the Austrian URG test for a presumed need of
reorganisation (equity ratio below 8 % and notional debt repayment period above 15 years).
``memo_check`` compares the numbers of a memo against these values.
"""
from __future__ import annotations

import csv
import io
import re
from decimal import ROUND_HALF_UP, Decimal

YEARS = ("vorjahr", "aktuell")
REQUIRED = ("umsatz", "materialaufwand", "personalaufwand", "abschreibungen", "sonstiger_aufwand",
            "anlagevermoegen", "liquide_mittel", "eigenkapital")
OPTIONAL = ("sonstige_ertraege", "zinsertraege", "zinsaufwand", "steuern", "vorraete", "forderungen",
            "sonstiges_umlaufvermoegen", "aktive_rechnungsabgrenzung", "rueckstellungen",
            "bankverbindlichkeiten", "lieferverbindlichkeiten", "sonstige_verbindlichkeiten",
            "passive_rechnungsabgrenzung")
AKTIVA = ("anlagevermoegen", "vorraete", "forderungen", "sonstiges_umlaufvermoegen", "liquide_mittel",
          "aktive_rechnungsabgrenzung")
FREMDKAPITAL = ("rueckstellungen", "bankverbindlichkeiten", "lieferverbindlichkeiten",
                "sonstige_verbindlichkeiten")
URG_EQUITY_RATIO = Decimal(8)
URG_REPAYMENT_YEARS = Decimal(15)
BALANCE_TOLERANCE = Decimal(1)
# (key, label, kind) in report order; kind decides formatting and how the memo check compares.
RATIOS = (
    ("betriebsleistung", "Betriebsleistung", "eur"),
    ("ebitda", "EBITDA", "eur"),
    ("ebit", "EBIT (Betriebsergebnis)", "eur"),
    ("egt", "Ergebnis vor Steuern", "eur"),
    ("jahresergebnis", "Jahresergebnis", "eur"),
    ("ebitda_marge", "EBITDA-Marge", "pct"),
    ("ebit_marge", "EBIT-Marge", "pct"),
    ("umsatzrendite", "Umsatzrendite (Jahresergebnis/Umsatz)", "pct"),
    ("materialquote", "Materialquote", "pct"),
    ("personalquote", "Personalquote", "pct"),
    ("bilanzsumme", "Bilanzsumme", "eur"),
    ("eigenkapitalquote", "Eigenkapitalquote", "pct"),
    ("fremdkapital", "Fremdkapital", "eur"),
    ("nettoverschuldung", "Nettoverschuldung (Bank minus liquide Mittel)", "eur"),
    ("working_capital", "Working Capital (Vorräte + Forderungen - Lieferverbindlichkeiten)", "eur"),
    ("mittelueberschuss", "Mittelüberschuss (Jahresergebnis + Abschreibungen, vereinfacht)", "eur"),
    ("schuldentilgungsdauer", "Fiktive Schuldentilgungsdauer", "years"),
)
_GERMAN = re.compile(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$|^-?\d+(,\d+)?$")


COMMA_SEPARATED = ("mit Komma getrennt, erwartet wird Semikolon: in Excel „Speichern unter“ "
                   "→ „CSV (Trennzeichen-getrennt)“ wählen")
BROKEN_CSV = ("ist keine lesbare CSV-Datei (Zelle zu lang oder Anführungszeichen nicht geschlossen); "
              "in Excel öffnen und neu als CSV speichern")


EXTRA_CELLS = "hat mehr Spalten als die Kopfzeile – ist ein Semikolon im Text oder eine Spalte verschoben?"


def extra_cells(values: list[str], width: int) -> bool:
    """True when a row has non-empty cells beyond the ``width`` header columns. Empty trailing cells
    pass: Excel ends exported rows with a ';'."""
    return any(value.strip() for value in values[width:])


def comma_separated(content: str) -> bool:
    """True when the first non-blank line has commas but no semicolon: Excel with English settings."""
    first = next((line for line in content.lstrip("﻿").splitlines() if line.strip()), "")
    return ";" not in first and "," in first


def semicolon_rows(content: str) -> list[list[str]]:
    """All rows of a semicolon CSV; a broken file raises ValueError with a German message."""
    try:
        return list(csv.reader(io.StringIO(content.lstrip("﻿"), newline=""), delimiter=";", strict=True))
    except csv.Error as exc:
        raise ValueError(BROKEN_CSV) from exc


def decode_text(data: bytes) -> str:
    """UTF-8 (with or without BOM), else cp1252 as Excel's "CSV (Trennzeichen-getrennt)" writes."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse_amount(raw: str) -> Decimal:
    """German amount: ``1.350.000,50``, ``1350000`` or ``-5.000``; a lone dot decimal is refused."""
    value = raw.strip().replace(" ", "")
    if not _GERMAN.match(value):
        raise ValueError(f"'{raw}' ist kein Betrag wie 1.350.000,00 (Dezimalkomma)")
    return Decimal(value.replace(".", "").replace(",", "."))


def read_figures(text: str) -> tuple[dict[str, dict[str, Decimal]], list[str]]:
    """``({year: {position: amount}}, problems)``; years without any value are left out."""
    if comma_separated(text):
        return {}, [f"Datei ist {COMMA_SEPARATED}"]
    try:
        rows = semicolon_rows(text)
    except ValueError as exc:
        return {}, [f"Datei {exc}"]
    if not rows or [c.strip().lower() for c in rows[0][:3]] != ["position", *YEARS]:
        return {}, ["Kopfzeile muss 'position;vorjahr;aktuell' sein"]
    known, problems = set(REQUIRED) | set(OPTIONAL), []
    figures: dict[str, dict[str, Decimal]] = {year: {} for year in YEARS}
    seen: set[str] = set()
    for line_no, values in enumerate(rows[1:], start=2):
        if not any(v.strip() for v in values):
            continue
        if extra_cells(values, len(rows[0])):
            problems.append(f"Zeile {line_no} {EXTRA_CELLS}")
            continue
        name = values[0].strip().lower()
        if name not in known:
            problems.append(f"Zeile {line_no}: unbekannte Position '{values[0].strip()}'")
            continue
        if name in seen:
            problems.append(f"Zeile {line_no}: Position {name} doppelt")
            continue
        seen.add(name)
        for index, year in enumerate(YEARS, start=1):
            raw = values[index].strip() if index < len(values) else ""
            if not raw:
                continue
            try:
                figures[year][name] = parse_amount(raw)
            except ValueError as exc:
                problems.append(f"Zeile {line_no}, {year}: {exc}")
    figures = {year: values for year, values in figures.items() if values}
    if "aktuell" not in figures:
        problems.append("Spalte aktuell ist leer")
    for year, values in figures.items():
        missing = [name for name in REQUIRED if name not in values]
        if missing:
            problems.append(f"{year}: Pflichtposition fehlt: {', '.join(missing)}")
    return figures, problems


def _ratio(part: Decimal, whole: Decimal) -> Decimal | None:
    return part / whole * 100 if whole else None


def _change(before: Decimal, now: Decimal, *, ratio: bool = False) -> dict[str, Decimal | None]:
    """Absolute change, plus a percentage only where it reads sensibly: never for a ratio
    (that changes in percentage points) and never across a loss or from zero."""
    meaningful = not ratio and before > 0 and now >= 0
    return {"absolut": now - before, "prozent": _ratio(now - before, before) if meaningful else None}


def year_ratios(f: dict[str, Decimal]) -> tuple[dict[str, Decimal | None], list[str]]:
    """Ratios of one year plus input problems such as a balance that does not add up."""
    g = {name: f.get(name, Decimal(0)) for name in (*REQUIRED, *OPTIONAL)}
    betriebsleistung = g["umsatz"] + g["sonstige_ertraege"]
    ebitda = betriebsleistung - g["materialaufwand"] - g["personalaufwand"] - g["sonstiger_aufwand"]
    ebit = ebitda - g["abschreibungen"]
    egt = ebit + g["zinsertraege"] - g["zinsaufwand"]
    jahresergebnis = egt - g["steuern"]
    aktiva = sum((g[name] for name in AKTIVA), Decimal(0))
    fremdkapital = sum((g[name] for name in FREMDKAPITAL), Decimal(0))
    passiva = g["eigenkapital"] + fremdkapital + g["passive_rechnungsabgrenzung"]
    problems = []
    if abs(aktiva - passiva) > BALANCE_TOLERANCE:
        problems.append(f"Bilanz geht nicht auf: Aktiva {format_eur(aktiva)} EUR, Passiva {format_eur(passiva)} EUR")
    mittelueberschuss = jahresergebnis + g["abschreibungen"]
    net_debt = fremdkapital - g["liquide_mittel"]
    values: dict[str, Decimal | None] = {
        "betriebsleistung": betriebsleistung, "ebitda": ebitda, "ebit": ebit, "egt": egt,
        "jahresergebnis": jahresergebnis,
        "ebitda_marge": _ratio(ebitda, g["umsatz"]), "ebit_marge": _ratio(ebit, g["umsatz"]),
        "umsatzrendite": _ratio(jahresergebnis, g["umsatz"]),
        "materialquote": _ratio(g["materialaufwand"], betriebsleistung),
        "personalquote": _ratio(g["personalaufwand"], betriebsleistung),
        "bilanzsumme": aktiva, "eigenkapitalquote": _ratio(g["eigenkapital"], aktiva),
        "fremdkapital": fremdkapital,
        "nettoverschuldung": g["bankverbindlichkeiten"] - g["liquide_mittel"],
        "working_capital": g["vorraete"] + g["forderungen"] - g["lieferverbindlichkeiten"],
        "mittelueberschuss": mittelueberschuss,
        # No net debt: nothing to repay. A non-positive cash surplus never repays: no finite period.
        "schuldentilgungsdauer": (Decimal(0) if net_debt <= 0 else
                                  net_debt / mittelueberschuss if mittelueberschuss > 0 else None),
    }
    return values, problems


def urg_test(values: dict[str, Decimal | None]) -> dict:
    """§ 22 Abs 1 Z 1 URG: both thresholds crossed means a presumed need of reorganisation."""
    quote, years = values["eigenkapitalquote"], values["schuldentilgungsdauer"]
    low_equity = quote is not None and quote < URG_EQUITY_RATIO
    long_repayment = years is None or years > URG_REPAYMENT_YEARS
    return {"eigenmittelquote_unter_8": low_equity, "tilgungsdauer_ueber_15": long_repayment,
            "reorganisationsbedarf_vermutet": low_equity and long_repayment}


def analyse(text: str) -> dict:
    """Everything the memo may rely on: inputs, ratios per year, changes and the URG test."""
    figures, problems = read_figures(text)
    if problems:
        return {"problems": problems}
    ratios = {}
    for year, values in figures.items():
        ratios[year], year_problems = year_ratios(values)
        problems += [f"{year}: {p}" for p in year_problems]
    changes = {}
    if "vorjahr" in ratios:
        for key in ("betriebsleistung", "ebitda", "ebit", "jahresergebnis", "eigenkapitalquote"):
            before, now = ratios["vorjahr"][key], ratios["aktuell"][key]
            if before is not None and now is not None:
                changes[key] = _change(before, now, ratio=key == "eigenkapitalquote")
        changes["umsatz"] = _change(figures["vorjahr"]["umsatz"], figures["aktuell"]["umsatz"])
    return {"problems": problems, "zahlen": figures, "kennzahlen": ratios, "veraenderung": changes,
            "urg": urg_test(ratios["aktuell"])}


def round_to(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)  # kaufmaennisch, not half-even


def format_eur(value: Decimal) -> str:
    return f"{round_to(value, '1'):,}".replace(",", ".")


def format_one(value: Decimal) -> str:
    return str(round_to(value, "0.1")).replace(".", ",")


def _show(value: Decimal | None, kind: str) -> str:
    if value is None:
        return "nicht tilgbar (Mittelüberschuss ≤ 0)" if kind == "years" else "–"
    if kind == "pct":
        return f"{format_one(value)} %"
    if kind == "years":
        return f"{format_one(value)} Jahre"
    return f"{format_eur(value)} EUR"


def report(result: dict, unternehmen: str, jahr: str) -> str:
    """Markdown table the analyst works from and the reader can check by hand."""
    years = [y for y in YEARS if y in result["kennzahlen"]]
    lines = [f"# Kennzahlen {unternehmen}, Geschäftsjahr {jahr}", "",
             "Berechnet vom Programm aus zahlen.csv, nicht von der KI.", "",
             "| Kennzahl | " + " | ".join("Vorjahr" if y == "vorjahr" else "Aktuell" for y in years) + " |",
             "|---|" + "---:|" * len(years)]
    for key, label, kind in RATIOS:
        lines.append(f"| {label} | " + " | ".join(_show(result["kennzahlen"][y][key], kind) for y in years) + " |")
    if result["veraenderung"]:
        lines += ["", "## Veränderung zum Vorjahr", "", "| Größe | absolut | in % |", "|---|---:|---:|"]
        labels = {key: label for key, label, _ in RATIOS}
        for key, change in result["veraenderung"].items():
            absolute = (f"{format_one(change['absolut'])} Prozentpunkte" if key == "eigenkapitalquote"
                        else f"{format_eur(change['absolut'])} EUR")
            lines.append(f"| {labels.get(key, key.capitalize())} | {absolute} | {_show(change['prozent'], 'pct')} |")
        if any(change["prozent"] is None for change in result["veraenderung"].values()):
            lines += ["", "– = nicht aussagekräftig (Quote: nur Prozentpunkte; Vorjahr ≤ 0 oder Wechsel in den Verlust)."]
    urg = result["urg"]
    repayment = ("ja (nicht tilgbar)" if result["kennzahlen"]["aktuell"]["schuldentilgungsdauer"] is None
                 else "ja" if urg["tilgungsdauer_ueber_15"] else "nein")
    verdict = ("Vermutung eines Reorganisationsbedarfs nach § 22 Abs 1 Z 1 URG: beide Schwellen überschritten."
               if urg["reorganisationsbedarf_vermutet"] else
               "Keine Vermutung eines Reorganisationsbedarfs nach § 22 Abs 1 Z 1 URG.")
    lines += ["", "## URG-Prüfung (aktuelles Jahr)", "",
              f"- Eigenmittelquote unter 8 %: {'ja' if urg['eigenmittelquote_unter_8'] else 'nein'}",
              f"- Fiktive Schuldentilgungsdauer über 15 Jahre: {repayment}",
              f"- {verdict}",
              "- Vereinfacht: Mittelüberschuss ohne Veränderung langfristiger Rückstellungen; "
              "Gesamtkapital = Bilanzsumme. Vor einer Aussage gegenüber Dritten mit dem Abschluss abgleichen."]
    return "\n".join(lines) + "\n"

