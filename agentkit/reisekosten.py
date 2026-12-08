"""Travel expenses of employees on domestic business trips, computed exactly under Austrian law.

Input is a CSV ``person;beginn;ende;ziel`` with the optional columns
``km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land;belegnr``. Per trip the module computes
the tax-free maximum amounts of

- Tagesgeld (§ 26 Z 4 lit b EStG 1988): only for trips longer than three hours, one twelfth per
  started hour, the full amount for 24 hours (or per calendar day when the employer settles by
  calendar days), reduced per paid lunch or dinner (LStR 2002 Rz 724), never below zero;
- Nächtigungsgeld (§ 26 Z 4 lit c EStG 1988): the flat amount only without a receipt; with a
  receipt the actual costs are reimbursed and booked from the hotel invoice;
- Kilometergeld (§ 26 Z 4 lit a EStG 1988 with § 10 Abs. 3 and 4 RGV) for a car, with the surcharge
  per passenger, tax-free up to 30 000 km per person and calendar year (Kilometergeldverordnung,
  BGBl. II Nr. 289/2024; only the trips in the file count).

The rates live in one table with their start dates (``SAETZE``). Whatever is unclear - a missing
time, a trip across a rate change, a destination abroad, meals that cannot be assigned to a
period - becomes an open point and is never estimated. The result is ``reisekosten.md`` and, with
the accounts of the office, ``reisebuchungen.csv`` in the BMD import format, checked with
the same check as ``bmd_import_pruefen``. Nothing is paid out.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import bmd
from .abstimmung import fmt
from .mcp import Fehler, text
from .tabellen import datei, match_date, parse_any_amount, read_table, read_text

CENT = Decimal("0.01")
MINUTES_PER_HOUR, MINUTES_PER_DAY = 60, 1440
MIN_MINUTES = 3 * MINUTES_PER_HOUR          # "länger als drei Stunden"
TWELFTHS = 12
MAX_MEALS_PER_PERIOD = 2                    # Mittag- und Abendessen
MAX_TRIP_DAYS, MAX_PASSENGERS, MAX_KM = 366, 8, Decimal(100000)
MAX_ROWS, MAX_BYTES = 2000, 2_000_000
MD_NAME, CSV_NAME = "reisekosten.md", "reisebuchungen.csv"
REQUIRED = ("person", "beginn", "ende", "ziel")
OPTIONAL = ("km", "mitfahrer", "naechtigung_belegt", "mahlzeiten_gestellt", "land", "belegnr")
KONTEN = ("taggeld", "naechtigung", "kilometergeld", "gegenkonto", "buchsymbol")
ABRECHNUNG = {"24h": "24-Stunden-Regel", "kalendertag": "Kalendertage"}
_YES, _NO = {"ja", "j", "x", "1", "true", "wahr", "yes"}, {"nein", "n", "0", "false", "falsch", "no"}
_INLAND = {"at", "aut", "österreich", "oesterreich", "austria", "inland"}
_ABROAD_NAMES = re.compile(
    r"\b(deutschland|schweiz|italien|slowenien|ungarn|tschechien|slowakei|kroatien|frankreich|liechtenstein|"
    r"polen|spanien|niederlande|belgien|luxemburg|dänemark|schweden|norwegen|finnland|irland|portugal|"
    r"griechenland|rumänien|bulgarien|serbien|bosnien|montenegro|albanien|türkei|großbritannien|"
    r"england|usa|ausland)\b", re.IGNORECASE)
_ABROAD_CODE = re.compile(r"(?:,|\()\s*(?!AT\b)[A-Z]{2}\s*\)?\s*$")
_TIME_PATTERNS = ("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M")
_ACCOUNT = re.compile(r"^\d{1,9}$")
_SYMBOL = re.compile(r"^[A-Za-z0-9]{1,10}$")
AUSGEZAHLT = "Nichts ist ausgezahlt."
HINWEIS = (AUSGEZAHLT + " Die Beträge sind die steuerfreien Höchstbeträge; was tatsächlich ersetzt "
           "wird, legt der Arbeitgeber fest, und ein Mensch gibt die Auszahlung frei.")


@dataclass(frozen=True)
class Saetze:
    """Rates in force for trips starting on or after ``ab``."""
    ab: date
    taggeld: Decimal
    naechtigung: Decimal
    km: Decimal
    mitfahrer: Decimal
    mahlzeit: Decimal
    km_grenze: Decimal
    quelle: str


SAETZE = (
    Saetze(date(2023, 1, 1), Decimal("26.40"), Decimal(15), Decimal("0.42"), Decimal("0.05"), Decimal("13.20"),
           Decimal(30000),
           "§ 26 Z 4 lit b und c EStG 1988 idF BGBl. I Nr. 108/2022; § 10 Abs. 3 und 4 RGV idF "
           "BGBl. I Nr. 205/2022; LStR 2002 Rz 724 (bis 2024: 13,20 Euro)"),
    Saetze(date(2025, 1, 1), Decimal(30), Decimal(17), Decimal("0.50"), Decimal("0.15"), Decimal(15),
           Decimal(30000),
           "§ 26 Z 4 lit b und c EStG 1988 idF BGBl. I Nr. 144/2024; § 10 Abs. 3 und 4 RGV idF "
           "BGBl. I Nr. 144/2024 und BGBl. I Nr. 26/2025; LStR 2002 Rz 724; Jahresgrenze "
           "Kilometergeldverordnung BGBl. II Nr. 289/2024 § 5 Abs. 1"),
)


def saetze_am(day: date) -> Saetze | None:
    """The rates in force on ``day``; None before the first known start date."""
    found = [s for s in SAETZE if s.ab <= day]
    return found[-1] if found else None


@dataclass(frozen=True)
class Reise:
    zeile: str
    nr: int
    person: str
    ziel: str
    beginn: datetime
    ende: datetime
    km: Decimal
    mitfahrer: int
    naechtigung_belegt: bool | None
    mahlzeiten: str
    belegnr: str


@dataclass(frozen=True)
class Abschnitt:
    """One Tagesgeld period: label, minutes, twelfths, amount before and after the meal reduction."""
    text: str
    minuten: int
    zwoelftel: int
    brutto: Decimal
    kuerzung: Decimal

    @property
    def betrag(self) -> Decimal:
        return self.brutto - self.kuerzung


class Offen(ValueError):
    """A trip that cannot be computed without a question; the message is the open point."""


def _cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


# --- reading ---------------------------------------------------------------------------------

def zeitpunkt(raw: str, column: str) -> datetime:
    value = " ".join(raw.split())
    for pattern in _TIME_PATTERNS:
        try:
            return datetime.strptime(value, pattern)
        except ValueError:
            continue
    if match_date(value):
        raise Offen(f"{column}: Uhrzeit fehlt ('{raw}'); ohne Uhrzeit wird das Taggeld nicht geschätzt")
    raise Offen(f"{column}: '{raw}' ist kein Zeitpunkt wie 04.03.2030 07:30")


def _ja_nein(raw: str) -> bool | None:
    value = raw.strip().casefold()
    if not value:
        return None
    if value in _YES | _NO:
        return value in _YES
    raise Offen(f"naechtigung_belegt: '{raw}' ist weder ja noch nein")


def _km(raw: str) -> Decimal:
    try:
        value = parse_any_amount(raw) if raw.strip() else Decimal(0)
    except ValueError as exc:
        raise Offen(f"km: '{raw}' ist keine Kilometerzahl wie 182, 182,5 oder 1.250") from exc
    if not 0 <= value <= MAX_KM:
        raise Offen(f"km: '{raw}' liegt nicht zwischen 0 und {MAX_KM}")
    return value


def _mitfahrer(raw: str) -> int:
    value = raw.strip() or "0"
    if not value.isdigit() or int(value) > MAX_PASSENGERS:
        raise Offen(f"mitfahrer: '{raw}' ist keine Anzahl zwischen 0 und {MAX_PASSENGERS}")
    return int(value)


def auslandsziel(ziel: str, land: str) -> bool:
    """Abroad by the column ``land`` or by a country name or code in ``ziel`` (``München, DE``)."""
    if land.strip():
        return land.strip().casefold() not in _INLAND
    return bool(_ABROAD_NAMES.search(ziel) or _ABROAD_CODE.search(ziel))


def reise(row: dict) -> Reise:
    """One row as a trip; raises ``Offen`` with the reason when it cannot be computed."""
    if not row["person"]:
        raise Offen("person fehlt")
    if auslandsziel(row["ziel"], row.get("land", "")):
        raise Offen("Auslandsziel: Auslandsreisesätze werden nicht unterstützt (keine amtliche Tabelle "
                    "beigelegt); bitte von Hand nach § 26 Z 4 lit d und e EStG abrechnen")
    beginn, ende = zeitpunkt(row["beginn"], "beginn"), zeitpunkt(row["ende"], "ende")
    if ende <= beginn or (ende - beginn).days >= MAX_TRIP_DAYS:
        raise Offen(f"ende liegt nicht nach beginn oder mehr als {MAX_TRIP_DAYS} Tage danach")
    km, mitfahrer = _km(row.get("km", "")), _mitfahrer(row.get("mitfahrer", ""))
    if mitfahrer and not km:
        raise Offen("mitfahrer ohne km angegeben")
    nr = int(row["_zeile"].rsplit(" ", 1)[1])
    return Reise(row["_zeile"], nr, row["person"], row["ziel"], beginn, ende, km, mitfahrer,
                 _ja_nein(row.get("naechtigung_belegt", "")), row.get("mahlzeiten_gestellt", "").strip(),
                 row.get("belegnr", "") or f"RK-{nr}")


def tabelle(name: str, content: str) -> list[dict]:
    rows, problems = read_table(name, content.lstrip("﻿"), REQUIRED, OPTIONAL)
    if problems:
        raise Fehler(problems[0])
    if len(rows) > MAX_ROWS:
        raise Fehler(f"{name}: mehr als {MAX_ROWS} Zeilen")
    return rows


# --- Tagesgeld -------------------------------------------------------------------------------

def _zwoelftel(minuten: int) -> int:
    return min(TWELFTHS, math.ceil(minuten / MINUTES_PER_HOUR))


def perioden(beginn: datetime, ende: datetime, abrechnung: str) -> list[tuple[datetime, int]]:
    """Start and minutes of every Tagesgeld period: 24 hours from the start, or calendar days."""
    parts, start = [], beginn
    while start < ende:
        if abrechnung == "24h":
            stop = min(ende, start + timedelta(days=1))
        else:
            stop = min(ende, datetime.combine(start.date() + timedelta(days=1), datetime.min.time()))
        parts.append((start, int((stop - start).total_seconds() // 60)))
        start = stop
    return parts


def mahlzeiten(raw: str, anzahl: int) -> tuple[int, ...]:
    """Paid lunches and dinners per period: ``1`` for a single period or ``1/0/2`` for each."""
    values = [v.strip() for v in raw.split("/")] if raw else ["0"]
    if not all(v.isdigit() and int(v) <= MAX_MEALS_PER_PERIOD for v in values):
        raise Offen(f"mahlzeiten_gestellt: '{raw}' ist keine Anzahl Mittag-/Abendessen von 0 bis "
                    f"{MAX_MEALS_PER_PERIOD} je Abschnitt (z. B. 1 oder 1/0)")
    counts = tuple(int(v) for v in values)
    if len(counts) == 1 and not counts[0]:
        return (0,) * anzahl
    if len(counts) != anzahl:
        raise Offen(f"mahlzeiten_gestellt: {len(counts)} Angabe(n) für {anzahl} Taggeld-Abschnitte; je Abschnitt "
                    "angeben (z. B. 1/0), sonst ist die Kürzung nicht eindeutig")
    return counts


def taggeld(r: Reise, abrechnung: str, s: Saetze) -> tuple[list[Abschnitt], list[str], list[str]]:
    """Tagesgeld periods, notes and the open points of the trip (short calendar days)."""
    parts = perioden(r.beginn, r.ende, abrechnung)
    if sum(m for _, m in parts) <= MIN_MINUTES:
        return [], ["nicht länger als 3 Stunden: kein Taggeld (§ 26 Z 4 lit b EStG)"], []
    meals = mahlzeiten(r.mahlzeiten, len(parts))
    result, offen = [], []
    for (start, minuten), meal in zip(parts, meals):
        twelfths = _zwoelftel(minuten)
        if abrechnung == "kalendertag" and len(parts) > 1 and minuten <= MIN_MINUTES:
            offen.append(f"Kalendertag {start:%d.%m.%Y} mit nur {minuten} Minuten: Taggeld dafür nicht angesetzt, "
                         "Regel des Kollektivvertrags prüfen")
            twelfths = 0
        brutto = _cent(s.taggeld * twelfths / TWELFTHS)
        label = f"{start:%d.%m.%Y %H:%M} ({minuten // 60} h {minuten % 60:02d} min)"
        result.append(Abschnitt(label, minuten, twelfths, brutto, min(brutto, meal * s.mahlzeit)))
    return result, [], offen


# --- one trip --------------------------------------------------------------------------------

def _naechtigung(r: Reise, s: Saetze) -> tuple[int, Decimal, list[str], list[str]]:
    """Nights, flat amount, notes and open points."""
    if r.naechtigung_belegt is None:
        return 0, Decimal(0), [], []
    naechte = (r.ende.date() - r.beginn.date()).days
    if not naechte:
        return 0, Decimal(0), [], ["Nächtigung angegeben, aber Beginn und Ende am selben Tag: Rückfrage"]
    if r.naechtigung_belegt:
        return naechte, Decimal(0), [f"{naechte} Nächtigung(en) laut Beleg: tatsächliche Kosten aus der "
                                     "Hotelrechnung, nicht pauschal"], []
    return naechte, naechte * s.naechtigung, [], []


def _kilometergeld(r: Reise, s: Saetze, bisher: Decimal) -> tuple[Decimal, Decimal, list[str]]:
    """Tax-free kilometres, Kilometergeld and the open point when the yearly limit is passed."""
    frei = max(Decimal(0), min(r.km, s.km_grenze - bisher))
    offen = []
    if frei < r.km:
        offen.append(f"Jahresgrenze {fmt_km(s.km_grenze)} km im Kalenderjahr überschritten: "
                     f"{fmt_km(r.km - frei)} km nicht steuerfrei, nicht im Buchungsvorschlag (Lohnverrechnung)")
    return frei, _cent(frei * (s.km + r.mitfahrer * s.mitfahrer)), offen


def fmt_km(value: Decimal) -> str:
    """Kilometres as ``30.000`` or ``182,5``."""
    whole, _, fraction = f"{value.normalize():f}".partition(".")
    return f"{int(whole):,}".replace(",", ".") + (f",{fraction}" if fraction else "")


def _zeitraum_offen(r: Reise, jahr: int | None) -> str | None:
    s_beginn, s_ende = saetze_am(r.beginn.date()), saetze_am(r.ende.date())
    if jahr is not None and r.beginn.year != jahr:
        return f"Reise beginnt nicht im Jahr {jahr}"
    if s_beginn is None:
        return f"für Reisen vor {SAETZE[0].ab:%d.%m.%Y} sind keine Sätze hinterlegt"
    if s_beginn != s_ende:
        return (f"Reise über eine Satzänderung ({s_ende.ab:%d.%m.%Y}): Sätze nicht eindeutig, von Hand "
                "abrechnen")
    return None


def berechnen(r: Reise, abrechnung: str, bisher: Decimal) -> dict:
    """The computed trip; raises ``Offen`` when it cannot be computed."""
    s = saetze_am(r.beginn.date())
    abschnitte, notes_t, offen = taggeld(r, abrechnung, s)
    naechte, naechtigung, notes, offen_n = _naechtigung(r, s)
    km_frei, km_geld, offen_km = _kilometergeld(r, s, bisher)
    tg = sum((a.betrag for a in abschnitte), Decimal(0))
    return {"reise": r, "saetze": s, "abschnitte": abschnitte, "taggeld": tg,
            "kuerzung": sum((a.kuerzung for a in abschnitte), Decimal(0)),
            "zwoelftel": sum(a.zwoelftel for a in abschnitte), "naechte": naechte, "naechtigung": naechtigung,
            "km_frei": km_frei, "kilometergeld": km_geld, "steuerfrei": tg + naechtigung + km_geld,
            "hinweise": notes_t + notes, "offen": offen + offen_n + offen_km}


# --- all trips -------------------------------------------------------------------------------

def _offen(row: dict, grund: str, berechnet: bool) -> dict:
    return {"zeile": row["_zeile"], "person": row.get("person") or None, "ziel": row.get("ziel") or None,
            "grund": grund, "berechnet": berechnet}


def _keine_ueberschneidung(r: Reise, vorher: Reise | None) -> None:
    """A trip overlapping the person's previous computed trip (often a duplicate row) is an open point."""
    if vorher is not None and r.beginn < vorher.ende:
        raise Offen(f"überschneidet sich mit {vorher.zeile} derselben Person (doppelte Zeile?): Taggeld nicht "
                    "doppelt angesetzt, Rückfrage")


def auswerten(rows: list[dict], abrechnung: str, jahr: int | None) -> tuple[list[dict], list[dict]]:
    """Computed trips in chronological order and every open point."""
    reisen, offen = [], []
    for row in rows:
        try:
            r = reise(row)
            grund = _zeitraum_offen(r, jahr)
            if grund:
                raise Offen(grund)
            reisen.append(r)
        except Offen as exc:
            offen.append(_offen(row, str(exc), False))
    computed, km_used, last = [], {}, {}
    for r in sorted(reisen, key=lambda r: (r.beginn, r.nr)):
        name = " ".join(r.person.casefold().split())
        key = (name, r.beginn.year)
        try:
            _keine_ueberschneidung(r, last.get(name))
            trip = berechnen(r, abrechnung, km_used.get(key, Decimal(0)))
        except Offen as exc:
            offen.append(_offen({"_zeile": r.zeile, "person": r.person, "ziel": r.ziel}, str(exc), False))
            continue
        km_used[key] = km_used.get(key, Decimal(0)) + r.km
        last[name] = r
        computed.append(trip)
        offen += [_offen({"_zeile": r.zeile, "person": r.person, "ziel": r.ziel}, g, True) for g in trip["offen"]]
    return computed, offen


def _trip_data(t: dict) -> dict:
    r = t["reise"]
    return {"zeile": r.zeile, "belegnr": r.belegnr, "ziel": r.ziel, "beginn": f"{r.beginn:%d.%m.%Y %H:%M}",
            "ende": f"{r.ende:%d.%m.%Y %H:%M}", "dauer": _dauer(r), "zwoelftel": t["zwoelftel"],
            "taggeld_abschnitte": [{"beginn": a.text, "zwoelftel": a.zwoelftel, "betrag": fmt(a.brutto),
                                    "kuerzung": fmt(a.kuerzung)} for a in t["abschnitte"]],
            "taggeld": fmt(t["taggeld"]), "mahlzeiten_kuerzung": fmt(t["kuerzung"]), "naechte": t["naechte"],
            "naechtigung_belegt": r.naechtigung_belegt, "naechtigungsgeld": fmt(t["naechtigung"]),
            "km": fmt_km(r.km), "km_steuerfrei": fmt_km(t["km_frei"]), "mitfahrer": r.mitfahrer,
            "kilometergeld": fmt(t["kilometergeld"]), "steuerfrei": fmt(t["steuerfrei"]),
            "saetze_ab": f"{t['saetze'].ab:%d.%m.%Y}", "hinweise": t["hinweise"] + t["offen"]}


def _dauer(r: Reise) -> str:
    minutes = int((r.ende - r.beginn).total_seconds() // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"


def _summen(trips: list[dict]) -> dict:
    def total(key: str) -> str:
        return fmt(sum((t[key] for t in trips), Decimal(0)))
    return {"anzahl": len(trips), "taggeld": total("taggeld"), "naechtigungsgeld": total("naechtigung"),
            "kilometergeld": total("kilometergeld"), "steuerfrei": total("steuerfrei")}


def personen(trips: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for t in trips:
        groups.setdefault(" ".join(t["reise"].person.casefold().split()), []).append(t)
    return sorted(({"person": g[0]["reise"].person, "reisen": [_trip_data(t) for t in g], **_summen(g)}
                   for g in groups.values()), key=lambda p: p["person"].casefold())


# --- booking proposal ------------------------------------------------------------------------

def kontenplan(value: object) -> dict | None:
    """``taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO``,
    optional ``steuercode=``; None when not given. Accounts come from the office, never a default."""
    if value is None:
        return None
    raw = text(value, "konten", limit=500)
    spec = {}
    for part in filter(None, (p.strip() for p in raw.split(";"))):
        key, _, val = part.partition("=")
        spec[key.strip().lower()] = val.strip()
    unknown = set(spec) - set(KONTEN) - {"steuercode"}
    missing = [k for k in KONTEN if not spec.get(k)]
    if unknown or missing:
        raise Fehler(f"konten: {', '.join(missing or sorted(unknown))} fehlt oder ist unbekannt; angeben wie "
                     "taggeld=7360; naechtigung=7365; kilometergeld=7340; gegenkonto=3640; buchsymbol=SO")
    for key in ("taggeld", "naechtigung", "kilometergeld", "gegenkonto"):
        if not _ACCOUNT.match(spec[key]):
            raise Fehler(f"konten: {key}={spec[key]} ist keine Kontonummer")
    if not _SYMBOL.match(spec["buchsymbol"]) or not re.fullmatch(r"[A-Za-z0-9]{0,10}", spec.get("steuercode", "")):
        raise Fehler("konten: buchsymbol und steuercode nur Buchstaben und Ziffern, höchstens 10 Zeichen")
    return {**spec, "steuercode": spec.get("steuercode", "")}


def _buchungstext(art: str, r: Reise) -> str:
    return re.sub(r"[;\r\n]+", " ", f"{art} {r.person} {r.ziel}")[:60].strip()


def buchungszeilen(trips: list[dict], konten: dict) -> list[list[str]]:
    rows = []
    for t in trips:
        r = t["reise"]
        for art, key, amount in (("Taggeld", "taggeld", t["taggeld"]), ("Nächtigung", "naechtigung", t["naechtigung"]),
                                 ("Kilometergeld", "kilometergeld", t["kilometergeld"])):
            if amount > 0:
                rows.append(["0", konten[key], konten["gegenkonto"], r.belegnr, f"{r.ende:%d.%m.%Y}",
                             konten["buchsymbol"], "1", "0", konten["steuercode"], fmt(amount), "0,00",
                             _buchungstext(art, r)])
    return rows


def buchungen_csv(rows: list[list[str]]) -> str:
    return "\n".join(";".join(row) for row in [list(bmd.REQUIRED), *rows]) + "\n"


# --- report ----------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return re.sub(r"\s+", " ", str("" if value is None else value).replace("|", "/")).strip()


def _md_table(header: list[str], rows: list[list[object]]) -> list[str]:
    if not rows:
        return ["Keine."]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _naechtigung_text(t: dict) -> str:
    if t["naechtigung_belegt"] is True:
        return f"{t['naechte']} laut Beleg"
    return f"{t['naechte']} × pauschal = {t['naechtigungsgeld']}" if t["naechte"] else "–"


def markdown(result: dict) -> str:
    s = result["summen"]
    lines = ["# Reisekosten", "", f"Abrechnung des Taggelds nach {result['abrechnung']}. "
             f"{'Jahr ' + str(result['jahr']) + '. ' if result['jahr'] else ''}Nur Inlandsreisen.", "",
             f"**{AUSGEZAHLT}**{HINWEIS[len(AUSGEZAHLT):]}", "", "Rechtsgrundlage: " + result["rechtsgrundlage"], "",
             "## Zusammenfassung", ""]
    lines += _md_table(["", "Betrag"], [["Reisen berechnet", s["anzahl"]], ["Taggeld", s["taggeld"]],
                                        ["Nächtigungsgeld pauschal", s["naechtigungsgeld"]],
                                        ["Kilometergeld", s["kilometergeld"]], ["Summe steuerfrei", s["steuerfrei"]],
                                        ["Offene Punkte", len(result["offene_punkte"])]])
    for p in result["personen"]:
        lines += ["", f"## {_cell(p['person'])}", ""]
        lines += _md_table(["Beleg", "Ziel", "Beginn", "Ende", "Dauer", "Zwölftel", "Kürzung Mahlzeiten", "Taggeld",
                            "Nächte", "km (Mitfahrer)", "Kilometergeld", "Steuerfrei", "Hinweis"],
                           [[t["belegnr"], t["ziel"], t["beginn"], t["ende"], t["dauer"], t["zwoelftel"],
                             t["mahlzeiten_kuerzung"], t["taggeld"], _naechtigung_text(t),
                             f"{t['km']} ({t['mitfahrer']})", t["kilometergeld"], t["steuerfrei"],
                             "; ".join(t["hinweise"])] for t in p["reisen"]])
        lines += ["", f"Summe steuerfrei {_cell(p['person'])}: Taggeld {p['taggeld']}, Nächtigungsgeld "
                      f"{p['naechtigungsgeld']}, Kilometergeld {p['kilometergeld']}, gesamt **{p['steuerfrei']}**"]
    lines += ["", "## Offene Punkte", ""]
    lines += _md_table(["Zeile", "Person", "Ziel", "Grund", "Berechnet"],
                       [[o["zeile"], o["person"], o["ziel"], o["grund"], "ja" if o["berechnet"] else "nein"]
                        for o in result["offene_punkte"]])
    lines += ["", "## Buchungsvorschlag", "", result["buchungen"]["text"]]
    return "\n".join(lines) + "\n"


# --- MCP tool --------------------------------------------------------------------------------

def _jahr(value: object) -> int | None:
    if value is None:
        return None
    raw = str(value).strip() if isinstance(value, (int, str)) and not isinstance(value, bool) else ""
    if not raw.isdigit() or not 2000 <= int(raw) <= 2100:
        raise Fehler("jahr: ein Kalenderjahr wie 2030")
    return int(raw)


def _abrechnung(value: object) -> str:
    raw = "24h" if value is None else text(value, "abrechnung", limit=20).strip().lower()
    if raw not in ABRECHNUNG:
        raise Fehler("abrechnung: '24h' (Standard, 24-Stunden-Regel) oder 'kalendertag'")
    return raw


def _ziel(folder: Path, name: str) -> Path:
    target = folder / name
    if target.is_symlink():
        raise Fehler(f"{name} ist ein Link; abgebrochen.")
    return target


def _buchungen(trips: list[dict], konten: dict | None, target: Path) -> dict:
    """Write and check the booking proposal; without accounts or amounts no file (an old one is removed)."""
    rows = buchungszeilen(trips, konten) if konten else []
    if not rows:
        target.unlink(missing_ok=True)
        reason = ("Konten der Kanzlei fehlen (Argument konten): kein Buchungsvorschlag geschrieben, Konten nie "
                  "geraten" if konten is None else "keine Beträge zu buchen")
        return {"datei": None, "zeilen": 0, "passed": None, "problems": [], "text": reason}
    content = buchungen_csv(rows)
    check = bmd.check_import(content)
    target.write_text(content, encoding="utf-8")
    state = "bestanden" if not check["problems"] else "NICHT bestanden"
    return {"datei": str(target), "zeilen": len(rows), "passed": not check["problems"], "problems": check["problems"],
            "text": f"{target.name}: {len(rows)} Zeilen, Summe {check['betrag_summe']}, Prüfung wie "
                    f"bmd_import_pruefen {state}. Gebucht sind nur steuerfreie Beträge; Nächtigungen laut Beleg "
                    "kommen mit der Hotelrechnung."}


def tool(arguments: dict) -> dict:
    """``reisekosten_berechnen``: compute every trip, write reisekosten.md and the booking proposal."""
    jahr, abrechnung = _jahr(arguments.get("jahr")), _abrechnung(arguments.get("abrechnung"))
    konten = kontenplan(arguments.get("konten"))
    source = datei(arguments, "reisen", ".csv", MAX_BYTES)
    md_target, csv_target = _ziel(source.parent, MD_NAME), _ziel(source.parent, CSV_NAME)
    trips, offen = auswerten(tabelle(source.name, read_text(source)), abrechnung, jahr)
    if konten is None:
        offen.append({"zeile": None, "person": None, "ziel": None, "berechnet": True,
                      "grund": "Konten der Kanzlei fehlen: Buchungsvorschlag erst mit Kontenplan"})
    used = sorted({t["saetze"] for t in trips}, key=lambda s: s.ab) or [SAETZE[-1]]
    result = {"hinweis": HINWEIS, "abrechnung": ABRECHNUNG[abrechnung], "jahr": jahr,
              "rechtsgrundlage": " | ".join(_saetze_text(s) for s in used), "personen": personen(trips),
              "summen": _summen(trips), "offene_punkte": offen,
              "buchungen": _buchungen(trips, konten, csv_target)}
    md_target.write_text(markdown(result), encoding="utf-8")
    result["reisekosten_md"] = str(md_target)
    return result


def _saetze_text(s: Saetze) -> str:
    return (f"ab {s.ab:%d.%m.%Y}: Taggeld {fmt(s.taggeld)} je 24 h (ein Zwölftel je angefangene Stunde, nur über "
            f"3 h), Kürzung {fmt(s.mahlzeit)} je bezahltem Mittag- oder Abendessen, Nächtigungsgeld pauschal "
            f"{fmt(s.naechtigung)} ohne Beleg, Kilometergeld {fmt(s.km)} je km plus {fmt(s.mitfahrer)} je Mitfahrer "
            f"und km, steuerfrei bis {fmt_km(s.km_grenze)} km je Person und Kalenderjahr ({s.quelle})")
