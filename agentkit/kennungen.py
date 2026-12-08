"""Checks of payment identifiers that a model must never judge by eye.

``iban_pruefen`` validates an IBAN with the ISO 7064 mod-97 check digits and, for Austria and
Germany, the registered length and BBAN layout. The two registry rows are taken from the
schwifty project (https://github.com/mdomke/schwifty, file schwifty/iban_registry/generated.json,
commit 20ea643e4c1c9f0adec4d5529977a47df13f3af1, MIT License, Copyright (c) 2021 Martin Domke);
only the values for AT and DE are used.
"""

from __future__ import annotations

import re

# country: (IBAN length, bank code length) - schwifty: AT "5!n11!n" / 20, DE "8!n10!n" / 22.
IBAN_REGISTRY = {"AT": (20, 5), "DE": (22, 8)}
_SHAPE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")


def normalize(value: str) -> str:
    """Remove spaces and dashes, upper-case the letters."""
    return re.sub(r"[\s-]", "", value).upper()


def _mod97(iban: str) -> int:
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(char, 36)) for char in rearranged)) % 97


def _country_problems(iban: str) -> list[str]:
    country = iban[:2]
    if country not in IBAN_REGISTRY:
        return []
    length, _ = IBAN_REGISTRY[country]
    if len(iban) != length:
        return [f"IBAN {country} hat {length} Stellen, diese hat {len(iban)}"]
    if not iban[4:].isdigit():
        return [f"IBAN {country} besteht nach dem Ländercode nur aus Ziffern"]
    return []


def iban_pruefen(value: str) -> dict:
    """``{"iban", "gueltig", "land", "bankleitzahl", "fehler"}``; never raises on bad input."""
    iban = normalize(value)
    if not _SHAPE.match(iban):
        return {"iban": iban, "gueltig": False, "land": iban[:2] or None, "bankleitzahl": None,
                "fehler": ["keine IBAN: zwei Buchstaben Ländercode, zwei Prüfziffern, dann 11 bis 30 Zeichen"]}
    problems = _country_problems(iban)
    if not problems and _mod97(iban) != 1:
        problems.append("Prüfziffern stimmen nicht (mod 97): Tippfehler oder erfundene IBAN")
    country = iban[:2]
    bank_code = iban[4:4 + IBAN_REGISTRY[country][1]] if country in IBAN_REGISTRY and not problems else None
    result = {"iban": " ".join(iban[i:i + 4] for i in range(0, len(iban), 4)), "gueltig": not problems,
              "land": country, "bankleitzahl": bank_code, "fehler": problems}
    if country not in IBAN_REGISTRY:
        result["hinweis"] = f"Länge für {country} nicht hinterlegt, nur die Prüfziffern sind geprüft"
    return result
