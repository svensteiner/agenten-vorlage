"""Rates for travel expenses: the domestic rates with their start dates and the official rates abroad.

The domestic rates live in ``SAETZE``, the rates abroad in the official table
``skills/reisekosten/auslandssaetze.csv``. A rate that cannot be chosen without a question raises
``Offen``; nothing is estimated.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from .tabellen import match_date, parse_any_amount, read_table, read_text

if TYPE_CHECKING:
    from .reisekosten import Reise

AUSLAND_CSV = Path(__file__).parent / "skills" / "reisekosten" / "auslandssaetze.csv"
AUSLAND_COLUMNS = ("land", "name", "ort", "suchnamen", "taggeld", "naechtigungsgeld", "gueltig_ab", "fundstelle")
GRENZORTE = "Grenzorte"
AUSLAND_QUELLE = ("§ 26 Z 4 lit d und e EStG 1988; Auslandsreisesätze laut Verordnung BGBl. II Nr. 434/2001 § 1 "
                  "idF BGBl. I Nr. 143/2024 (Tabelle auslandssaetze.csv); LStR 2002 Rz 725-729, 731, 1405-1405a")
INLAND = {"at", "aut", "österreich", "oesterreich", "austria", "inland"}
_LAND_ALIASES = {"großbritannien": "GB", "grossbritannien": "GB", "vereinigtes königreich": "GB", "uk": "GB",
                 "england": "GB", "vereinigte staaten": "US", "tschechische republik": "CZ"}


@dataclass(frozen=True)
class Saetze:
    """Domestic rates and Kilometergeld in force for trips starting on or after ``ab``."""
    ab: date
    taggeld: Decimal
    naechtigung: Decimal
    km: Decimal
    mitfahrer: Decimal
    mahlzeit: Decimal
    km_grenze: Decimal
    quelle: str

    @property
    def km_grenze_euro(self) -> Decimal:
        """LStR Rz 711/712: the yearly limit is 30 000 km times the car rate, passengers do not raise it."""
        return self.km_grenze * self.km


SAETZE = (
    Saetze(date(2023, 1, 1), Decimal("26.40"), Decimal(15), Decimal("0.42"), Decimal("0.05"), Decimal("13.20"),
           Decimal(30000),
           "§ 26 Z 4 lit b und c EStG 1988 idF BGBl. I Nr. 108/2022; LStR 2002 Rz 724 (bis 2024: 13,20 Euro); "
           "Kilometergeld LStR 2002 Rz 711 und Rz 1404 (ab 01.01.2011); Jahresgrenze LStR 2002 Rz 711"),
    Saetze(date(2025, 1, 1), Decimal(30), Decimal(17), Decimal("0.50"), Decimal("0.15"), Decimal(15),
           Decimal(30000),
           "§ 26 Z 4 lit b und c EStG 1988 idF BGBl. I Nr. 144/2024; § 10 Abs. 3 und 4 RGV; LStR 2002 Rz 724; "
           "Kilometergeld LStR 2002 Rz 711 und Rz 1404; Jahresgrenze LStR 2002 Rz 711"),
)


def saetze_am(day: date) -> Saetze | None:
    """The domestic rates in force on ``day``; None before the first known start date."""
    found = [s for s in SAETZE if s.ab <= day]
    return found[-1] if found else None


@dataclass(frozen=True)
class Auslandssatz:
    """One row of the official table: country, place (empty, 'Grenzorte' or cities) and rates."""
    land: str
    name: str
    ort: str
    suchnamen: tuple[str, ...]
    taggeld: Decimal
    naechtigung: Decimal
    ab: date
    quelle: str

    @property
    def bezeichnung(self) -> str:
        return f"{self.land} {self.ort}".strip()


def _auslandssatz(row: dict) -> Auslandssatz:
    start = match_date(row["gueltig_ab"])
    taggeld, naechtigung = parse_any_amount(row["taggeld"]), parse_any_amount(row["naechtigungsgeld"])
    if not re.fullmatch(r"[A-Z]{2}", row["land"]) or start is None or min(taggeld, naechtigung) <= 0:
        raise ValueError(f"{row['_zeile']}: Land, Sätze oder gueltig_ab ungültig")
    names = tuple(n.strip() for n in row["suchnamen"].split("/") if n.strip())
    return Auslandssatz(row["land"], row["name"], row["ort"], names, taggeld, naechtigung, start, row["fundstelle"])


@lru_cache(maxsize=1)
def auslandssaetze() -> tuple[Auslandssatz, ...]:
    """The official rates abroad from ``auslandssaetze.csv`` (checked on first use)."""
    rows, problems = read_table(AUSLAND_CSV.name, read_text(AUSLAND_CSV), AUSLAND_COLUMNS)
    if problems or not rows:
        raise ValueError(problems[0] if problems else f"{AUSLAND_CSV.name} ist leer")
    return tuple(_auslandssatz(row) for row in rows)


def land_code(raw: str) -> str | None:
    """ISO code or German name of a country in the table as its code; ``AT`` for Austria; else None."""
    value = " ".join(raw.split()).casefold()
    if value in INLAND:
        return "AT"
    for satz in auslandssaetze():
        if value in (satz.land.casefold(), satz.name.casefold()):
            return satz.land
    return _LAND_ALIASES.get(value)


class Offen(ValueError):
    """A trip that cannot be computed without a question; the message is the open point."""


# --- rates abroad ----------------------------------------------------------------------------

def _gueltig(land: str, day: date) -> list[Auslandssatz]:
    """The rows of ``land`` in force on ``day``, the latest start date per place."""
    latest: dict[str, Auslandssatz] = {}
    for satz in auslandssaetze():
        if satz.land == land and satz.ab <= day:
            latest[satz.ort] = satz
    return list(latest.values())


def _stadt(rows: list[Auslandssatz], ziel: str) -> Auslandssatz | None:
    for satz in rows:
        if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", ziel, re.IGNORECASE) for name in satz.suchnamen):
            return satz
    return None


def auslandssatz(r: Reise, day: date) -> Auslandssatz:
    """Rate of the destination: a listed city, the border towns or the country; raises ``Offen`` when unclear."""
    rows = _gueltig(r.ausland.land, day)
    country = next((s for s in rows if not s.ort), None)
    if country is None:
        raise Offen(f"Auslandsziel {r.ausland.land}: für {day:%d.%m.%Y} kein Auslandssatz hinterlegt")
    city = _stadt(rows, r.ziel)
    border = next((s for s in rows if s.ort == GRENZORTE), None)
    if city is not None or border is None:
        return city or country
    if r.ausland.grenzort is None:
        raise Offen(f"Auslandsziel {r.ausland.land}: Grenzort? Für {country.name} gilt in Orten höchstens 15 km "
                    "Luftlinie hinter der Bundesgrenze ein eigener Satz (§ 25 Abs. 3 RGV, LStR Rz 1405a); "
                    "Spalte grenzort mit ja oder nein angeben")
    return border if r.ausland.grenzort else country


def fmt_km(value: Decimal) -> str:
    """Kilometres as ``30.000`` or ``182,5``."""
    whole, _, fraction = f"{value.normalize():f}".partition(".")
    return f"{int(whole):,}".replace(",", ".") + (f",{fraction}" if fraction else "")
