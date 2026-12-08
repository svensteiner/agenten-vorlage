"""Month-end accruals computed without a model, plus a number check of the written text.

The client folder holds semicolon CSV files in German number format (``1.350,00``) with
dates as ``TT.MM.JJJJ`` or ``JJJJ-MM-TT``; every file is optional, at least one must exist:

- ``personal.csv`` ``name;brutto;sonderzahlungen;eintritt`` plus optional ``austritt``,
  ``sz_ausgezahlt`` (special payments paid out in the month), ``urlaub_offen`` (open leave days)
  and ``urlaub_teiler`` (days per month the leave is counted in, e.g. 22 or 26).
- ``lohnnebenkosten.csv`` ``bestandteil;satz`` in percent, or the total rate as tool argument.
- ``vorauszahlungen.csv`` ``art;bezeichnung;betrag;von;bis;konto`` with ``art`` aktiv (paid in
  advance, expense) or passiv (received in advance, income); released day by day.
- ``anlagen.csv`` ``bezeichnung;ak;nutzungsdauer;inbetriebnahme;konto`` plus optional
  ``halbjahresregel`` (ja/nein, § 7 Abs. 2 EStG); otherwise straight-line by months.
- ``vormonat.csv`` ``position;bestand``: closing balances of the provisions (sonderzahlungen,
  urlaub) at the end of the previous month.
- ``konten.csv`` ``position;konto;bezeichnung``: the client's own accounts instead of the usual
  EKR numbers.

The number of special payments and the payroll-cost rate come from the client and the
collective agreement, never from this code. A missing input becomes an open point; nothing is
estimated. The schedule follows the accrual-schedule and roll-forward skills of
anthropics/financial-services-plugins (Apache-2.0): one row per item with its basis, a draft
entry, and a roll-forward that foots.
"""
from __future__ import annotations

import calendar
import json
import re
import shutil
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from . import kennzahlen, liquiditaet
from .liquiditaet import _field, _jsonable, _load, parse_date
from .mcp import Fehler, path, text

PERSONAL, LNK, VORAUS, ANLAGEN, VORMONAT, KONTEN = ("personal.csv", "lohnnebenkosten.csv", "vorauszahlungen.csv",
                                                    "anlagen.csv", "vormonat.csv", "konten.csv")
INPUTS = (PERSONAL, LNK, VORAUS, ANLAGEN, VORMONAT, KONTEN)
RESULTS = "Abschluss"
TABLE = "abschluss_tabelle.md"
DATA = "ergebnis.json"
TEXT = "monatsabschluss.md"
MAX_TEXT_CHARS = 60_000
MAX_PAYMENTS, MAX_DAYS = Decimal(12), Decimal(31)
OPEN_HEADING = "Offene Punkte"
INTERNAL = ("abgrenzungen_berechnen", "abschluss_schreiben", "mcp__", DATA)
CHECK_NOTE = "übliche EKR-Nummer, im Kontenplan prüfen"
# Usual EKR accounts; konten.csv replaces them with the client's own.
ACCOUNTS = {
    "sz_aufwand": ("6200", "Gehälter (anteilige Sonderzahlungen)"),
    "lnk_aufwand": ("6600", "Gesetzlicher Sozialaufwand und lohnabhängige Abgaben"),
    "sz_rueckstellung": ("3080", "Rückstellung für Sonderzahlungen"),
    "urlaub_aufwand": ("6200", "Gehälter (Urlaubsrückstellung)"),
    "urlaub_rueckstellung": ("3090", "Rückstellung für nicht konsumierten Urlaub"),
    "ara": ("2900", "Aktive Rechnungsabgrenzung"),
    "pra": ("3900", "Passive Rechnungsabgrenzung"),
    "afa_aufwand": ("7000", "Abschreibungen auf Sachanlagen"),
}
PROVISIONS = ("sonderzahlungen", "urlaub")
_MONTH = re.compile(r"(?<![\d.])\d{1,2}\.\d{4}(?!\d)")

TOOLS = [
    {"name": "abgrenzungen_berechnen",
     "description": "Liest personal.csv, lohnnebenkosten.csv, vorauszahlungen.csv, anlagen.csv, vormonat.csv und "
                    "konten.csv (soweit vorhanden) aus dem Mandantenordner, rechnet anteilige Sonderzahlungen samt "
                    "Lohnnebenkosten, Urlaubsrückstellung, aktive und passive Rechnungsabgrenzung und die monatliche "
                    "AfA, und legt einen neuen Ergebnisordner mit Buchungsvorschlägen, Fortschreibung und offenen "
                    "Punkten an. Immer zuerst aufrufen.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["ordner", "unternehmen", "monat"],
                     "properties": {"ordner": {"type": "string", "description": "Mandantenordner, vollständiger Pfad"},
                                    "unternehmen": {"type": "string"},
                                    "monat": {"type": "string", "description": "Abschlussmonat als MM.JJJJ"},
                                    "lohnnebenkosten_prozent": {
                                        "type": "string",
                                        "description": "Lohnnebenkostensatz in Prozent (z. B. 29,2), nur wenn "
                                                       "lohnnebenkosten.csv fehlt und der Nutzer ihn nennt"}}}},
    {"name": "abschluss_schreiben",
     "description": "Schreibt monatsabschluss.md in den Ergebnisordner und prüft jede Zahl gegen das Rechenergebnis. "
                    "Liefert bestanden=false mit den unbelegten Zahlen; dann korrigieren und den ganzen Text erneut "
                    "schreiben.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["ergebnisordner", "text"],
                     "properties": {"ergebnisordner": {"type": "string"},
                                    "text": {"type": "string", "description": "Vollständiger Bericht in Markdown"}}}},
]


# --- parsing ---------------------------------------------------------------------------------------

def parse_month(raw: str) -> tuple[date, date]:
    """First and last day of ``MM.JJJJ``."""
    match = re.fullmatch(r"(\d{1,2})\.(\d{4})", raw.strip())
    if not match or not 1 <= int(match.group(1)) <= 12 or not 1900 <= int(match.group(2)) <= 2100:
        raise ValueError(f"'{raw}' ist kein Monat wie 06.2026")
    year, month = int(match.group(2)), int(match.group(1))
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _bounded(low: Decimal, high: Decimal, *, strict: bool = False):
    def parse(raw: str) -> Decimal:
        value = kennzahlen.parse_amount(raw)
        if value < low or value > high or (strict and value == low):
            raise ValueError(f"'{raw}' liegt nicht {'über' if strict else 'zwischen'} "
                             f"{low}{'' if strict else f' und {high}'}")
        return value
    return parse


_AMOUNT = _bounded(Decimal(0), Decimal(10) ** 12, strict=True)
_NONNEGATIVE = _bounded(Decimal(0), Decimal(10) ** 12)
_PERCENT = _bounded(Decimal(0), Decimal(100))


def _choice(*allowed: str):
    def parse(raw: str) -> str:
        if raw.lower() not in allowed:
            raise ValueError(f"'{raw}' ist nicht {' oder '.join(allowed)}")
        return raw.lower()
    return parse


def _rows(rows: list[dict] | None, required: dict, problems: list[str], optional: dict | None = None) -> list[dict]:
    """Parse every row by its columns ({column: parser}); an empty optional cell stays None.
    Rows with problems are dropped, the problems name file and line."""
    parsed = []
    for row in rows or []:
        before = len(problems)
        item = {column: _field(row, column, parse, problems) for column, parse in required.items()}
        item.update({column: _field(row, column, parse, problems, optional=True)
                     for column, parse in (optional or {}).items()})
        if len(problems) == before:
            parsed.append({**item, "_zeile": row["_zeile"]})
    return parsed


def _personal(rows, problems):
    return _rows(rows, {"name": str, "brutto": _AMOUNT, "sonderzahlungen": _bounded(Decimal(0), MAX_PAYMENTS),
                        "eintritt": parse_date}, problems,
                 {"austritt": parse_date, "sz_ausgezahlt": _NONNEGATIVE, "urlaub_offen": _NONNEGATIVE,
                  "urlaub_teiler": _bounded(Decimal(0), MAX_DAYS, strict=True)})


def _prepayments(rows, problems):
    items = _rows(rows, {"art": _choice("aktiv", "passiv"), "bezeichnung": str, "betrag": _AMOUNT,
                         "von": parse_date, "bis": parse_date, "konto": str}, problems)
    for item in items:
        if item["bis"] < item["von"]:
            problems.append(f"{item['_zeile']}: bis liegt vor von")
    return [i for i in items if i["bis"] >= i["von"]]


def _assets(rows, problems):
    return _rows(rows, {"bezeichnung": str, "ak": _AMOUNT,
                        "nutzungsdauer": _bounded(Decimal(0), Decimal(100), strict=True),
                        "inbetriebnahme": parse_date, "konto": str}, problems,
                 {"halbjahresregel": _choice("ja", "nein")})


def read_inputs(folder: Path) -> dict:
    """Every input file parsed, or an error listing all problems."""
    if not any((folder / name).is_file() for name in (PERSONAL, VORAUS, ANLAGEN)):
        raise Fehler(f"In {folder} fehlt jede Eingabedatei: {PERSONAL}, {VORAUS} oder {ANLAGEN}.")
    problems: list[str] = []
    load = {name: _load(folder, name, cols, opt, problems) for name, cols, opt in (
        (PERSONAL, ("name", "brutto", "sonderzahlungen", "eintritt"),
         ("austritt", "sz_ausgezahlt", "urlaub_offen", "urlaub_teiler")),
        (LNK, ("bestandteil", "satz"), ()), (VORAUS, ("art", "bezeichnung", "betrag", "von", "bis", "konto"), ()),
        (ANLAGEN, ("bezeichnung", "ak", "nutzungsdauer", "inbetriebnahme", "konto"), ("halbjahresregel",)),
        (VORMONAT, ("position", "bestand"), ()), (KONTEN, ("position", "konto", "bezeichnung"), ()))}
    vormonat = _rows(load[VORMONAT], {"position": _choice(*PROVISIONS), "bestand": _NONNEGATIVE}, problems)
    konten = _rows(load[KONTEN], {"position": _choice(*ACCOUNTS), "konto": str, "bezeichnung": str}, problems)
    data = {"personal": _personal(load[PERSONAL], problems) if load[PERSONAL] is not None else None,
            "lnk": _rows(load[LNK], {"bestandteil": str, "satz": _PERCENT}, problems) if load[LNK] else None,
            "vorauszahlungen": _prepayments(load[VORAUS], problems),
            "anlagen": _assets(load[ANLAGEN], problems),
            "personal_spalten": {k for row in load[PERSONAL] or [] for k in row},
            "vormonat": {r["position"]: r["bestand"] for r in vormonat},
            "konten": {**ACCOUNTS, **{r["position"]: (r["konto"], r["bezeichnung"]) for r in konten}},
            "eigene_konten": {r["position"] for r in konten}}
    if problems:
        raise Fehler("Eingabedateien prüfen:\n- " + "\n- ".join(problems))
    return data


def payroll_rate(rows: list[dict] | None, argument: Decimal | None) -> Decimal | None:
    """Total payroll-cost rate from the file or the argument; both must agree."""
    from_file = sum((r["satz"] for r in rows), Decimal(0)) if rows else None
    if from_file is not None and argument is not None and from_file != argument:
        raise Fehler(f"Lohnnebenkostensatz doppelt und verschieden: {LNK} ergibt {_pct(from_file)} %, "
                     f"Argument {_pct(argument)} %. Nur eine Quelle angeben.")
    return from_file if from_file is not None else argument


# --- computation -----------------------------------------------------------------------------------

def _cent(value: Decimal) -> Decimal:
    return kennzahlen._round(value, "0.01")


def _share_of_month(person: dict, first: date, last: date) -> Decimal:
    start = max(first, person["eintritt"])
    end = min(last, person["austritt"] or last)
    days = (end - start).days + 1
    return Decimal(max(days, 0)) / Decimal((last - first).days + 1)


def _account(data: dict, key: str) -> dict:
    konto, name = data["konten"][key]
    return {"konto": konto, "bezeichnung": name, "pruefen": key not in data["eigene_konten"]}


def _given(konto: str) -> dict:
    """An account named in the input file; its name is in the client's chart of accounts."""
    return {"konto": konto, "bezeichnung": "", "pruefen": False}


def _booking(text_, soll, haben, amount: Decimal) -> dict:
    return {"text": text_, "soll": soll, "haben": haben, "betrag": amount}


def special_payments(data: dict, first: date, last: date, rate: Decimal | None, result: dict) -> None:
    """Monthly share of the 13th/14th salary with payroll costs, and its roll-forward."""
    people, opened = data["personal"], result["offene_punkte"]
    if people is None:
        opened.append(f"{PERSONAL} fehlt: keine Sonderzahlungen und keine Urlaubsrückstellung berechnet.")
        return
    rows = []
    for p in people:
        share = _share_of_month(p, first, last)
        if share or p["sz_ausgezahlt"]:
            # A leaver's final settlement may pay special payments after the last working month.
            rows.append({"name": p["name"], "brutto": p["brutto"], "sonderzahlungen": p["sonderzahlungen"],
                         "anteil_tage": share, "zufuehrung": _cent(p["brutto"] * p["sonderzahlungen"] / 12 * share),
                         "ausgezahlt": p["sz_ausgezahlt"]})
        else:
            result["hinweise"].append(f"{p['name']}: im Monat nicht beschäftigt, nicht berücksichtigt.")
    base = sum((r["zufuehrung"] for r in rows), Decimal(0))
    result["personal"] = rows
    sz, lnk, reserve = (_account(data, k) for k in ("sz_aufwand", "lnk_aufwand", "sz_rueckstellung"))
    if base:
        result["buchungen"].append(_booking("Anteilige Sonderzahlungen", sz, reserve, base))
    if rate is None:
        opened.append("Lohnnebenkostensatz fehlt (lohnnebenkosten.csv oder Satz nennen): Lohnnebenkosten auf "
                      "Sonderzahlungen und Urlaub nicht gerechnet, Endbestände offen.")
    elif base:
        result["buchungen"].append(_booking("Lohnnebenkosten auf anteilige Sonderzahlungen", lnk, reserve,
                                            _cent(base * rate / 100)))
    missing_paid = [r["name"] for r in rows if r["ausgezahlt"] is None]
    if missing_paid:
        opened.append(f"Ausgezahlte Sonderzahlungen im Monat fehlen (Spalte sz_ausgezahlt, 0 wenn keine): "
                      f"{', '.join(missing_paid)}.")
    paid = sum((r["ausgezahlt"] or Decimal(0) for r in rows), Decimal(0))
    addition = base + (_cent(base * rate / 100) if rate is not None else 0)
    used = paid + (_cent(paid * rate / 100) if rate is not None else 0)
    known = rate is not None and not missing_paid
    if used:
        result["hinweise"].append(
            f"Verbrauch der Rückstellung für Sonderzahlungen {_eur(used)} (ausgezahlte Sonderzahlungen"
            f"{' samt Lohnnebenkosten' if rate is not None else ''}) ist kein Buchungsvorschlag: Hat die "
            f"Lohnverrechnung die Auszahlung als Aufwand gebucht, {reserve['konto']} an {sz['konto']} bzw. "
            f"{lnk['konto']} buchen; sonst stimmt der Kontosaldo nicht mit der Fortschreibung überein.")
    _roll(result, "Sonderzahlungen inkl. Lohnnebenkosten", reserve, data["vormonat"].get("sonderzahlungen"),
          addition, used, None, known, "sonderzahlungen")


def _employed_at_month_end(person: dict, last: date, result: dict) -> bool:
    """Only people still employed after the month have a leave provision; a leaver's open days are
    paid out with the final settlement."""
    if person["eintritt"] > last or (person["austritt"] and person["austritt"] < last.replace(day=1)):
        return False  # outside the month, already named by special_payments
    if person["austritt"] and person["austritt"] <= last:
        result["hinweise"].append(f"{person['name']}: Austritt am {person['austritt']:%d.%m.%Y}; offener Urlaub "
                                  "ist Urlaubsersatzleistung der Endabrechnung, keine Urlaubsrückstellung.")
        return False
    return True


def vacation(data: dict, last: date, rate: Decimal | None, result: dict) -> None:
    """Closing balance of unused leave: days × daily pay incl. special payments and payroll costs."""
    if data["personal"] is None:
        return
    opened, rows = result["offene_punkte"], []
    if "urlaub_offen" not in data["personal_spalten"]:
        opened.append("Urlaubsrückstellung: offene Urlaubstage fehlen (Spalte urlaub_offen und urlaub_teiler).")
        return
    complete = True
    for p in data["personal"]:
        if not _employed_at_month_end(p, last, result):
            continue
        if p["urlaub_offen"] is None or p["urlaub_teiler"] is None:
            opened.append(f"{p['name']}: offene Urlaubstage oder Teiler fehlt; Urlaubsrückstellung unvollständig.")
            complete = False
            continue
        daily = p["brutto"] * (12 + p["sonderzahlungen"]) / 12 / p["urlaub_teiler"]
        rows.append({"name": p["name"], "tage": p["urlaub_offen"], "teiler": p["urlaub_teiler"],
                     "tagessatz": _cent(daily), "stand": _cent(daily * p["urlaub_offen"])})
    base = sum((r["stand"] for r in rows), Decimal(0))
    closing = base + _cent(base * rate / 100) if rate is not None else None
    result["urlaub"] = {"zeilen": rows, "stand_ohne_lnk": base, "stand": closing}
    opening = data["vormonat"].get("urlaub")
    if opening is None and closing is not None and complete:
        result["hinweise"].append(f"Urlaubsrückstellung: neuer Stand {_eur(closing)}; Buchung = neuer Stand minus "
                                  "Saldo laut Saldenliste.")
    reserve, expense = _account(data, "urlaub_rueckstellung"), _account(data, "urlaub_aufwand")
    known = complete and closing is not None
    if known and opening is not None and closing != opening:
        change = closing - opening
        text_ = "Zuführung Urlaubsrückstellung" if change > 0 else "Auflösung Urlaubsrückstellung"
        soll, haben = (expense, reserve) if change > 0 else (reserve, expense)
        result["buchungen"].append(_booking(text_, soll, haben, abs(change)))
    change = (closing - opening) if known and opening is not None else None
    _roll(result, "Urlaubsrückstellung", reserve, opening, max(change, 0) if change is not None else None,
          max(-change, 0) if change is not None else None, closing if known else None, known, "urlaub")


def _released(item: dict, day: date) -> Decimal:
    """Amount released from the prepayment up to and including ``day``, day by day."""
    total = (item["bis"] - item["von"]).days + 1
    elapsed = min(max((day - item["von"]).days + 1, 0), total)
    return _cent(item["betrag"] * elapsed / total)


def prepayments(data: dict, first: date, last: date, result: dict) -> None:
    for item in data["vorauszahlungen"]:
        if item["von"] > last:
            result["hinweise"].append(f"{item['bezeichnung']}: beginnt erst am {item['von']:%d.%m.%Y}, "
                                      "keine Auflösung in diesem Monat.")
            continue
        if item["bis"] < first:
            result["hinweise"].append(f"{item['bezeichnung']}: bereits bis {item['bis']:%d.%m.%Y} aufgelöst.")
            continue
        before, until = _released(item, first - timedelta(days=1)), _released(item, last)
        new = item["von"] >= first
        key = "ara" if item["art"] == "aktiv" else "pra"
        balance, counter = _account(data, key), _given(item["konto"])
        soll, haben = (counter, balance) if key == "ara" else (balance, counter)
        result["buchungen"].append(_booking(f"Auflösung {item['bezeichnung']}", soll, haben, until - before))
        if new:
            result["hinweise"].append(
                f"{item['bezeichnung']}: Die Auflösung setzt voraus, dass der Gesamtbetrag auf {balance['konto']} "
                f"gebucht ist. Wurde er auf {item['konto']} gebucht, stattdessen den Restbetrag "
                f"{_eur(item['betrag'] - until)} umbuchen ({haben['konto']} an {soll['konto']}).")
        days = (item["bis"] - item["von"]).days + 1
        result["abgrenzungen"].append({"bezeichnung": item["bezeichnung"], "art": item["art"],
                                       "betrag": item["betrag"], "tage": days, "pro_tag": _cent(item["betrag"] / days),
                                       "tage_im_monat": (min(last, item["bis"]) - max(first, item["von"])).days + 1})
        _roll(result, item["bezeichnung"], balance, Decimal(0) if new else item["betrag"] - before,
              item["betrag"] if new else Decimal(0), until - before, item["betrag"] - until, True, None)


def _months(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month + 1


def cumulative_depreciation(asset: dict, last: date) -> Decimal:
    """Depreciation up to the month of ``last``; the month of first use counts in full."""
    used, life = _months(asset["inbetriebnahme"], last), asset["nutzungsdauer"]
    if used <= 0:
        return Decimal(0)
    if asset["halbjahresregel"] != "ja":
        return min(asset["ak"], _cent(asset["ak"] * used / (life * 12)))
    annual = asset["ak"] / life
    first_year_months = 13 - asset["inbetriebnahme"].month
    first_year = annual if asset["inbetriebnahme"].month <= 6 else annual / 2
    if used <= first_year_months:
        return _cent(first_year * used / first_year_months)
    return min(asset["ak"], _cent(first_year + annual / 12 * (used - first_year_months)))


def depreciation(data: dict, first: date, last: date, result: dict) -> None:
    for asset in data["anlagen"]:
        if asset["inbetriebnahme"] > last:
            result["hinweise"].append(f"{asset['bezeichnung']}: Inbetriebnahme erst am "
                                      f"{asset['inbetriebnahme']:%d.%m.%Y}, keine AfA.")
            continue
        before = cumulative_depreciation(asset, first - timedelta(days=1))
        until = cumulative_depreciation(asset, last)
        if until == before == asset["ak"]:
            result["hinweise"].append(f"{asset['bezeichnung']}: vollständig abgeschrieben.")
            continue
        new = asset["inbetriebnahme"] >= first
        if asset["halbjahresregel"] == "ja":
            result["hinweise"].append(f"{asset['bezeichnung']}: Halbjahresregel mit Wirtschaftsjahr = Kalenderjahr "
                                      "gerechnet; bei abweichendem Wirtschaftsjahr nicht verwenden.")
        account = _given(asset["konto"])
        result["buchungen"].append(_booking(f"AfA {asset['bezeichnung']}", _account(data, "afa_aufwand"),
                                            account, until - before))
        result["anlagen"].append({"bezeichnung": asset["bezeichnung"], "ak": asset["ak"],
                                  "nutzungsdauer": asset["nutzungsdauer"], "afa_kumuliert": until,
                                  "monate": _months(asset["inbetriebnahme"], last),
                                  "halbjahresregel": asset["halbjahresregel"] == "ja"})
        _roll(result, asset["bezeichnung"], account, Decimal(0) if new else asset["ak"] - before,
              asset["ak"] if new else Decimal(0), until - before, asset["ak"] - until, True, None)


def _roll(result, name, account, opening, addition, used, closing, known, provision) -> None:
    """One roll-forward row; Ende = Anfang + Zugang − Abgang whenever all parts are known."""
    if closing is None and known and opening is not None:
        closing = opening + addition - used
    if provision and opening is None:
        result["offene_punkte"].append(f"{name}: Anfangsbestand fehlt (vormonat.csv, position {provision}); "
                                       "Endbestand bzw. Buchungsbetrag offen.")
    if closing is not None and closing < 0:
        result["hinweise"].append(f"{name}: Verbrauch übersteigt den Bestand um {_eur(-closing)}; "
                                  "Vormonat und Auszahlungen prüfen.")
    result["fortschreibung"].append({"position": name, "konto": account["konto"], "anfang": opening,
                                     "zugang": addition, "abgang": used, "ende": closing})


def close(data: dict, first: date, last: date, rate: Decimal | None) -> dict:
    result = {"monat": first, "lnk_satz": rate, "lnk_bestandteile": data["lnk"] or [], "buchungen": [],
              "fortschreibung": [], "personal": [], "urlaub": None, "abgrenzungen": [], "anlagen": [],
              "offene_punkte": [], "hinweise": []}
    special_payments(data, first, last, rate, result)
    vacation(data, last, rate, result)
    prepayments(data, first, last, result)
    depreciation(data, first, last, result)
    if any(b["soll"]["pruefen"] or b["haben"]["pruefen"] for b in result["buchungen"]):
        result["hinweise"].append(f"Konten ohne konten.csv: {CHECK_NOTE}.")
    return result


# --- report and check ------------------------------------------------------------------------------

def _amount(value: Decimal | None) -> str:
    if value is None:
        return "offen"
    sign = "−" if value < 0 else ""
    whole, cents = f"{abs(value):.2f}".split(".")
    return f"{sign}{int(whole):,}".replace(",", ".") + f",{cents}"


def _eur(value: Decimal) -> str:
    return f"{_amount(value)} EUR"


def _pct(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def _konto(account: dict) -> str:
    return f"{account['konto']} {account['bezeichnung']}".strip() + (" *" if account["pruefen"] else "")


def report(result: dict, unternehmen: str) -> str:
    """Markdown tables the reader can check by hand."""
    month = f"{result['monat']:%m.%Y}"
    rate = "fehlt" if result["lnk_satz"] is None else f"{_pct(result['lnk_satz'])} %"
    lines = [f"# Monatsabschluss {unternehmen}, {month}", "",
             "Berechnet vom Programm aus den Eingabedateien, nicht von der KI. Buchungsvorschläge zur Freigabe, "
             "nicht gebucht.", "", f"Lohnnebenkostensatz: {rate}.", "", "## Buchungsvorschläge", "",
             "| Nr | Text | Soll | Haben | Betrag EUR |", "|---:|---|---|---|---:|"]
    lines += [f"| {n} | {b['text']} | {_konto(b['soll'])} | {_konto(b['haben'])} | {_amount(b['betrag'])} |"
              for n, b in enumerate(result["buchungen"], start=1)] or ["| – | keine | | | |"]
    lines += ["", "## Fortschreibung (EUR)", "", "| Position | Konto | Anfang | + Zugang | − Abgang | Ende |",
              "|---|---|---:|---:|---:|---:|"]
    lines += [f"| {r['position']} | {r['konto']} | {_amount(r['anfang'])} | {_amount(r['zugang'])} | "
              f"{_amount(r['abgang'])} | {_amount(r['ende'])} |" for r in result["fortschreibung"]]
    lines += _details(result)
    lines += ["", f"## {OPEN_HEADING}", ""] + ([f"- {p}" for p in result["offene_punkte"]] or ["- keine"])
    lines += ["", "## Hinweise", ""] + ([f"- {h}" for h in result["hinweise"]] or ["- keine"])
    if any("*" in line for line in lines if line.startswith("| ")):
        lines += ["", f"\\* {CHECK_NOTE}"]
    return "\n".join(lines) + "\n"


def _details(result: dict) -> list[str]:
    lines = []
    if result["personal"]:
        lines += ["", "## Sonderzahlungen je Person", "", "| Name | Brutto | Sonderzahlungen/Jahr | Anteil Monat | "
                  "Zuführung | ausgezahlt |", "|---|---:|---:|---:|---:|---:|"]
        lines += [f"| {r['name']} | {_amount(r['brutto'])} | {_pct(r['sonderzahlungen'])} | "
                  f"{_pct(_cent(r['anteil_tage'] * 100))} % | {_amount(r['zufuehrung'])} | {_amount(r['ausgezahlt'])} |"
                  for r in result["personal"]]
    if result["urlaub"] and result["urlaub"]["zeilen"]:
        lines += ["", "## Urlaubsrückstellung je Person", "", "| Name | offene Tage | Teiler | Tagessatz | Stand |",
                  "|---|---:|---:|---:|---:|"]
        lines += [f"| {r['name']} | {_pct(r['tage'])} | {_pct(r['teiler'])} | {_amount(r['tagessatz'])} | "
                  f"{_amount(r['stand'])} |" for r in result["urlaub"]["zeilen"]]
    if result["abgrenzungen"]:
        lines += ["", "## Rechnungsabgrenzung", "", "| Bezeichnung | Art | Betrag | Tage gesamt | Tage im Monat |",
                  "|---|---|---:|---:|---:|"]
        lines += [f"| {r['bezeichnung']} | {r['art']} | {_amount(r['betrag'])} | {r['tage']} | {r['tage_im_monat']} |"
                  for r in result["abgrenzungen"]]
    if result["anlagen"]:
        lines += ["", "## Anlagen", "", "| Bezeichnung | AK | Nutzungsdauer (Jahre) | Monate genutzt | AfA kumuliert |",
                  "|---|---:|---:|---:|---:|"]
        lines += [f"| {r['bezeichnung']} | {_amount(r['ak'])} | {_pct(r['nutzungsdauer'])} | {r['monate']} | "
                  f"{_amount(r['afa_kumuliert'])} |" for r in result["anlagen"]]
    return lines


def values(result: dict) -> list[tuple[Decimal, str]]:
    """Every value the text may cite, as (value, kind) like ``memo_check.pool``."""
    pool: list[tuple[Decimal, str]] = [(Decimal(12), "any"), (Decimal(13), "any"), (Decimal(14), "any")]
    if result["lnk_satz"] is not None:
        pool.append((result["lnk_satz"], "pct"))
    pool += [(r["satz"], "pct") for r in result["lnk_bestandteile"]]
    amounts = [b["betrag"] for b in result["buchungen"]]
    pool += [(Decimal(b[side]["konto"]), "any") for b in result["buchungen"] for side in ("soll", "haben")
             if b[side]["konto"].isdigit()]
    for row in result["fortschreibung"]:
        amounts += [row[k] for k in ("anfang", "zugang", "abgang", "ende") if row[k] is not None]
    for r in result["personal"]:
        amounts += [r["brutto"], r["zufuehrung"]] + ([r["ausgezahlt"]] if r["ausgezahlt"] is not None else [])
        pool += [(r["sonderzahlungen"], "any"), (_cent(r["anteil_tage"] * 100), "pct")]
    amounts.append(sum((r["ausgezahlt"] or Decimal(0) for r in result["personal"]), Decimal(0)))
    if result["urlaub"]:
        amounts.append(result["urlaub"]["stand_ohne_lnk"])
        if result["urlaub"]["stand"] is not None:
            amounts.append(result["urlaub"]["stand"] - result["urlaub"]["stand_ohne_lnk"])
        for r in result["urlaub"]["zeilen"]:
            amounts += [r["tagessatz"], r["stand"]]
            pool += [(r["tage"], "any"), (r["teiler"], "any")]
    for r in result["abgrenzungen"]:
        amounts += [r["betrag"], r["pro_tag"]]
        pool += [(Decimal(r["tage"]), "any"), (Decimal(r["tage_im_monat"]), "any")]
    for r in result["anlagen"]:
        amounts += [r["ak"], r["afa_kumuliert"], _cent(r["ak"] / r["nutzungsdauer"])]
        pool += [(r["nutzungsdauer"], "any"), (Decimal(r["monate"]), "any")]
    amounts.append(sum((b["betrag"] for b in result["buchungen"]), Decimal(0)))
    return pool + [(value, "eur") for value in amounts]


def names(result: dict) -> list[str]:
    """Names from the input files; a number inside one (Versicherung 2026/27) is part of the name."""
    found = [r["name"] for r in result["personal"]] + [r["bezeichnung"] for r in result["abgrenzungen"]]
    found += [r["bezeichnung"] for r in result["anlagen"]] + [r["position"] for r in result["fortschreibung"]]
    return sorted(set(found), key=len, reverse=True)


def check_text(content: str, pool: list[tuple[Decimal, str]], known_names: list[str] = ()) -> list[str]:
    """Numbers in the text that match no computed value; months like 06.2026 and names are not numbers."""
    for name in known_names:
        content = content.replace(name, " " * len(name))
    return liquiditaet.check_text(_MONTH.sub(lambda m: " " * len(m.group(0)), content), pool)


# --- tools ---------------------------------------------------------------------------------------

def _rate_argument(value: object) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return _PERCENT(text(value, "lohnnebenkosten_prozent", 20))
    except ValueError as exc:
        raise Fehler(f"lohnnebenkosten_prozent: {exc}") from exc


def berechnen(ordner: object, unternehmen: object, monat: object, lohnnebenkosten_prozent: object = None,
              *, now: datetime | None = None) -> dict:
    folder = path(ordner, "ordner")
    unternehmen = text(unternehmen, "unternehmen", 300)
    try:
        first, last = parse_month(text(monat, "monat", 20))
    except ValueError as exc:
        raise Fehler(f"monat: {exc}") from exc
    argument = _rate_argument(lohnnebenkosten_prozent)
    if not folder.is_dir():
        raise Fehler(f"Ordner fehlt: {folder}")
    data = read_inputs(folder)
    result = close(data, first, last, payroll_rate(data["lnk"], argument))
    table = report(result, unternehmen)
    workspace = folder / RESULTS / f"{first:%Y%m}_{(now or datetime.now()):%Y%m%d-%H%M%S}"
    try:
        workspace.mkdir(parents=True)
    except FileExistsError as exc:
        raise Fehler(f"{workspace} gibt es schon; in einer Sekunde erneut aufrufen.") from exc
    for name in INPUTS:
        if (folder / name).is_file():
            shutil.copyfile(folder / name, workspace / name)
    (workspace / TABLE).write_text(table, encoding="utf-8")
    saved = {"offene_punkte": result["offene_punkte"], "werte": values(result), "namen": names(result)}
    (workspace / DATA).write_text(json.dumps(_jsonable(saved), ensure_ascii=False), encoding="utf-8")
    return {"ergebnisordner": str(workspace), "tabelle_md": table, "offene_punkte": result["offene_punkte"],
            "hinweise": result["hinweise"]}


def result_folder(value: object) -> Path:
    workspace = path(value, "ergebnisordner")
    if workspace.parent.name != RESULTS or not (workspace / DATA).is_file() or not (workspace / TABLE).is_file():
        raise Fehler("Kein Ergebnisordner von abgrenzungen_berechnen; zuerst abgrenzungen_berechnen aufrufen.")
    return workspace


def check(workspace: Path, content: str) -> dict:
    saved = json.loads((workspace / DATA).read_text(encoding="utf-8"))
    unknown = check_text(content, [(Decimal(value), kind) for value, kind in saved["werte"]], saved["namen"])
    missing = [OPEN_HEADING] if saved["offene_punkte"] and OPEN_HEADING not in content else []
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
    return {"bericht": str(target), **check(workspace, content)}


def call(name: str, arguments: dict) -> dict:
    if name == "abgrenzungen_berechnen":
        return berechnen(arguments.get("ordner"), arguments.get("unternehmen"), arguments.get("monat"),
                         arguments.get("lohnnebenkosten_prozent"))
    return schreiben(arguments.get("ergebnisordner"), arguments.get("text"))
