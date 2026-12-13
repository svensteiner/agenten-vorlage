"""Travel expenses of employees on business trips in Austria and abroad, computed exactly under Austrian law.

Input is a CSV ``person;beginn;ende;ziel`` with the optional columns
``km;mitfahrer;naechtigung_belegt;mahlzeiten_gestellt;land;grenze_hin;grenze_zurueck;grenzort;belegnr``.
Per trip the module computes the tax-free maximum amounts of

- Tagesgeld for domestic trips (§ 26 Z 4 lit b EStG 1988, LStR 2002 Rz 722-724): only for trips
  longer than three hours, one twelfth per started hour, the full amount for 24 hours (or per
  calendar day when the employer settles by calendar days), reduced by a fixed amount per paid lunch
  or dinner, never below zero;
- Tagesgeld for trips abroad (§ 26 Z 4 lit d EStG 1988, LStR 2002 Rz 725-729): from the border
  crossing (for flights: departure from and arrival at the Austrian airport) the rate of the
  destination country in twelfths, only when the stay abroad is longer than three hours; the rest of
  the total twelfths at the domestic rate; two paid meals in a period leave a third of the rate;
- Nächtigungsgeld (§ 26 Z 4 lit c and e EStG 1988): the flat amount only without a receipt, abroad
  the rate of the destination; with a receipt the actual costs are booked from the hotel invoice;
- Kilometergeld (§ 26 Z 4 lit a EStG 1988 with § 10 Abs. 3 and 4 RGV) for a car, with the surcharge
  per passenger, tax-free up to the amount of 30 000 km at the car rate per person and calendar year
  (LStR 2002 Rz 711; the passenger surcharge does not raise that limit; only the trips in the file
  count).

The rates live in ``reisekosten_saetze`` (domestic in ``SAETZE`` with their start dates, abroad in the
official table ``skills/reisekosten/auslandssaetze.csv``), the report and the booking proposal in
``reisekosten_ausgabe``. Whatever is unclear - a missing time, a missing
border crossing, a country without a rate, a possible border town, a trip across a rate change,
meals that cannot be assigned to a period - becomes an open point and is never estimated. The result
is ``reisekosten.md`` and, with the accounts of the office, ``reisebuchungen.csv`` in the BMD
import format, checked with the same check as ``bmd_import_pruefen``. Nothing is paid out.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .abstimmung import fmt
from .mcp import Fehler, inside, text
from .reisekosten_ausgabe import HINWEIS, buchungen_schreiben, kontenplan, markdown, personen, rechtsgrundlage, summen
from .reisekosten_saetze import (INLAND, SAETZE, Auslandssatz, Offen, Saetze, auslandssatz, fmt_km, land_code,
                                 saetze_am)
from .tabellen import datei, match_date, parse_any_amount, read_table, read_text

# Re-exported: the tests and older callers reach these through ``reisekosten``.
from .reisekosten_ausgabe import buchungen_csv as buchungen_csv, buchungszeilen as buchungszeilen
from .reisekosten_saetze import auslandssaetze as auslandssaetze

CENT = Decimal("0.01")
MINUTES_PER_HOUR, MINUTES_PER_DAY = 60, 1440
MIN_MINUTES = 3 * MINUTES_PER_HOUR          # "länger als drei Stunden"
TWELFTHS = 12
MAX_MEALS_PER_PERIOD = 2                    # Mittag- und Abendessen
FULL_BOARD = 2                              # LStR Rz 729: zwei Geschäftsessen -> ein Drittel
MAX_TRIP_DAYS, MAX_PASSENGERS, MAX_KM = 366, 8, Decimal(100000)
MAX_ROWS, MAX_BYTES = 2000, 2_000_000
MD_NAME, CSV_NAME = "reisekosten.md", "reisebuchungen.csv"
REQUIRED = ("person", "beginn", "ende", "ziel")
OPTIONAL = ("km", "mitfahrer", "naechtigung_belegt", "mahlzeiten_gestellt", "land", "grenze_hin", "grenze_zurueck",
            "grenzort", "belegnr")
ABRECHNUNG = {"24h": "24-Stunden-Regel", "kalendertag": "Kalendertage"}
_YES, _NO = {"ja", "j", "x", "1", "true", "wahr", "yes"}, {"nein", "n", "0", "false", "falsch", "no"}
_ABROAD_NAMES = re.compile(
    r"\b(deutschland|schweiz|italien|slowenien|ungarn|tschechien|slowakei|kroatien|frankreich|liechtenstein|"
    r"polen|spanien|niederlande|belgien|luxemburg|dänemark|schweden|norwegen|finnland|irland|portugal|"
    r"griechenland|rumänien|bulgarien|serbien|bosnien|montenegro|albanien|türkei|großbritannien|"
    r"england|usa|ausland)\b", re.IGNORECASE)
_ABROAD_CODE = re.compile(r"(?:,|\()\s*(?!AT\b)[A-Z]{2}\s*\)?\s*$")
_TIME_PATTERNS = ("%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M")


@dataclass(frozen=True)
class Ausland:
    """Destination country and the border crossings (for flights: departure and arrival in Austria)."""
    land: str
    hin: datetime
    zurueck: datetime
    grenzort: bool | None

    @property
    def minuten(self) -> int:
        return int((self.zurueck - self.hin).total_seconds() // 60)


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
    ausland: Ausland | None = None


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


def _ja_nein(raw: str, column: str = "naechtigung_belegt") -> bool | None:
    value = raw.strip().casefold()
    if not value:
        return None
    if value in _YES | _NO:
        return value in _YES
    raise Offen(f"{column}: '{raw}' ist weder ja noch nein")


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
        return land.strip().casefold() not in INLAND
    return bool(_ABROAD_NAMES.search(ziel) or _ABROAD_CODE.search(ziel))


def _ausland(row: dict, beginn: datetime, ende: datetime) -> Ausland | None:
    """The trip abroad of the row, None for a domestic trip; raises ``Offen`` when a fact is missing."""
    land = row.get("land", "")
    if not auslandsziel(row["ziel"], land):
        return None
    if not land.strip():
        raise Offen("Auslandsziel: Spalte land fehlt (z. B. DE); ohne Land wird kein Auslandssatz angesetzt")
    code = land_code(land)
    if code is None:
        raise Offen(f"Auslandsziel {land.strip()}: Land nicht in der Tabelle der Auslandsreisesätze "
                    "(auslandssaetze.csv); von Hand nach § 26 Z 4 lit d und e EStG und LStR Rz 1405a abrechnen")
    hin, zurueck = row.get("grenze_hin", "").strip(), row.get("grenze_zurueck", "").strip()
    if not hin or not zurueck:
        raise Offen(f"Auslandsziel {code}: Uhrzeit des Grenzübertritts fehlt (Spalten grenze_hin und "
                    "grenze_zurueck, bei Flügen Abflug und Ankunft in Österreich); Auslandsanteil nicht geschätzt")
    ausland = Ausland(code, zeitpunkt(hin, "grenze_hin"), zeitpunkt(zurueck, "grenze_zurueck"),
                      _ja_nein(row.get("grenzort", ""), "grenzort"))
    if not beginn <= ausland.hin < ausland.zurueck <= ende:
        raise Offen("grenze_hin und grenze_zurueck liegen nicht in dieser Reihenfolge zwischen beginn und ende")
    return ausland


def reise(row: dict) -> Reise:
    """One row as a trip; raises ``Offen`` with the reason when it cannot be computed."""
    if not row["person"]:
        raise Offen("person fehlt")
    beginn, ende = zeitpunkt(row["beginn"], "beginn"), zeitpunkt(row["ende"], "ende")
    if ende <= beginn or (ende - beginn).days >= MAX_TRIP_DAYS:
        raise Offen(f"ende liegt nicht nach beginn oder mehr als {MAX_TRIP_DAYS} Tage danach")
    ausland = _ausland(row, beginn, ende)
    km, mitfahrer = _km(row.get("km", "")), _mitfahrer(row.get("mitfahrer", ""))
    if mitfahrer and not km:
        raise Offen("mitfahrer ohne km angegeben")
    nr = int(row["_zeile"].rsplit(" ", 1)[1])
    return Reise(row["_zeile"], nr, row["person"], row["ziel"], beginn, ende, km, mitfahrer,
                 _ja_nein(row.get("naechtigung_belegt", "")), row.get("mahlzeiten_gestellt", "").strip(),
                 row.get("belegnr", "") or f"RK-{nr}", ausland)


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


def _label(start: datetime, minuten: int) -> str:
    return f"{start:%d.%m.%Y %H:%M} ({minuten // 60} h {minuten % 60:02d} min)"


def _teil_zwoelftel(parts: list[tuple[datetime, int]], abrechnung: str, offen: list[str]) -> list[int]:
    """Twelfths per period; a short calendar day inside a longer trip earns nothing and is an open point."""
    result = []
    for start, minuten in parts:
        if abrechnung == "kalendertag" and len(parts) > 1 and minuten <= MIN_MINUTES:
            offen.append(f"Kalendertag {start:%d.%m.%Y} mit nur {minuten} Minuten: Taggeld dafür nicht angesetzt, "
                         "Regel des Kollektivvertrags prüfen")
            result.append(0)
        else:
            result.append(_zwoelftel(minuten))
    return result


def _inland_abschnitte(r: Reise, parts, abrechnung: str, s: Saetze) -> tuple[list[Abschnitt], list[str]]:
    offen: list[str] = []
    twelfths, meals = _teil_zwoelftel(parts, abrechnung, offen), mahlzeiten(r.mahlzeiten, len(parts))
    result = []
    for (start, minuten), tw, meal in zip(parts, twelfths, meals):
        brutto = _cent(s.taggeld * tw / TWELFTHS)
        result.append(Abschnitt(_label(start, minuten), minuten, tw, brutto, min(brutto, meal * s.mahlzeit)))
    return result, offen


def _ausland_abschnitt(start: datetime, minuten: int, meal: int, satz: Auslandssatz) -> Abschnitt:
    """LStR Rz 729: one paid meal keeps the full rate, two leave a third."""
    tw = _zwoelftel(minuten)
    brutto = _cent(satz.taggeld * tw / TWELFTHS)
    kuerzung = brutto - _cent(brutto / 3) if meal >= FULL_BOARD else Decimal(0)
    return Abschnitt(f"Ausland {satz.bezeichnung} {_label(start, minuten)}", minuten, tw, brutto, kuerzung)


def _ausland_abschnitte(r: Reise, parts, abrechnung: str, s: Saetze,
                        satz: Auslandssatz) -> tuple[list[Abschnitt], list[str]]:
    """LStR Rz 726: twelfths abroad at the foreign rate, the rest of the total twelfths at the domestic rate."""
    offen: list[str] = []
    total = sum(_teil_zwoelftel(parts, abrechnung, offen))
    foreign = perioden(r.ausland.hin, r.ausland.zurueck, abrechnung)
    if abrechnung == "kalendertag" and len(foreign) > 1 and min(m for _, m in foreign) <= MIN_MINUTES:
        raise Offen("Kalendertag im Ausland mit höchstens 3 Stunden: Aufteilung nicht eindeutig, von Hand abrechnen")
    meals = mahlzeiten(r.mahlzeiten, len(foreign))
    result = [_ausland_abschnitt(start, minuten, meal, satz) for (start, minuten), meal in zip(foreign, meals)]
    inland = max(0, total - sum(a.zwoelftel for a in result))
    if inland:
        minuten = sum(m for _, m in parts) - r.ausland.minuten
        result.append(Abschnitt(f"Inlandsanteil ({minuten // 60} h {minuten % 60:02d} min)", minuten, inland,
                                _cent(s.taggeld * inland / TWELFTHS), Decimal(0)))
        if any(meals):
            offen.append("Mahlzeiten dem Auslandsanteil zugeordnet; wurde eine im Inlandsanteil bezahlt, dort "
                         f"{fmt(s.mahlzeit)} je Mahlzeit von Hand kürzen")
    return result, offen


def taggeld(r: Reise, abrechnung: str, s: Saetze,
            satz: Auslandssatz | None = None) -> tuple[list[Abschnitt], list[str], list[str]]:
    """Tagesgeld periods, notes and the open points of the trip."""
    parts = perioden(r.beginn, r.ende, abrechnung)
    if sum(m for _, m in parts) <= MIN_MINUTES:
        return [], ["nicht länger als 3 Stunden: kein Taggeld (§ 26 Z 4 lit b EStG)"], []
    if satz is None:
        abschnitte, offen = _inland_abschnitte(r, parts, abrechnung, s)
        notes = ["Auslandsanteil nicht länger als 3 Stunden: Inlandsreise (LStR Rz 726)"] if r.ausland else []
        return abschnitte, notes, offen
    abschnitte, offen = _ausland_abschnitte(r, parts, abrechnung, s, satz)
    return abschnitte, [_aufteilung(abschnitte, s, satz)], offen


def _aufteilung(abschnitte: list[Abschnitt], s: Saetze, satz: Auslandssatz) -> str:
    foreign = [a for a in abschnitte if a.text.startswith("Ausland")]
    inland = [a for a in abschnitte if not a.text.startswith("Ausland")]
    text_ = (f"Ausland {satz.bezeichnung} {sum(a.zwoelftel for a in foreign)}/12 zu {fmt(satz.taggeld)}"
             f" = {fmt(sum((a.brutto for a in foreign), Decimal(0)))}")
    kuerzung = sum((a.kuerzung for a in foreign), Decimal(0))
    if kuerzung:
        text_ += f" abzüglich {fmt(kuerzung)} für zwei bezahlte Mahlzeiten (LStR Rz 729)"
    if inland:
        text_ += f", Inland {inland[0].zwoelftel}/12 zu {fmt(s.taggeld)} = {fmt(inland[0].betrag)}"
    return text_ + " (LStR Rz 726)"


# --- one trip --------------------------------------------------------------------------------

def _naechtigung(r: Reise, s: Saetze, satz: Auslandssatz | None) -> tuple[int, Decimal, list[str], list[str]]:
    """Nights, flat amount, notes and open points; nights between the border crossings at the rate abroad."""
    if r.naechtigung_belegt is None:
        return 0, Decimal(0), [], []
    naechte = (r.ende.date() - r.beginn.date()).days
    if not naechte:
        return 0, Decimal(0), [], ["Nächtigung angegeben, aber Beginn und Ende am selben Tag: Rückfrage"]
    if r.naechtigung_belegt:
        return naechte, Decimal(0), [f"{naechte} Nächtigung(en) laut Beleg: tatsächliche Kosten aus der "
                                     "Hotelrechnung, nicht pauschal"], []
    if satz is None:
        return naechte, naechte * s.naechtigung, [], []
    abroad = (r.ausland.zurueck.date() - r.ausland.hin.date()).days
    return naechte, abroad * satz.naechtigung + (naechte - abroad) * s.naechtigung, [], []


def _kilometergeld(r: Reise, s: Saetze, bisher: Decimal) -> tuple[Decimal, Decimal, list[str]]:
    """Kilometergeld, its tax-free part within the yearly limit in euros and the open point beyond it."""
    betrag = _cent(r.km * (s.km + r.mitfahrer * s.mitfahrer))
    frei = max(Decimal(0), min(betrag, s.km_grenze_euro - bisher))
    offen = []
    if frei < betrag:
        offen.append(f"Jahresgrenze Kilometergeld {fmt(s.km_grenze_euro)} ({fmt_km(s.km_grenze)} km zu "
                     f"{fmt(s.km)}, LStR Rz 711) im Kalenderjahr überschritten: {fmt(betrag - frei)} nicht "
                     "steuerfrei, nicht im Buchungsvorschlag (Lohnverrechnung)")
    return betrag, frei, offen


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


def _satz_der_reise(r: Reise) -> Auslandssatz | None:
    """The rate abroad when the stay abroad is longer than three hours (LStR Rz 726), else None."""
    if r.ausland is None or r.ausland.minuten <= MIN_MINUTES:
        return None
    satz = auslandssatz(r, r.beginn.date())
    if satz != auslandssatz(r, r.ende.date()):
        raise Offen("Reise über eine Änderung der Auslandsreisesätze: von Hand abrechnen")
    return satz


def berechnen(r: Reise, abrechnung: str, bisher: Decimal) -> dict:
    """The computed trip; raises ``Offen`` when it cannot be computed."""
    s, satz = saetze_am(r.beginn.date()), _satz_der_reise(r)
    abschnitte, notes_t, offen = taggeld(r, abrechnung, s, satz)
    naechte, naechtigung, notes, offen_n = _naechtigung(r, s, satz)
    km_geld, km_frei, offen_km = _kilometergeld(r, s, bisher)
    tg = sum((a.betrag for a in abschnitte), Decimal(0))
    return {"reise": r, "saetze": s, "auslandssatz": satz, "abschnitte": abschnitte, "taggeld": tg,
            "kuerzung": sum((a.kuerzung for a in abschnitte), Decimal(0)),
            "zwoelftel": sum(a.zwoelftel for a in abschnitte), "naechte": naechte, "naechtigung": naechtigung,
            "km_geld": km_geld, "kilometergeld": km_frei, "steuerfrei": tg + naechtigung + km_frei,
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


def _lesen(rows: list[dict], jahr: int | None) -> tuple[list[Reise], list[dict]]:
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
    return reisen, offen


def auswerten(rows: list[dict], abrechnung: str, jahr: int | None) -> tuple[list[dict], list[dict]]:
    """Computed trips in chronological order and every open point."""
    reisen, offen = _lesen(rows, jahr)
    computed, km_used, last = [], {}, {}
    for r in sorted(reisen, key=lambda r: (r.beginn, r.nr)):
        name = " ".join(r.person.casefold().split())
        key = (name, r.beginn.year)
        row = {"_zeile": r.zeile, "person": r.person, "ziel": r.ziel}
        try:
            _keine_ueberschneidung(r, last.get(name))
            trip = berechnen(r, abrechnung, km_used.get(key, Decimal(0)))
        except Offen as exc:
            offen.append(_offen(row, str(exc), False))
            continue
        km_used[key] = km_used.get(key, Decimal(0)) + trip["km_geld"]
        last[name] = r
        computed.append(trip)
        offen += [_offen(row, g, True) for g in trip["offen"]]
    return computed, offen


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
    inside(folder, target)
    if target.is_symlink():
        raise Fehler(f"{name} ist ein Link; abgebrochen.")
    return target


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
    result = {"hinweis": HINWEIS, "abrechnung": ABRECHNUNG[abrechnung], "jahr": jahr,
              "rechtsgrundlage": rechtsgrundlage(trips), "personen": personen(trips),
              "summen": summen(trips), "offene_punkte": offen,
              "buchungen": buchungen_schreiben(trips, konten, csv_target)}
    md_target.write_text(markdown(result), encoding="utf-8")
    result["reisekosten_md"] = str(md_target)
    return result
