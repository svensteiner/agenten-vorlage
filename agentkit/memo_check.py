"""Check every number in a model-written memo against the figures the program computed.

A number passes when, after the rounding it is shown with, it equals an input from
``zahlen.csv``, a ratio, a change against the prior year, a URG threshold or a number from the
CFO's notes. Units decide what it may match: amounts only amounts, percentages and percentage
points only percentages, years only years. Numbers without a unit may match anything.
Not checked: years (1900-2100), dates, small counts up to 10, list markers and references
such as "§ 22", "Zeile 14" or "Punkt 3". A number that only matches a negative value needs a
minus sign or a word such as "Verlust" nearby, so a loss cannot read as a profit.
"""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from . import kennzahlen

_NUMBER = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+|\d+\.\d+|\d+"
_TOKEN = re.compile(rf"(?<![\w.,])(?P<sign>[-−‑–](?=\d))?(?P<num>{_NUMBER})(?![\d])")
_UNIT = re.compile(
    r"\s?-?(?P<unit>%-Punkte[n]?|%|Prozentpunkte[n]?|Prozent|pp|Mrd\.|Milliarden|Mio\.|Mio|Millionen"
    r"|TEUR|T€|k€|Tsd\.|Tausend|EUR|Euro|€|Jahren|Jahre|Jahr)(?![A-Za-zÄÖÜäöüß])")
_PREFIX = re.compile(r"(?:€|EUR|Euro)\s?$")
_DATES = re.compile(r"\b\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2})\b|\b\d{4}-\d{2}(?:-\d{2})?\b")
_REFERENCE = re.compile(r"(?:§|Abs\.?|Z|Ziffer|Zeilen?|Punkte?|Nr\.?|Schritte?|Seiten?|Kapitel|Anlage|Rz\.?)"
                        r"\s*(?:\d+\s*(?:[-–,]|bis|und)\s*)*$")
_LIST_MARKER = re.compile(r"^\s*(?:#+\s*)?(?:[-*]\s*)?$")
NEGATIVE_CUE = re.compile(
    r"Verlust|Fehlbetrag|negativ|minus|Minus|Rückgang|rückläufig|sank|sinkt|gesunken|fiel|gefallen|"
    r"verringert|Minderung|Abnahme|weniger|Einbruch|eingebrochen|Defizit|unter dem Vorjahr|verschlechter")
_PCT = {"%", "%-Punkte", "%-Punkten", "Prozentpunkte", "Prozentpunkten", "Prozent", "pp"}
_YEARS = {"Jahr", "Jahre", "Jahren"}
_SCALE = {"Mrd.": 10**9, "Milliarden": 10**9, "Mio.": 10**6, "Mio": 10**6, "Millionen": 10**6,
          "TEUR": 1000, "T€": 1000, "k€": 1000, "Tsd.": 1000, "Tausend": 1000}
SMALL_COUNT = 10


def pool(result: dict, notes: str = "") -> list[tuple[Decimal, str]]:
    """Every value a memo may cite, as (value, kind) with kind eur, pct, years or any."""
    values = [(kennzahlen.URG_EQUITY_RATIO, "pct"), (kennzahlen.URG_REPAYMENT_YEARS, "years")]
    for year in result["zahlen"].values():
        values += [(value, "eur") for value in year.values()]
    kinds = {key: kind for key, _, kind in kennzahlen.RATIOS}
    for year in result["kennzahlen"].values():
        values += [(value, kinds[key]) for key, value in year.items() if value is not None]
    for key, change in result["veraenderung"].items():
        values.append((change["absolut"], "pct" if key == "eigenkapitalquote" else "eur"))
        if change["prozent"] is not None:
            values.append((change["prozent"], "pct"))
    for token in tokens(notes):
        if token["number"] is not None:
            values.append(((-1 if token["negative"] else 1) * token["number"] * token["scale"], "any"))
    return values


def _parse(raw: str) -> Decimal | None:
    if re.fullmatch(r"\d+\.\d+", raw) and not re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        return None  # English decimal point; refused rather than guessed
    try:
        return kennzahlen.parse_amount(raw)
    except ValueError:
        return None


def blank(pattern: re.Pattern, content: str) -> str:
    """``content`` with every match of ``pattern`` replaced by as many spaces, so positions stay."""
    return pattern.sub(lambda m: " " * len(m.group(0)), content)


def tokens(text: str):
    """Yield every number in ``text`` with its unit kind, scale and whether it is exempt."""
    text = blank(_DATES, text)
    for match in _TOKEN.finditer(text):
        raw, before = match.group("num"), text[max(0, match.start() - 40):match.start()]
        line_start = text.rfind("\n", 0, match.start()) + 1
        unit_match = _UNIT.match(text, match.end())
        unit = unit_match.group("unit") if unit_match else None
        prefix = _PREFIX.search(before)
        kind = ("pct" if unit in _PCT else "years" if unit in _YEARS
                else "eur" if unit or prefix else "any")
        number = _parse(raw)
        exempt = kind == "any" and (
            bool(_REFERENCE.search(before))
            or (number is not None and number == int(number)
                and (number <= SMALL_COUNT or 1900 <= number <= 2100))
            or (bool(_LIST_MARKER.match(text, line_start, match.start()))
                and text[match.end():match.end() + 1] == "."))
        end = unit_match.end() if unit_match else match.end()
        yield {"shown": (prefix.group(0) if prefix else "") + text[match.start():end].strip(),
               "number": number, "kind": kind, "exempt": exempt,
               "negative": match.group("sign") is not None, "scale": Decimal(_SCALE.get(unit, 1)),
               "decimals": len(raw.split(",")[1]) if "," in raw else 0,
               "context": text[max(0, match.start() - 120):match.end() + 40]}


def _compatible(kind: str, value_kind: str) -> bool:
    return kind == "any" or value_kind == "any" or kind == value_kind


def _candidates(token: dict, values) -> list[Decimal]:
    slack = Decimal(1).scaleb(-token["decimals"]) / 2 + Decimal("0.0001")
    scales = [token["scale"]] if token["kind"] != "any" else [Decimal(1), Decimal(1000)]
    found = []
    for value, value_kind in values:
        if not _compatible(token["kind"], value_kind):
            continue
        if any(abs(abs(value) / scale - token["number"]) <= slack for scale in scales):
            found.append(value)
    return found


def unbacked(text: str, values, cues: tuple[re.Pattern, ...] = (NEGATIVE_CUE,), word: str = "Verlust") -> list[str]:
    """Numbers in ``text`` that match none of ``values``, with the reason; a number matching only
    negative values needs a minus or one of ``cues`` nearby."""
    problems = []
    for token in tokens(text):
        if token["exempt"]:
            continue
        if token["number"] is None:
            problems.append(f"{token['shown']} (Dezimalpunkt statt Komma)")
            continue
        found = _candidates(token, values)
        if not found:
            problems.append(token["shown"])
        elif token["negative"] and not any(value < 0 for value in found):
            problems.append(f"{token['shown']} (Wert ist positiv, Minus falsch)")
        elif (not token["negative"] and all(value < 0 for value in found)
              and not any(cue.search(token["context"]) for cue in cues)):
            problems.append(f"{token['shown']} (Wert ist negativ: Minus oder Wort wie {word} fehlt)")
    return list(dict.fromkeys(problems))


def check(text: str, result: dict, notes: str = "") -> list[str]:
    """Numbers in the memo that match no figure, with the reason; empty means every number is backed."""
    if "zahlen" not in result:
        return ["Daten fehlerhaft, Memo nicht prüfbar"]
    return unbacked(text, pool(result, notes))


def check_files(memo_text: str, figures: Path, notes: Path | None = None) -> list[str]:
    """``check`` against zahlen.csv and hinweise.md on disk; input problems are returned as they are."""
    result = kennzahlen.analyse(kennzahlen.decode_text(figures.read_bytes()) if figures.is_file() else "")
    if result["problems"]:
        return result["problems"]
    text = notes.read_bytes() if notes is not None and notes.is_file() else b""
    return check(memo_text, result, kennzahlen.decode_text(text))
