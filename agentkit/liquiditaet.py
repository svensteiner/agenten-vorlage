"""13-week liquidity forecast computed without a model, plus a number check of the written text.

The client folder holds semicolon CSV files in German number format (``1.350,00``) with
dates as ``TT.MM.JJJJ`` or ``JJJJ-MM-TT``:

- ``bank.csv`` ``konto;datum;kontostand;rahmen``: opening balance per account on one date;
  ``rahmen`` is an agreed, unused overdraft line (optional). Without this file there is no
  opening balance and the forecast shows the change only; a balance is never assumed.
- ``offene_posten.csv`` ``art;partner;betrag;faellig`` with ``art`` debitor or kreditor.
- ``zahlungshistorie.csv`` ``partner;rechnungsdatum;faellig;bezahlt`` (optional): paid
  invoices per customer; they shift each receivable by the customer's mean delay and set the band.
- ``fixkosten.csv`` ``bezeichnung;gruppe;betrag;rhythmus;erster_termin`` (optional), rhythm
  woechentlich, monatlich, quartalsweise, jaehrlich or einmalig.
- ``termine.csv`` ``datum;bezeichnung;gruppe;betrag`` (optional): tax and special payments
  such as VAT, payroll taxes or the 13th/14th salary. Their dates come from the skill's
  template or the client, never from this code.

Cash moves on the payment date, not the invoice date. The band follows the payment-timing
method of anthropics/knowledge-work-plugins ``cash-flow-snapshot`` (Apache-2.0): weighted
standard deviation of the payment lag over the mean lag, capped at 50 %, 30 % for customers
with fewer than three payments.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import statistics
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from . import kennzahlen, memo_check
from .mcp import Fehler, path, text

BANK, POSTEN, HISTORIE, FIXKOSTEN, TERMINE = ("bank.csv", "offene_posten.csv", "zahlungshistorie.csv",
                                             "fixkosten.csv", "termine.csv")
INPUTS = (BANK, POSTEN, HISTORIE, FIXKOSTEN, TERMINE)
RESULTS = "Liquiditaet"
TABLE = "vorschau_tabelle.md"
DATA = "ergebnis.json"
TEXT = "liquiditaetsvorschau.md"
WEEKS = 13
MAX_RISKS = 5
MIN_PAYMENTS = 3
HISTORY_DEPTH = 12
THIN_BAND = Decimal(30)
BAND_CAP = Decimal(50)
MAX_TEXT_CHARS = 60_000
CUSTOMERS, SUPPLIERS = "Kunden", "Lieferanten"
NO_OPENING = "kein Anfangsbestand – nur Veränderung"
RHYTHMS = {"woechentlich": 0, "monatlich": 1, "quartalsweise": 3, "jaehrlich": 12, "einmalig": None}
INTERNAL = ("liquiditaet_berechnen", "vorschau_schreiben", "mcp__", "ergebnis.json")
FIRST_YEAR, LAST_YEAR = 1900, 2100
# Values the text may cite besides the forecast: URG thresholds, the 60 days of § 69 IO, the horizon
# in days and the band rules the tool's own notes quote (±30 %, ±50 %).
CONTEXT_VALUES = ((kennzahlen.URG_EQUITY_RATIO, "pct"), (kennzahlen.URG_REPAYMENT_YEARS, "years"),
                  (Decimal(60), "any"), (Decimal(7 * WEEKS), "any"), (THIN_BAND, "pct"), (BAND_CAP, "pct"))
_SHORT_DATE = re.compile(r"(?<![\d.])\d{1,2}\.\d{1,2}\.(?!\d)")
_CALENDAR_WEEK = re.compile(r"\bKW\s?\d{1,2}\b")
_ORDINAL = re.compile(r"(?<![\d.,])\d{1,2}\.(?=\s+[A-Za-zÄÖÜäöü])")
_NEGATIVE_CUE = re.compile(r"Unterdeckung|Engpass|überzogen|fehl|Lücke|im Minus|unter null|abfließ|Abfluss")

TOOLS = [
    {"name": "liquiditaet_berechnen",
     "description": "Liest bank.csv, offene_posten.csv und, falls vorhanden, zahlungshistorie.csv, fixkosten.csv "
                    "und termine.csv aus dem Mandantenordner, rechnet die 13-Wochen-Liquiditätsvorschau mit Band, "
                    "tiefstem Stand und Risiken und legt einen neuen Ergebnisordner an. Immer zuerst aufrufen.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["ordner", "unternehmen"],
                     "properties": {"ordner": {"type": "string", "description": "Mandantenordner, vollständiger Pfad"},
                                    "unternehmen": {"type": "string"},
                                    "stichtag": {"type": "string",
                                                 "description": "Beginn der Woche 1 als TT.MM.JJJJ; ohne Angabe "
                                                                "das Datum aus bank.csv"}}}},
    {"name": "vorschau_schreiben",
     "description": "Schreibt liquiditaetsvorschau.md in den Ergebnisordner und prüft jede Zahl gegen das "
                    "Rechenergebnis. Liefert bestanden=false mit den unbelegten Zahlen; dann korrigieren und "
                    "den ganzen Text erneut schreiben.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["ergebnisordner", "text"],
                     "properties": {"ergebnisordner": {"type": "string"},
                                    "text": {"type": "string", "description": "Vollständige Vorschau in Markdown"}}}},
]


# --- reading -----------------------------------------------------------------------------------

def parse_date(raw: str) -> date:
    value = raw.strip()
    for pattern in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            day = datetime.strptime(value, pattern).date()
        except ValueError:
            continue
        if not FIRST_YEAR <= day.year <= LAST_YEAR:
            raise ValueError(f"'{raw}' liegt nicht zwischen {FIRST_YEAR} und {LAST_YEAR}")
        return day
    raise ValueError(f"'{raw}' ist kein Datum wie 15.12.2026")


def read_table(name: str, content: str, required: tuple[str, ...],
               optional: tuple[str, ...] = ()) -> tuple[list[dict], list[str]]:
    """Rows as dicts of stripped strings; every problem names the file and line."""
    rows = list(csv.reader(io.StringIO(content.lstrip("﻿")), delimiter=";"))
    header = [cell.strip().lower() for cell in rows[0]] if rows else []
    missing = [column for column in required if column not in header]
    if missing:
        return [], [f"{name}: Spalte fehlt: {', '.join(missing)} (Kopfzeile {';'.join(required + optional)})"]
    records = []
    for line_no, values in enumerate(rows[1:], start=2):
        if any(v.strip() for v in values):
            record = {column: (values[i].strip() if i < len(values) else "") for i, column in enumerate(header)}
            records.append({**record, "_zeile": f"{name} Zeile {line_no}"})
    return records, []


def _field(record: dict, column: str, parse, problems: list[str], *, optional: bool = False):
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


def _load(folder: Path, name: str, required: tuple[str, ...], optional: tuple[str, ...], problems: list[str]):
    source = folder / name
    if not source.is_file():
        return None
    rows, header_problems = read_table(name, kennzahlen.decode_text(source.read_bytes()), required, optional)
    problems += header_problems
    return None if header_problems else rows


def read_bank(rows: list[dict] | None, problems: list[str]) -> dict | None:
    if rows is None:
        return None
    if not rows:
        problems.append(f"{BANK}: keine Kontozeile")
        return None
    dates, balance, line = set(), Decimal(0), Decimal(0)
    for row in rows:
        dates.add(_field(row, "datum", parse_date, problems))
        balance += _field(row, "kontostand", kennzahlen.parse_amount, problems) or 0
        line += _field(row, "rahmen", kennzahlen.parse_amount, problems, optional=True) or 0
    dates.discard(None)
    if len(dates) > 1:
        problems.append(f"{BANK}: alle Konten zum selben Datum angeben")
    return {"datum": min(dates) if dates else None, "kontostand": balance, "rahmen": line}


def _records(rows: list[dict] | None, spec: dict, problems: list[str]) -> list[dict]:
    """Parse every row by ``spec`` ({column: parser}); rows with problems are dropped."""
    parsed = []
    for row in rows or []:
        before = len(problems)
        item = {column: _field(row, column, parse, problems) for column, parse in spec.items()}
        if len(problems) == before:
            parsed.append({**item, "_zeile": row["_zeile"]})
    return parsed


def _kind(raw: str) -> str:
    value = raw.lower()
    if value not in ("debitor", "kreditor"):
        raise ValueError(f"'{raw}' ist weder debitor noch kreditor")
    return value


def _rhythm(raw: str) -> str:
    if raw.lower() not in RHYTHMS:
        raise ValueError(f"'{raw}' ist kein Rhythmus ({', '.join(RHYTHMS)})")
    return raw.lower()


def _positive(raw: str) -> Decimal:
    value = kennzahlen.parse_amount(raw)
    if value <= 0:
        raise ValueError(f"'{raw}' muss größer als null sein")
    return value


def read_inputs(folder: Path) -> dict:
    """Every input file parsed, or an error listing all problems."""
    if not (folder / POSTEN).is_file():
        raise Fehler(f"{POSTEN} fehlt in {folder} (Spalten art;partner;betrag;faellig).")
    problems: list[str] = []
    bank = read_bank(_load(folder, BANK, ("konto", "datum", "kontostand"), ("rahmen",), problems), problems)
    loaded = {name: _load(folder, name, cols, (), problems) for name, cols in (
        (POSTEN, ("art", "partner", "betrag", "faellig")),
        (HISTORIE, ("partner", "rechnungsdatum", "faellig", "bezahlt")),
        (FIXKOSTEN, ("bezeichnung", "gruppe", "betrag", "rhythmus", "erster_termin")),
        (TERMINE, ("datum", "bezeichnung", "gruppe", "betrag")))}
    data = {
        "bank": bank,
        "posten": _records(loaded[POSTEN], {"art": _kind, "partner": str, "betrag": _positive,
                                             "faellig": parse_date}, problems),
        "historie": _records(loaded[HISTORIE], {"partner": str, "rechnungsdatum": parse_date,
                                                 "faellig": parse_date, "bezahlt": parse_date}, problems),
        "fixkosten": _records(loaded[FIXKOSTEN], {"bezeichnung": str, "gruppe": str, "betrag": _positive,
                                                   "rhythmus": _rhythm, "erster_termin": parse_date}, problems),
        "termine": _records(loaded[TERMINE], {"datum": parse_date, "bezeichnung": str, "gruppe": str,
                                               "betrag": _positive}, problems),
    }
    if problems:
        raise Fehler("Eingabedateien prüfen:\n- " + "\n- ".join(problems))
    return data


# --- payment timing ----------------------------------------------------------------------------

def payment_profiles(history: list[dict]) -> tuple[dict[str, dict], Decimal]:
    """Per customer: mean delay after due date, mean lag after invoice, its deviation and count.
    Also the mean delay of all payments, used for customers with too few of their own."""
    by_partner: dict[str, list[dict]] = {}
    for row in sorted(history, key=lambda r: r["bezahlt"]):
        by_partner.setdefault(row["partner"], []).append(row)
    profiles = {}
    for partner, rows in by_partner.items():
        recent = rows[-HISTORY_DEPTH:]
        lags = [Decimal((r["bezahlt"] - r["rechnungsdatum"]).days) for r in recent]
        delays = [Decimal((r["bezahlt"] - r["faellig"]).days) for r in recent]
        profiles[partner] = {"zahlungen": len(recent), "verzug_tage": statistics.mean(delays),
                             "dauer_tage": statistics.mean(lags), "streuung_tage": statistics.pstdev(lags)}
    all_delays = [Decimal((r["bezahlt"] - r["faellig"]).days) for r in history]
    return profiles, statistics.mean(all_delays) if all_delays else Decimal(0)


def _band_share(profile: dict | None) -> Decimal:
    if profile is None or profile["zahlungen"] < MIN_PAYMENTS:
        return THIN_BAND
    if profile["dauer_tage"] <= 0:
        return BAND_CAP
    return profile["streuung_tage"] / profile["dauer_tage"] * 100


def band(receivables: list[dict], profiles: dict[str, dict], warnings: list[str]) -> Decimal:
    """Band in percent, weighted by the receivables expected in the horizon, rounded to 0.1."""
    total = sum((r["betrag"] for r in receivables), Decimal(0))
    if not total:
        return Decimal(0)
    for partner in sorted({r["partner"] for r in receivables}):
        count = profiles.get(partner, {}).get("zahlungen", 0)
        if count < MIN_PAYMENTS:
            warnings.append(f"{partner}: {count} von mindestens {MIN_PAYMENTS} Zahlungen in der Historie; "
                            "Verzug wie der Durchschnitt aller Kunden, Band für diesen Kunden ±30 %.")
    weighted = sum((r["betrag"] * _band_share(profiles.get(r["partner"])) for r in receivables), Decimal(0)) / total
    if weighted > BAND_CAP:
        warnings.append("Zahlungseingänge streuen stark: Band auf ±50 % gedeckelt, Vorschau nur grob belastbar.")
        weighted = BAND_CAP
    return kennzahlen._round(weighted, "0.1")


# --- forecast ----------------------------------------------------------------------------------

def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day.day, last))


def occurrences(item: dict, end: date) -> list[date]:
    step, first = RHYTHMS[item["rhythmus"]], item["erster_termin"]
    if step is None:
        return [first] if first <= end else []
    dates, n = [], 0
    while (day := first + timedelta(weeks=n) if step == 0 else _add_months(first, step * n)) <= end:
        dates.append(day)
        n += 1
    return dates


def _week(start: date, day: date) -> int:
    """1-based week of ``day``; overdue payments fall into week 1."""
    return max(0, (day - start).days) // 7 + 1


def flows(data: dict, start: date, profiles: dict, mean_delay: Decimal) -> tuple[list[dict], list[dict]]:
    """Every payment with its expected date and week; also those beyond the horizon."""
    end = start + timedelta(days=7 * WEEKS - 1)
    payments = []
    for item in data["posten"]:
        profile = profiles.get(item["partner"])
        delay, usable = 0, profile is not None and profile["zahlungen"] >= MIN_PAYMENTS
        if item["art"] == "debitor":
            delay = int(kennzahlen._round(profile["verzug_tage"] if usable else mean_delay, "1"))
        payments.append({"richtung": "ein" if item["art"] == "debitor" else "aus",
                         "gruppe": CUSTOMERS if item["art"] == "debitor" else SUPPLIERS,
                         "bezeichnung": item["partner"], "partner": item["partner"], "betrag": item["betrag"],
                         "faellig": item["faellig"], "verzug_tage": delay, "eigene_historie": usable,
                         "datum": item["faellig"] + timedelta(days=delay)})
    for item in data["fixkosten"]:
        payments += [{"richtung": "aus", "gruppe": item["gruppe"], "bezeichnung": item["bezeichnung"],
                      "betrag": item["betrag"], "faellig": day, "verzug_tage": 0, "datum": day}
                     for day in occurrences(item, end) if day >= start]
    payments += [{"richtung": "aus", "gruppe": item["gruppe"], "bezeichnung": item["bezeichnung"],
                  "betrag": item["betrag"], "faellig": item["datum"], "verzug_tage": 0, "datum": item["datum"]}
                 for item in data["termine"] if item["datum"] >= start]
    inside = [{**p, "woche": _week(start, p["datum"])} for p in payments if p["datum"] <= end]
    return inside, [p for p in payments if p["datum"] > end]


def weeks(start: date, payments: list[dict], opening: Decimal, band_pct: Decimal) -> list[dict]:
    """Week rows rolled forward: each week's end is the next week's start."""
    rows, balance, received = [], opening, Decimal(0)
    for number in range(1, WEEKS + 1):
        groups: dict[str, dict[str, Decimal]] = {"ein": {}, "aus": {}}
        for p in (p for p in payments if p["woche"] == number):
            groups[p["richtung"]][p["gruppe"]] = groups[p["richtung"]].get(p["gruppe"], Decimal(0)) + p["betrag"]
        inflow, outflow = sum(groups["ein"].values(), Decimal(0)), sum(groups["aus"].values(), Decimal(0))
        received += groups["ein"].get(CUSTOMERS, Decimal(0))
        end = balance + inflow - outflow
        margin = received * band_pct / 100
        first = start + timedelta(days=7 * (number - 1))
        rows.append({"woche": number, "von": first, "bis": first + timedelta(days=6), "anfang": balance,
                     "einzahlungen": groups["ein"], "auszahlungen": groups["aus"], "summe_ein": inflow,
                     "summe_aus": outflow, "netto": inflow - outflow, "ende": end,
                     "unten": end - margin, "oben": end + margin})
        balance = end
    return rows


def _span(row: dict) -> str:
    return f"Woche {row['woche']} ({row['von']:%d.%m.}–{row['bis']:%d.%m.%Y})"


def _eur(value: Decimal) -> str:
    return f"{kennzahlen.format_eur(value)} EUR"


def _cash_risks(result: dict) -> list[dict]:
    """A shortfall at the lowest point, or one in the lower band; only with a known balance."""
    low, rahmen = result["tiefster_stand"], result["rahmen"]
    if result["anfangsbestand"] is None:
        return []
    week = result["wochen"][low["woche"] - 1]
    if low["ende"] + rahmen < 0:
        gap = -(low["ende"] + rahmen)
        biggest = max(week["auszahlungen"].items(), key=lambda kv: kv[1], default=("–", Decimal(0)))
        return [{"eur": gap, "text": f"Unterdeckung von {_eur(gap)} in {_span(week)}, auch nach dem "
                                     f"Kontokorrentrahmen von {_eur(rahmen)}; größte Auszahlung der Woche: "
                                     f"{biggest[0]} {_eur(biggest[1])}."}]
    found = []
    if low["ende"] < 0:
        found.append({"eur": -low["ende"], "text": f"Konto in {_span(week)} bei {_eur(low['ende'])}; "
                                                   f"der Kontokorrentrahmen von {_eur(rahmen)} deckt das."})
    lowest = min(result["wochen"], key=lambda r: r["unten"])
    if lowest["unten"] + rahmen < 0:
        gap = -(lowest["unten"] + rahmen)
        found.append({"eur": gap, "text": f"Im unteren Band (Kundeneingänge um "
                                          f"{kennzahlen.format_one(result['band_prozent'])} % niedriger) "
                                          f"fehlen in {_span(lowest)} {_eur(gap)}."})
    return found


def _payment_risks(payments: list[dict], start: date) -> list[dict]:
    """Overdue receivables and customers whose own history shifts a receivable into a later week."""
    found = []
    for p in (p for p in payments if p["richtung"] == "ein"):
        due_week = _week(start, p["faellig"])
        if p["faellig"] < start:
            found.append({"eur": p["betrag"], "text": f"Forderung an {p['partner']} über {_eur(p['betrag'])} "
                                                       f"seit {p['faellig']:%d.%m.%Y} überfällig."})
        elif p["eigene_historie"] and p["verzug_tage"] > 0 and due_week <= WEEKS and due_week != p.get("woche"):
            target = f"Woche {p['woche']}" if p.get("woche") else "hinter Woche 13"
            found.append({"eur": p["betrag"], "text": (
                f"{p['partner']} zahlt im Schnitt {p['verzug_tage']} Tage nach Fälligkeit: {_eur(p['betrag'])} "
                f"rutschen von Woche {due_week} in {target}.")})
    return sorted(found, key=lambda r: r["eur"], reverse=True)


def risks(result: dict, payments: list[dict], start: date) -> list[dict]:
    """Named risks with their EUR impact, at most five: a cash shortfall first, then by amount."""
    return (_cash_risks(result) + _payment_risks(payments, start))[:MAX_RISKS]


def forecast(data: dict, stichtag: date | None) -> dict:
    """The whole forecast: weeks, lowest point, band, risks and warnings."""
    bank, warnings = data["bank"], []
    start = stichtag or (bank or {}).get("datum")
    if start is None:
        raise Fehler("Ohne bank.csv den Stichtag (Beginn der Woche 1) als TT.MM.JJJJ angeben.")
    if bank and bank["datum"] and bank["datum"] != start:
        warnings.append(f"Kontostand vom {bank['datum']:%d.%m.%Y}, Vorschau ab {start:%d.%m.%Y}: "
                        "Bewegungen dazwischen fehlen.")
    if bank is None:
        warnings.append("Kein Kontostand (bank.csv fehlt): nur die Veränderung, kein Bestand.")
    profiles, mean_delay = payment_profiles(data["historie"])
    payments, later = flows(data, start, profiles, mean_delay)
    receivables = [p for p in payments if p["richtung"] == "ein"]
    band_pct = band(receivables, profiles, warnings)
    opening = bank["kontostand"] if bank else None
    rows = weeks(start, payments, opening or Decimal(0), band_pct)
    low = min(rows, key=lambda r: r["ende"])
    if later:
        warnings.append(f"{len(later)} Zahlungen über {_eur(sum((p['betrag'] for p in later), Decimal(0)))} "
                        "liegen nach Woche 13 und fehlen in der Vorschau.")
    result = {"stichtag": start, "anfangsbestand": opening, "rahmen": bank["rahmen"] if bank else Decimal(0),
              "band_prozent": band_pct, "wochen": rows, "tiefster_stand": {"woche": low["woche"], "ende": low["ende"]},
              "zahlungsprofile": profiles, "zahlungen": payments, "ausserhalb": later, "warnungen": warnings}
    result["risiken"] = risks(result, payments + later, start)
    return result


# --- report and check --------------------------------------------------------------------------

def _groups(rows: list[dict], direction: str) -> list[str]:
    return sorted({g for r in rows for g in r[direction]}, key=lambda g: (g not in (CUSTOMERS, SUPPLIERS), g))


def report(result: dict, unternehmen: str) -> str:
    """Markdown tables the reader can check by hand."""
    opening = result["anfangsbestand"]
    rows, low = result["wochen"], result["tiefster_stand"]
    head = NO_OPENING if opening is None else f"Anfangsbestand {_eur(opening)} am {result['stichtag']:%d.%m.%Y}"
    lines = [f"# Liquiditätsvorschau {unternehmen}, 13 Wochen ab {result['stichtag']:%d.%m.%Y}", "",
             f"**{head}**", "", "Berechnet vom Programm aus den Eingabedateien, nicht von der KI. Planungshilfe, "
             "keine Fortbestehensprognose.", "",
             (f"Kontokorrentrahmen: {_eur(result['rahmen'])}. " if opening is not None else "")
             + f"Band: ±{kennzahlen.format_one(result['band_prozent'])} % der Kundeneingänge.", "",
             "| Woche | Zeitraum | Anfang | Einzahlungen | Auszahlungen | Ende | Band unten | Band oben |",
             "|---:|---|---:|---:|---:|---:|---:|---:|"]
    lines += [f"| {r['woche']} | {r['von']:%d.%m.}–{r['bis']:%d.%m.%Y} | {kennzahlen.format_eur(r['anfang'])} | "
              f"{kennzahlen.format_eur(r['summe_ein'])} | {kennzahlen.format_eur(r['summe_aus'])} | "
              f"{kennzahlen.format_eur(r['ende'])} | {kennzahlen.format_eur(r['unten'])} | "
              f"{kennzahlen.format_eur(r['oben'])} |" for r in rows]
    lines += ["", f"{'Tiefster Stand' if opening is not None else 'Tiefste kumulierte Veränderung'}: {_eur(low['ende'])} in {_span(rows[low['woche'] - 1])}.", "",
              "## Je Gruppe (EUR)", "", "| Gruppe | " + " | ".join(f"W{r['woche']}" for r in rows) + " |",
              "|---|" + "---:|" * len(rows)]
    for direction, sign in (("einzahlungen", "+"), ("auszahlungen", "−")):
        lines += [f"| {sign} {g} | " + " | ".join(kennzahlen.format_eur(r[direction].get(g, Decimal(0))) for r in rows)
                  + " |" for g in _groups(rows, direction)]
    lines += ["", "## Risiken", ""] + ([f"- {r['text']}" for r in result["risiken"]] or ["- keine benannt"])
    lines += ["", "## Hinweise", ""] + ([f"- {w}" for w in result["warnungen"]] or ["- keine"])
    return "\n".join(lines) + "\n"


def values(result: dict) -> list[tuple[Decimal, str]]:
    """Every value the text may cite, as (value, kind) like ``memo_check.pool``."""
    pool = list(CONTEXT_VALUES) + [(Decimal(n), "any") for n in range(1, WEEKS + 1)]
    pool += [(result["rahmen"], "eur"), (result["band_prozent"], "pct"), (result["tiefster_stand"]["ende"], "eur"),
             (result["tiefster_stand"]["ende"] + result["rahmen"], "eur")]
    if result["anfangsbestand"] is not None:
        pool.append((result["anfangsbestand"], "eur"))
    totals: dict[str, Decimal] = {}
    for r in result["wochen"]:
        pool += [(r[key], "eur") for key in ("anfang", "summe_ein", "summe_aus", "netto", "ende", "unten", "oben")]
        pool.append((r["ende"] + result["rahmen"], "eur"))
        for group, amount in (*r["einzahlungen"].items(), *r["auszahlungen"].items()):
            pool.append((amount, "eur"))
            totals[group] = totals.get(group, Decimal(0)) + amount
    pool += [(amount, "eur") for amount in totals.values()]
    pool += [(sum((r[k] for r in result["wochen"]), Decimal(0)), "eur") for k in ("summe_ein", "summe_aus", "netto")]
    for profile in result["zahlungsprofile"].values():
        pool += [(profile[k], "any") for k in ("zahlungen", "verzug_tage", "dauer_tage", "streuung_tage")]
    pool += [(risk["eur"], "eur") for risk in result["risiken"]]
    pool += [(p["betrag"], "eur") for p in (*result["zahlungen"], *result["ausserhalb"])]
    return pool


def _blank(pattern: re.Pattern, content: str) -> str:
    return pattern.sub(lambda m: " " * len(m.group(0)), content)


def check_text(content: str, pool: list[tuple[Decimal, str]]) -> list[str]:
    """Numbers in the text that match no computed value; empty means every number is backed."""
    problems = []
    for token in memo_check._tokens(_blank(_ORDINAL, _blank(_SHORT_DATE, _blank(_CALENDAR_WEEK, content)))):
        if token["exempt"]:
            continue
        if token["number"] is None:
            problems.append(f"{token['shown']} (Dezimalpunkt statt Komma)")
            continue
        found = memo_check._candidates(token, pool)
        cue = memo_check._NEGATIVE_CUE.search(token["context"]) or _NEGATIVE_CUE.search(token["context"])
        if not found:
            problems.append(token["shown"])
        elif token["negative"] and not any(value < 0 for value in found):
            problems.append(f"{token['shown']} (Wert ist positiv, Minus falsch)")
        elif not token["negative"] and all(value < 0 for value in found) and not cue:
            problems.append(f"{token['shown']} (Wert ist negativ: Minus oder Wort wie Unterdeckung fehlt)")
    return list(dict.fromkeys(problems))


# --- tools ---------------------------------------------------------------------------------------

def _jsonable(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _pool_from_json(raw: list) -> list[tuple[Decimal, str]]:
    return [(Decimal(value), kind) for value, kind in raw]


def berechnen(ordner: object, unternehmen: object, stichtag: object = None, *, now: datetime | None = None) -> dict:
    folder = path(ordner, "ordner")
    unternehmen = text(unternehmen, "unternehmen", 300)
    try:
        start = parse_date(text(stichtag, "stichtag", 20)) if stichtag not in (None, "") else None
    except ValueError as exc:
        raise Fehler(f"stichtag: {exc}") from exc
    if not folder.is_dir():
        raise Fehler(f"Ordner fehlt: {folder}")
    result = forecast(read_inputs(folder), start)
    table = report(result, unternehmen)
    workspace = folder / RESULTS / f"{result['stichtag']:%Y%m%d}_{(now or datetime.now()):%Y%m%d-%H%M%S}"
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise Fehler(f"{workspace} gibt es schon; in einer Sekunde erneut aufrufen.") from exc
    for name in INPUTS:
        if (folder / name).is_file():
            shutil.copyfile(folder / name, workspace / name)
    (workspace / TABLE).write_text(table, encoding="utf-8")
    saved = {"anfangsbestand": result["anfangsbestand"], "werte": values(result)}
    (workspace / DATA).write_text(json.dumps(_jsonable(saved), ensure_ascii=False), encoding="utf-8")
    return {"ergebnisordner": str(workspace), "tabelle_md": table,
            "tiefster_stand": _jsonable(result["tiefster_stand"]), "band_prozent": kennzahlen.format_one(result["band_prozent"]),
            "risiken": [r["text"] for r in result["risiken"]], "hinweise": result["warnungen"]}


def result_folder(value: object) -> Path:
    workspace = path(value, "ergebnisordner")
    if workspace.parent.name != RESULTS or not (workspace / DATA).is_file() or not (workspace / TABLE).is_file():
        raise Fehler("Kein Ergebnisordner von liquiditaet_berechnen; zuerst liquiditaet_berechnen aufrufen.")
    return workspace


def check(workspace: Path, content: str) -> dict:
    saved = json.loads((workspace / DATA).read_text(encoding="utf-8"))
    unknown = check_text(content, _pool_from_json(saved["werte"]))
    missing = ["kein Anfangsbestand"] if saved["anfangsbestand"] is None and "kein Anfangsbestand" not in content else []
    internal = [name for name in INTERNAL if name in content]
    return {"bestanden": not unknown and not missing and not internal, "unbelegte_zahlen": unknown,
            "fehlende_angaben": missing, "interne_begriffe": internal}


def schreiben(ergebnisordner: object, content: object) -> dict:
    workspace = result_folder(ergebnisordner)
    if not isinstance(content, str) or not content.strip() or len(content) > MAX_TEXT_CHARS:
        raise Fehler(f"Text fehlt oder ist länger als {MAX_TEXT_CHARS} Zeichen.")
    target = workspace / TEXT
    if target.is_symlink():
        raise Fehler(f"{TEXT} ist ein Link; abgebrochen.")
    target.write_text(content, encoding="utf-8")
    return {"vorschau": str(target), **check(workspace, content)}


def call(name: str, arguments: dict) -> dict:
    if name == "liquiditaet_berechnen":
        return berechnen(arguments.get("ordner"), arguments.get("unternehmen"), arguments.get("stichtag"))
    return schreiben(arguments.get("ergebnisordner"), arguments.get("text"))
