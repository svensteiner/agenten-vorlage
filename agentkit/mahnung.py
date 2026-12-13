"""Dunning proposal: overdue customer invoices with dunning level, default interest and flat fee.

Open items use the CSV of the bank reconciliation (``belegnr;kunde;betrag;faellig``; ``partner``
is accepted for ``kunde``, an ``iban`` column is ignored) plus the optional columns
``letzte_mahnstufe``, ``gesperrt`` and ``kundentyp`` (``unternehmer``/``verbraucher`` or ``U``/``V``;
an empty cell or a missing column falls back to the run's ``kunde_ist_unternehmer``). Each item gets
the dunning level its days past due reach, but never more than one level above the last reminder sent. Default interest is computed per day
(actual days, divided by 365) for each day after the due date up to and including the cut-off
date, rounded half up to the cent:

- between businesses (§ 455, § 456 UGB) 9.2 percentage points above the base rate, the base rate
  in force on the first day of a half-year applying to the whole half-year;
- otherwise 4 % a year (§ 1333 Abs. 1 with § 1000 Abs. 1 ABGB).

The base rate is always an input; it is never guessed. The flat fee of 40 euro (§ 458 UGB) is
proposed only between businesses and only with the first reminder of an invoice. Blocked items,
credit notes, items not yet due and items without a due date are left out with their reason, as
are items with an unknown ``kundentyp`` and every item of a customer typed both ways. A cut-off
date on a weekend or TARGET2 holiday is pointed out; the interest still runs up to that day.

The result is ``mahnvorschlag.md`` in the folder of the open items. This module sends nothing:
the reminders are drafted by the model and sent by a person.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from .abstimmung import fmt
from .mcp import Fehler, inside, text
from .zahlungen import bankarbeitstag
from .tabellen import csv_rows, datei, parse_any_amount, parse_date, read_table, read_text, records

CENT = Decimal("0.01")
DAYS_PER_YEAR = Decimal(365)
B2B_MARGIN = Decimal("9.2")       # § 456 UGB: percentage points above the base rate
CONSUMER_RATE = Decimal(4)        # § 1000 Abs. 1 ABGB: four per hundred a year
FLAT_FEE = Decimal(40)            # § 458 UGB
BASE_RATE_LIMITS = (Decimal(-10), Decimal(20))
DEFAULT_LEVELS = "7,14,30"
MAX_LEVELS, MAX_LEVEL_DAYS = 5, 3650
MAX_ROWS, MAX_BYTES = 5000, 5_000_000
MD_NAME = "mahnvorschlag.md"
REQUIRED = ("belegnr", "betrag", "faellig")
OPTIONAL = ("letzte_mahnstufe", "gesperrt", "kundentyp")
_KUNDENTYP = {"unternehmer": True, "u": True, "verbraucher": False, "v": False}
_YES, _NO = {"ja", "j", "x", "1", "true", "wahr", "yes"}, {"", "nein", "n", "0", "false", "falsch", "no"}
_HALF_YEAR_START = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
HINWEIS = ("Das Werkzeug verschickt nichts. Die Mahnschreiben sind Entwürfe; ein Mensch prüft sie und "
           "versendet sie selbst.")
RECHTSGRUNDLAGE = ("Verzugszinsen zwischen Unternehmern 9,2 Prozentpunkte über dem Basiszinssatz, Basiszinssatz "
                   "am ersten Kalendertag des Halbjahres (§ 455, § 456 UGB); sonst 4 % pro Jahr (§ 1333 Abs. 1, "
                   "§ 1000 Abs. 1 ABGB); Pauschale 40 EUR für Betreibungskosten (§ 458 UGB). Zinsen taggenau, "
                   "Tage/365, auf Cent kaufmännisch gerundet.")


@dataclass(frozen=True)
class Posten:
    zeile: str
    belegnr: str
    kunde: str
    betrag: Decimal
    faellig: date | None
    letzte_stufe: int
    gesperrt: bool
    kundentyp: str = ""  # raw cell; empty = the run's kunde_ist_unternehmer


@dataclass(frozen=True)
class Abschnitt:
    """One half-year of interest: from and to (inclusive), days, rate per year, interest unrounded."""
    von: date
    bis: date
    tage: int
    satz: Decimal
    zinsen: Decimal


@dataclass(frozen=True)
class Mahnung:
    posten: Posten
    tage: int
    stufe: int
    abschnitte: tuple[Abschnitt, ...]
    pauschale: Decimal
    hinweis: str
    unternehmer: bool = True

    @property
    def zinsen(self) -> Decimal:
        return sum((a.zinsen for a in self.abschnitte), Decimal(0)).quantize(CENT, ROUND_HALF_UP)

    @property
    def summe(self) -> Decimal:
        return self.posten.betrag + self.zinsen + self.pauschale


# --- inputs ----------------------------------------------------------------------------------

def _halbjahr(day: date) -> date:
    return date(day.year, 1 if day.month <= 6 else 7, 1)


def _rate(raw: str, name: str) -> Decimal:
    try:
        value = Decimal(raw.strip().replace("%", "").replace(",", ".").strip())
    except InvalidOperation as exc:
        raise Fehler(f"{name}: '{raw.strip()}' ist kein Prozentsatz wie 1,53") from exc
    low, high = BASE_RATE_LIMITS
    if not value.is_finite() or not low <= value <= high:
        raise Fehler(f"{name}: {raw.strip()} liegt nicht zwischen {low} und {high} %")
    return value


def basiszinssaetze(value: object) -> dict[date, Decimal] | Decimal:
    """One rate for every half-year, or ``{start of half-year: rate}`` from
    ``01.01.2030=2,03; 01.07.2030=1,53``. Never a default: the rate is published by the OeNB."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    raw = text(value, "basiszinssatz", limit=500)
    if "=" not in raw:
        return _rate(raw, "basiszinssatz")
    rates: dict[date, Decimal] = {}
    for part in filter(None, (p.strip() for p in raw.split(";"))):
        start_raw, _, rate_raw = part.partition("=")
        match = _HALF_YEAR_START.match(start_raw.strip())
        if not match or (match[1], match[2]) not in {("01", "01"), ("01", "07")}:
            raise Fehler(f"basiszinssatz: '{start_raw.strip()}' ist kein Halbjahresbeginn wie 01.01.2030 "
                         "oder 01.07.2030")
        start = date(int(match[3]), int(match[2]), 1)
        if start in rates:
            raise Fehler(f"basiszinssatz: Halbjahr ab {start:%d.%m.%Y} steht doppelt")
        rates[start] = _rate(rate_raw, f"basiszinssatz ab {start:%d.%m.%Y}")
    return rates


def mahnstufen(value: object) -> tuple[int, ...]:
    """Days past due from which each level applies, e.g. ``7,14,30``: strictly increasing."""
    raw = DEFAULT_LEVELS if value is None else text(value, "mahnstufen", limit=100)
    try:
        days = tuple(int(p) for p in re.split(r"[;,\s]+", raw.strip()) if p)
    except ValueError as exc:
        raise Fehler(f"mahnstufen: '{raw}' sind keine Tage wie 7,14,30") from exc
    increasing = all(a < b for a, b in zip(days, days[1:]))
    if not days or len(days) > MAX_LEVELS or not increasing or not 1 <= days[0] or days[-1] > MAX_LEVEL_DAYS:
        raise Fehler(f"mahnstufen: 1 bis {MAX_LEVELS} steigende Tageszahlen zwischen 1 und {MAX_LEVEL_DAYS} "
                     "angeben, z. B. 7,14,30")
    return days


def _ja_nein(raw: str) -> bool:
    value = raw.strip().casefold()
    if value in _YES | _NO:
        return value in _YES
    raise ValueError(f"'{raw}' ist weder ja noch nein")


def _stufe(raw: str) -> int:
    if not raw.strip().isdigit() or int(raw) > 9:
        raise ValueError(f"'{raw}' ist keine Mahnstufe wie 0, 1 oder 2")
    return int(raw)


def _normalized(content: str) -> tuple[str, str]:
    """Header line in lower case ASCII (``fällig`` is ``faellig``) and the column holding the customer."""
    head, newline, rest = content.lstrip("﻿").partition("\n")
    if not content.strip():
        raise Fehler(f"offene Posten: Datei ist leer (Kopfzeile kunde;{';'.join(REQUIRED + OPTIONAL)})")
    content = head.lower().replace("ä", "ae") + newline + rest
    header = csv_rows(content, name="Die Datei der offenen Posten")[0]
    if "kunde" in header:
        return content, "kunde"
    if "partner" in header:
        return content, "partner"
    raise Fehler(f"offene Posten: Spalte fehlt: kunde (Kopfzeile kunde;{';'.join(REQUIRED + OPTIONAL)})")


def offene_posten(name: str, content: str) -> tuple[list[Posten], list[str]]:
    """The readable items and the problems of every other row (file and line named)."""
    content, customer = _normalized(content)
    rows, problems = read_table(name, content, REQUIRED + (customer,), OPTIONAL)
    if problems:
        raise Fehler(problems[0])
    if len(rows) > MAX_ROWS:
        raise Fehler(f"{name}: mehr als {MAX_ROWS} Zeilen")
    parsed = records(rows, {"belegnr": str, "betrag": parse_any_amount}, problems,
                     {customer: str, "faellig": parse_date, "letzte_mahnstufe": _stufe, "gesperrt": _ja_nein,
                      "kundentyp": str})
    items = []
    for row in parsed:
        if row["betrag"] == 0:
            problems.append(f"{row['_zeile']}: Betrag ist 0")
            continue
        items.append(Posten(row["_zeile"], row["belegnr"], row[customer] or "", row["betrag"], row["faellig"],
                            row["letzte_mahnstufe"] or 0, bool(row["gesperrt"]), row["kundentyp"] or ""))
    return items, problems


# --- interest --------------------------------------------------------------------------------

def zinssatz(halbjahr: date, unternehmer: bool, basis: dict[date, Decimal] | Decimal) -> Decimal:
    if not unternehmer:
        return CONSUMER_RATE
    rate = basis if isinstance(basis, Decimal) else basis.get(halbjahr)
    if rate is None:
        given = ", ".join(f"{d:%d.%m.%Y}" for d in sorted(basis)) or "keines"
        raise Fehler(f"basiszinssatz für das Halbjahr ab {halbjahr:%d.%m.%Y} fehlt (angegeben: {given}); "
                     "den Wert auf oenb.at nachsehen und ergänzen")
    return rate + B2B_MARGIN


def abschnitte(betrag: Decimal, faellig: date, stichtag: date, unternehmer: bool,
               basis: dict[date, Decimal] | Decimal) -> tuple[Abschnitt, ...]:
    """Interest for every day after ``faellig`` up to and including ``stichtag``, split by half-year."""
    parts, day = [], faellig + timedelta(days=1)
    while day <= stichtag:
        start = _halbjahr(day)
        next_start = date(start.year, 7, 1) if start.month == 1 else date(start.year + 1, 1, 1)
        end = min(stichtag, next_start - timedelta(days=1))
        days = (end - day).days + 1
        rate = zinssatz(start, unternehmer, basis)
        parts.append(Abschnitt(day, end, days, rate, betrag * rate / 100 * days / DAYS_PER_YEAR))
        day = end + timedelta(days=1)
    return tuple(parts)


# --- selection -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Lauf:
    stichtag: date
    basis: dict[date, Decimal] | Decimal
    stufen: tuple[int, ...]
    unternehmer: bool


def _stufe_nach_tagen(tage: int, stufen: tuple[int, ...]) -> int:
    return sum(1 for schwelle in stufen if tage >= schwelle)


def _grund(p: Posten, lauf: Lauf) -> str | None:
    """Why an item is not dunned, or None when it is."""
    if p.betrag < 0:
        return "Gutschrift: wird nicht gemahnt; mit offenen Rechnungen des Kunden verrechnen oder auszahlen"
    if p.gesperrt:
        return "Mahnsperre gesetzt (gesperrt): nicht mahnen, Grund mit der Buchhaltung klären"
    if p.faellig is None:
        return "Fälligkeit fehlt: nicht geschätzt, bitte nachtragen"
    tage = (lauf.stichtag - p.faellig).days
    if tage <= 0:
        return f"noch nicht fällig (fällig am {p.faellig:%d.%m.%Y})"
    if tage < lauf.stufen[0]:
        return f"{tage} Tage überfällig, erste Mahnstufe ab {lauf.stufen[0]} Tagen"
    if p.letzte_stufe > len(lauf.stufen):
        return f"letzte_mahnstufe {p.letzte_stufe} gibt es nicht (Stufen 1 bis {len(lauf.stufen)}): Rückfrage"
    if p.letzte_stufe == len(lauf.stufen):
        return "höchste Mahnstufe bereits verschickt: über Inkasso oder Klage entscheidet die Kanzlei"
    erreicht = _stufe_nach_tagen(tage, lauf.stufen)
    if p.letzte_stufe >= erreicht:
        return (f"Mahnstufe {p.letzte_stufe} bereits verschickt; Stufe {p.letzte_stufe + 1} ab "
                f"{lauf.stufen[p.letzte_stufe]} Tagen überfällig")
    return None


def _mahnung(p: Posten, lauf: Lauf, unternehmer: bool) -> Mahnung:
    tage = (lauf.stichtag - p.faellig).days
    erreicht, stufe = _stufe_nach_tagen(tage, lauf.stufen), p.letzte_stufe + 1
    notes = [f"nach Tagen wäre Stufe {erreicht} erreicht; Stufen werden nicht übersprungen"] if stufe < erreicht else []
    pauschale = FLAT_FEE if unternehmer and p.letzte_stufe == 0 else Decimal(0)
    if unternehmer and p.letzte_stufe > 0:
        notes.append("Pauschale nur einmal je Forderung, mit der ersten Mahnung")
    parts = abschnitte(p.betrag, p.faellig, lauf.stichtag, unternehmer, lauf.basis)
    return Mahnung(p, tage, stufe, parts, pauschale, "; ".join(notes), unternehmer)


def _kunde_key(name: str) -> str:
    return " ".join(name.casefold().split())


def kundentyp(raw: str, default: bool) -> bool:
    """True for a business, False for a consumer; an empty cell is ``default``. Raises ValueError."""
    value = raw.strip().casefold()
    if not value:
        return default
    if value not in _KUNDENTYP:
        raise ValueError(f"kundentyp '{raw.strip()}' unbekannt (unternehmer, verbraucher, U oder V): Rückfrage")
    return _KUNDENTYP[value]


def _widersprueche(items: list[Posten], default: bool) -> set[str]:
    """Customers whose items say both business and consumer (an empty cell counts as ``default``)."""
    types: dict[str, set[bool]] = {}
    for p in items:
        try:
            types.setdefault(_kunde_key(p.kunde), set()).add(kundentyp(p.kundentyp, default))
        except ValueError:
            continue
    return {key for key, found in types.items() if key and len(found) > 1}


def _nicht(p: Posten, grund: str) -> dict:
    return {"belegnr": p.belegnr, "kunde": p.kunde or None, "betrag": fmt(p.betrag),
            "faellig": f"{p.faellig:%d.%m.%Y}" if p.faellig else None, "grund": grund}


def auswaehlen(items: list[Posten], lauf: Lauf) -> tuple[list[Mahnung], list[dict]]:
    """Which invoices are dunned in this run, and every other item with its reason."""
    mahnungen, nicht, seen = [], [], set()
    widerspruch = _widersprueche(items, lauf.unternehmer)
    for p in items:
        if p.belegnr.casefold() in seen:
            nicht.append(_nicht(p, "Belegnummer steht doppelt in den offenen Posten: nur der erste Eintrag zählt"))
            continue
        seen.add(p.belegnr.casefold())
        if not p.kunde.strip() and p.betrag > 0:
            nicht.append(_nicht(p, "Kunde fehlt: bitte nachtragen"))
            continue
        if _kunde_key(p.kunde) in widerspruch:
            nicht.append(_nicht(p, "kundentyp widersprüchlich: der Kunde steht als Unternehmer und als Verbraucher "
                                   "in der Liste; alle Posten des Kunden zurückgestellt, Rückfrage"))
            continue
        try:
            unternehmer = kundentyp(p.kundentyp, lauf.unternehmer)
        except ValueError as exc:
            nicht.append(_nicht(p, str(exc)))
            continue
        grund = _grund(p, lauf)
        if grund:
            nicht.append(_nicht(p, grund))
        else:
            mahnungen.append(_mahnung(p, lauf, unternehmer))
    return mahnungen, nicht


# --- result ----------------------------------------------------------------------------------

def _prozent(value: Decimal) -> str:
    return f"{value.quantize(CENT):f}".replace(".", ",")


def _mahnung_data(m: Mahnung) -> dict:
    return {"belegnr": m.posten.belegnr, "faellig": f"{m.posten.faellig:%d.%m.%Y}", "tage_ueberfaellig": m.tage,
            "betrag": fmt(m.posten.betrag), "mahnstufe": m.stufe, "letzte_mahnstufe": m.posten.letzte_stufe,
            "zinsen": fmt(m.zinsen), "pauschale": fmt(m.pauschale), "summe": fmt(m.summe),
            "zinsabschnitte": [{"von": f"{a.von:%d.%m.%Y}", "bis": f"{a.bis:%d.%m.%Y}", "tage": a.tage,
                                "zinssatz": _prozent(a.satz)} for a in m.abschnitte],
            "hinweis": m.hinweis or None}


def _kunden(mahnungen: list[Mahnung]) -> list[dict]:
    groups: dict[str, list[Mahnung]] = {}
    for m in mahnungen:
        groups.setdefault(_kunde_key(m.posten.kunde), []).append(m)
    result = []
    for group in groups.values():
        group = sorted(group, key=lambda m: (m.posten.faellig, m.posten.belegnr))
        result.append({"kunde": group[0].posten.kunde, "unternehmer": group[0].unternehmer,
                       "posten": [_mahnung_data(m) for m in group],
                       "mahnstufe": max(m.stufe for m in group), **_summen(group)})
    return sorted(result, key=lambda k: k["kunde"].casefold())


def _summen(group: list[Mahnung]) -> dict:
    def total(values) -> str:
        return fmt(sum(values, Decimal(0)))
    return {"offen": total(m.posten.betrag for m in group), "zinsen": total(m.zinsen for m in group),
            "pauschalen": total(m.pauschale for m in group), "gesamt": total(m.summe for m in group)}


def _warnungen(basis: dict[date, Decimal] | Decimal, mahnungen: list[Mahnung]) -> list[str]:
    halbjahre = {a.von for m in mahnungen if m.unternehmer for a in m.abschnitte}
    if isinstance(basis, Decimal) and len({_halbjahr(d) for d in halbjahre}) > 1:
        return [f"Ein Basiszinssatz ({_prozent(basis)} %) für mehrere Halbjahre verwendet; ändert er sich, je "
                "Halbjahr angeben, z. B. 01.01.2030=2,03; 01.07.2030=1,53"]
    return []


def stichtag_hinweis(stichtag: date) -> str | None:
    """A sentence when the cut-off date is no bank business day; the interest is not changed."""
    naechster = bankarbeitstag(stichtag)
    if naechster == stichtag:
        return None
    return (f"Der Stichtag {stichtag:%d.%m.%Y} ist kein Bankarbeitstag (Wochenende oder TARGET2-Feiertag); "
            f"Zinsen sind trotzdem bis einschließlich {stichtag:%d.%m.%Y} gerechnet, der nächste Bankarbeitstag "
            f"ist der {naechster:%d.%m.%Y}.")


def _basis_text(basis: dict[date, Decimal] | Decimal) -> str:
    if isinstance(basis, Decimal):
        return f"{_prozent(basis)} %"
    return "; ".join(f"ab {d:%d.%m.%Y} {_prozent(r)} %" for d, r in sorted(basis.items()))


# --- report ----------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "").replace("|", "/")).strip()


def _md_table(header: list[str], rows: list[list[object]]) -> list[str]:
    if not rows:
        return ["Keine."]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _saetze(posten: dict) -> str:
    return " / ".join(f"{a['zinssatz']} % ({a['tage']} T.)" for a in posten["zinsabschnitte"])


def _typ_text(unternehmer: bool) -> str:
    return "Unternehmer" if unternehmer else "Verbraucher"


def _kopf(result: dict) -> list[str]:
    typ = _typ_text(result["unternehmer"])
    kunden = (f"Kundentyp laut Spalte kundentyp, ohne Angabe {typ}." if result["kundentyp_spalte"]
              else f"Kunden sind {typ}.")
    hinweis = " ".join(filter(None, [f"**Nichts ist verschickt.** {HINWEIS}", result["stichtag_hinweis"]]))
    return ["# Mahnvorschlag", "",
            f"Stichtag {result['stichtag']}. {kunden} Basiszinssatz: {result['basiszinssatz']}. "
            f"Mahnstufen ab {result['mahnstufen']} Tagen überfällig.", "",
            hinweis, "", f"Rechtsgrundlage: {RECHTSGRUNDLAGE}", "", "## Zusammenfassung", ""]


def markdown(result: dict) -> str:
    s = result["summen"]
    lines = _kopf(result)
    lines += _md_table(["", "Anzahl", "Betrag"], [
        ["Kunden mit Mahnung", s["kunden"], ""], ["Rechnungen in Mahnung", s["posten"], s["offen"]],
        ["Verzugszinsen", "", s["zinsen"]], ["Pauschalen (§ 458 UGB)", "", s["pauschalen"]],
        ["Gesamt", "", s["gesamt"]], ["Nicht aufgenommen", s["nicht_aufgenommen"], ""]])
    for kunde in result["kunden"]:
        name = _cell(kunde["kunde"])
        typ = f" ({_typ_text(kunde['unternehmer'])})" if result["kundentyp_spalte"] else ""
        lines += ["", f"## {name}{typ} – Mahnstufe {kunde['mahnstufe']}", ""]
        lines += _md_table(["Beleg", "Fällig", "Tage", "Betrag", "Stufe", "Zinssatz p. a.", "Zinsen", "Pauschale",
                            "Summe", "Hinweis"],
                           [[p["belegnr"], p["faellig"], p["tage_ueberfaellig"], p["betrag"], p["mahnstufe"],
                             _saetze(p), p["zinsen"], p["pauschale"], p["summe"], p["hinweis"]]
                            for p in kunde["posten"]])
        lines += ["", f"Summe {name}: offen {kunde['offen']}, Zinsen {kunde['zinsen']}, "
                      f"Pauschalen {kunde['pauschalen']}, gesamt **{kunde['gesamt']}**"]
    lines += ["", "## Nicht aufgenommen", ""]
    lines += _md_table(["Beleg", "Kunde", "Betrag", "Fällig", "Grund"],
                       [[n["belegnr"], n["kunde"], n["betrag"], n["faellig"], n["grund"]]
                        for n in result["nicht_aufgenommen"]])
    if result["warnungen"]:
        lines += ["", "## Warnungen", "", *[f"- {w}" for w in result["warnungen"]]]
    return "\n".join(lines) + "\n"


# --- MCP tool --------------------------------------------------------------------------------

def _lauf(arguments: dict) -> Lauf:
    try:
        stichtag = parse_date(text(arguments.get("stichtag"), "stichtag", limit=20))
    except ValueError as exc:
        raise Fehler(f"stichtag: {exc}") from exc
    unternehmer = arguments.get("kunde_ist_unternehmer", True)
    if not isinstance(unternehmer, bool):
        raise Fehler("kunde_ist_unternehmer ist true oder false.")
    basis = basiszinssaetze(arguments.get("basiszinssatz"))
    return Lauf(stichtag, basis, mahnstufen(arguments.get("mahnstufen")), unternehmer)


def _ziel(folder: Path) -> Path:
    target = folder / MD_NAME
    inside(folder, target)
    if target.is_symlink():
        raise Fehler(f"{MD_NAME} ist ein Link; abgebrochen.")
    return target


def tool(arguments: dict) -> dict:
    """``mahnvorschlag``: select, compute interest and fee, write mahnvorschlag.md. Sends nothing."""
    lauf = _lauf(arguments)
    source = datei(arguments, "offene_posten", ".csv", MAX_BYTES)
    target = _ziel(source.parent)
    items, warnungen = offene_posten(source.name, read_text(source))
    mahnungen, nicht = auswaehlen(items, lauf)
    result = {"hinweis": HINWEIS, "rechtsgrundlage": RECHTSGRUNDLAGE, "stichtag": f"{lauf.stichtag:%d.%m.%Y}",
              "stichtag_hinweis": stichtag_hinweis(lauf.stichtag), "unternehmer": lauf.unternehmer,
              "kundentyp_spalte": any(p.kundentyp.strip() for p in items), "basiszinssatz": _basis_text(lauf.basis),
              "mahnstufen": ", ".join(str(d) for d in lauf.stufen), "kunden": _kunden(mahnungen),
              "summen": {"kunden": len({_kunde_key(m.posten.kunde) for m in mahnungen}),
                         "posten": len(mahnungen), "nicht_aufgenommen": len(nicht), **_summen(mahnungen)},
              "nicht_aufgenommen": nicht, "warnungen": warnungen + _warnungen(lauf.basis, mahnungen)}
    target.write_text(markdown(result), encoding="utf-8")
    result["mahnvorschlag_md"] = str(target)
    return result
