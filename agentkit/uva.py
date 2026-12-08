"""Prepare the Austrian VAT return (Umsatzsteuervoranmeldung, form U 30) from a BMD booking file.

Every Kennzahl is summed from the bookings of the period; the model only explains and lists open
points. Kennzahl meanings follow the BMF form U 30 (Version 2026) and its Ausfüllhilfe U 30a.
Which tax code ends up in which Kennzahl is an office decision: ``zuordnung.csv`` with
``steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung`` (``prozent`` ``*`` = any rate,
``bemessung`` several Kennzahlen joined by ``+``). Without it the documented default next to the
skill applies; it is common practice, not BMD's own code list, and is to be agreed with the office.
BMD publishes no standard tax-code list; secondary sources give code 3 another meaning (non-deductible
input tax, KZ 062) than the default (intra-Community supply, KZ 017). So every result computed with
the default says so in ``DEFAULT_NOTE`` and carries ``standardzuordnung: true``.

Amounts: ``betrag`` is gross and ``steuer`` the VAT in it. For self-assessed tax (reverse charge,
intra-Community acquisition) the invoice carries no VAT, so ``betrag`` is the net amount and
``steuer`` the self-computed tax. The sign comes from the side of the non-partner account (not EKR
class 2 or 3): revenue in Haben and expenses in Soll count positive, credit notes and reversals
negative. Bookings without a rule or whose side cannot be told are listed, never estimated.
Nothing is filed; FinanzOnline is the office's step.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import liquiditaet, memo_check
from .bmd import MAX_IMPORT_BYTES
from .kennzahlen import EXTRA_CELLS, extra_cells
from .mcp import Fehler, text
from .tabellen import csv_rows, datei, read_text

DEFAULT_MAPPING = Path(__file__).parent / "skills" / "uva-vorbereitung" / "standardzuordnung.csv"
DEFAULT_NOTE = ("Standardzuordnung verwendet (üblich, mit der Kanzlei abstimmen) – Steuercodes vor der "
                "Weitergabe mit der Kanzlei abgleichen: hier steht Steuercode 3 für die innergemeinschaftliche "
                "Lieferung (KZ 017), in BMD laut Handbuch-Auszügen für nicht abzugsfähige Vorsteuer (KZ 062); "
                "auch 4, 5 und 7 bedeuten dort anderes (Ausfuhr 5, ig. Lieferung 7, ig. Erwerb 9); "
                "siehe „Steuercodes und Vorzeichen“ in skills/bmd-import/ntcs-import.md")
REQUIRED = ("konto", "gkonto", "belegnr", "belegdatum", "buchcode", "prozent", "steuercode", "betrag", "steuer")
MAPPING_COLUMNS = ("steuercode", "prozent", "bemessung", "steuer", "vorsteuer", "bezeichnung")
TOLERANCE = Decimal("0.01")
OPEN_HEADING = "Offene Punkte"
INTERNAL = ("uva_berechnen", "mcp__")

# Kennzahl -> (short label from form U 30, fixed rate or None)
KENNZAHLEN = {
    "000": ("Lieferungen und sonstige Leistungen (ohne Eigenverbrauch), einschließlich Anzahlungen", None),
    "001": ("zuzüglich Eigenverbrauch", None),
    "021": ("abzüglich Umsätze, deren Steuerschuld auf den Leistungsempfänger übergeht", None),
    "011": ("steuerfrei: Ausfuhrlieferungen", None),
    "012": ("steuerfrei: Lohnveredelungen", None),
    "015": ("steuerfrei: § 6 Abs. 1 Z 2 bis 6, § 23 Abs. 5", None),
    "017": ("steuerfrei: innergemeinschaftliche Lieferungen", None),
    "018": ("steuerfrei: Lieferungen neuer Fahrzeuge", None),
    "019": ("steuerfrei ohne Vorsteuerabzug: Grundstücksumsätze", None),
    "016": ("steuerfrei ohne Vorsteuerabzug: Kleinunternehmer", None),
    "020": ("übrige steuerfreie Umsätze ohne Vorsteuerabzug", None),
    "022": ("20 % Normalsteuersatz", Decimal(20)),
    "124": ("4,9 % ermäßigter Steuersatz (ab 07/2026)", Decimal("4.9")),
    "029": ("10 % ermäßigter Steuersatz", Decimal(10)),
    "006": ("13 % ermäßigter Steuersatz", Decimal(13)),
    "037": ("19 % Jungholz und Mittelberg", Decimal(19)),
    "052": ("10 % Zusatzsteuer pauschalierte Land- und Forstwirtschaft", Decimal(10)),
    "007": ("7 % Zusatzsteuer pauschalierte Land- und Forstwirtschaft", Decimal(7)),
    "056": ("Steuerschuld gemäß § 11 Abs. 12 und 14, § 16 Abs. 2, Art. 7 Abs. 4", None),
    "057": ("Steuerschuld gemäß § 19 Abs. 1 zweiter Satz, Abs. 1c, 1e, Art. 25 Abs. 5", None),
    "048": ("Steuerschuld gemäß § 19 Abs. 1a (Bauleistungen)", None),
    "044": ("Steuerschuld gemäß § 19 Abs. 1b", None),
    "032": ("Steuerschuld gemäß § 19 Abs. 1d", None),
    "070": ("innergemeinschaftliche Erwerbe", None),
    "071": ("davon steuerfrei gemäß Art. 6 Abs. 2", None),
    "072": ("innergemeinschaftliche Erwerbe 20 %", Decimal(20)),
    "125": ("innergemeinschaftliche Erwerbe 4,9 % (ab 07/2026)", Decimal("4.9")),
    "073": ("innergemeinschaftliche Erwerbe 10 %", Decimal(10)),
    "008": ("innergemeinschaftliche Erwerbe 13 %", Decimal(13)),
    "088": ("innergemeinschaftliche Erwerbe 19 %", Decimal(19)),
    "076": ("Erwerbe gemäß Art. 3 Abs. 8, im Bestimmungsland besteuert", None),
    "077": ("Erwerbe gemäß Art. 3 Abs. 8, gemäß Art. 25 Abs. 2 als besteuert geltend", None),
    "060": ("Vorsteuern (ohne die gesondert anzuführenden)", None),
    "061": ("Vorsteuern: entrichtete Einfuhrumsatzsteuer", None),
    "083": ("Vorsteuern: auf dem Abgabenkonto verbuchte Einfuhrumsatzsteuer", None),
    "065": ("Vorsteuern aus dem innergemeinschaftlichen Erwerb", None),
    "066": ("Vorsteuern zur Steuerschuld gemäß § 19 Abs. 1 zweiter Satz, Abs. 1c, 1e, Art. 25 Abs. 5", None),
    "082": ("Vorsteuern zur Steuerschuld gemäß § 19 Abs. 1a (Bauleistungen)", None),
    "087": ("Vorsteuern zur Steuerschuld gemäß § 19 Abs. 1b", None),
    "089": ("Vorsteuern zur Steuerschuld gemäß § 19 Abs. 1d", None),
    "064": ("Vorsteuern für innergemeinschaftliche Lieferungen neuer Fahrzeuge", None),
    "062": ("davon nicht abzugsfähig gemäß § 12 Abs. 3", None),
    "063": ("Berichtigung gemäß § 12 Abs. 10 und 11", None),
    "067": ("Berichtigung gemäß § 16", None),
    "090": ("Sonstige Berichtigungen", None),
    "095": ("Vorauszahlung (Zahllast) bzw. Überschuss (Gutschrift)", None),
}
SALES_RATES = ("022", "124", "029", "006", "037", "052", "007")
ACQUISITION_RATES = ("072", "125", "073", "008", "088")
TAX_ONLY = ("056", "057", "048", "044", "032")
ACQUISITIONS = {"070", "071", "076", "077", *ACQUISITION_RATES}
SELF_ASSESSED = set(ACQUISITION_RATES) | {"057", "048", "044", "032"}
INPUT_TAX = ("060", "061", "083", "065", "066", "082", "087", "089", "064", "063", "067")
BASES = {kz for kz, (_, rate) in KENNZAHLEN.items() if kz not in INPUT_TAX + TAX_ONLY + ("062", "090", "095")}
TAX_FREE = ("011", "012", "015", "016", "017", "018", "019", "020")
DEBT_PAIRS = (("066", "057"), ("082", "048"), ("087", "044"), ("089", "032"))
NEW_RATE_KZ, NEW_RATE_FROM = ("124", "125"), date(2026, 7, 1)
_PERIOD_MONTH = re.compile(r"^(\d{1,2})\.(\d{4})$")
_PERIOD_QUARTER = re.compile(r"^Q([1-4])[./ ]?(\d{4})$", re.IGNORECASE)


@dataclass(frozen=True)
class Regel:
    bemessung: tuple[str, ...]
    steuer: str | None
    vorsteuer: str | None
    bezeichnung: str

    @property
    def relevant(self) -> bool:
        return bool(self.bemessung or self.steuer or self.vorsteuer)

    @property
    def netto(self) -> bool:
        return self.steuer in SELF_ASSESSED

    @property
    def eingang(self) -> bool:
        """Purchases: input tax, self-assessed tax or an intra-Community acquisition."""
        return self.vorsteuer is not None or self.netto or bool(ACQUISITIONS & set(self.bemessung))


# --- inputs --------------------------------------------------------------------------------------

def _decimal(raw: str) -> Decimal:
    if "." in raw or not re.fullmatch(r"-?\d+(,\d+)?", raw):
        raise ValueError(raw)
    return Decimal(raw.replace(",", "."))


def _code(raw: str) -> str:
    raw = raw.strip()
    return str(int(raw)) if raw.isdigit() else raw.upper()


def _rate_text(rate: Decimal) -> str:
    """20, 4.9: the lookup key of a rate, independent of how it was written."""
    return f"{rate.normalize():f}"


def rule_for(rules: dict, steuercode: str, rate: Decimal) -> Regel | None:
    """The mapping rule of a booking's tax code and rate, falling back to the code's ``*`` rule."""
    code = _code(steuercode)
    return rules.get((code, _rate_text(rate))) or rules.get((code, "*"))


def _rate_key(raw: str) -> str:
    return "*" if raw.strip() == "*" else _rate_text(_decimal(raw.strip()))


def _kz(raw: str, allowed: set[str], where: str) -> str:
    kz = raw.strip().zfill(3)
    if kz not in allowed:
        raise ValueError(f"{where}: Kennzahl {raw.strip()!r} ist hier nicht möglich")
    return kz


def _rule(row: dict[str, str], where: str) -> tuple[tuple[str, str], Regel]:
    try:
        rate = _rate_key(row["prozent"])
    except ValueError as exc:
        raise ValueError(f"{where}: prozent {row['prozent']!r} ist keine Zahl oder *") from exc
    bases = tuple(_kz(k, BASES, where) for k in row["bemessung"].split("+") if k.strip())
    tax = _kz(row["steuer"], set(SALES_RATES + ACQUISITION_RATES + TAX_ONLY), where) if row["steuer"].strip() else None
    input_tax = _kz(row["vorsteuer"], set(INPUT_TAX[:-2]), where) if row["vorsteuer"].strip() else None
    fixed = KENNZAHLEN[tax][1] if tax else None
    if fixed is not None and (tax not in bases or rate == "*" or Decimal(rate) != fixed):
        raise ValueError(f"{where}: Kennzahl {tax} gilt nur für {pct(fixed)} % und braucht "
                         f"{tax} auch unter bemessung")
    return (_code(row["steuercode"]), rate), Regel(bases, tax, input_tax, row["bezeichnung"].strip())


def parse_mapping(content: str) -> dict[tuple[str, str], Regel]:
    """Rules by (tax code, rate); raises ValueError naming the line."""
    header, rows = csv_rows(content)
    if tuple(header[:len(MAPPING_COLUMNS)]) != MAPPING_COLUMNS:
        raise ValueError(f"Kopfzeile muss {';'.join(MAPPING_COLUMNS)} sein")
    rules: dict[tuple[str, str], Regel] = {}
    for line_no, values in rows:
        if values[0].lstrip().startswith("#"):
            continue
        if extra_cells(values, len(header)):
            raise ValueError(f"Zuordnung Zeile {line_no} {EXTRA_CELLS}")
        values += [""] * (len(MAPPING_COLUMNS) - len(values))
        key, rule = _rule(dict(zip(MAPPING_COLUMNS, values)), f"Zuordnung Zeile {line_no}")
        if key in rules:
            raise ValueError(f"Zuordnung Zeile {line_no}: Steuercode {key[0]} mit {key[1]} % steht doppelt")
        rules[key] = rule
    if not rules:
        raise ValueError("Zuordnung enthält keine Regel")
    return rules


def pct(value: Decimal) -> str:
    return _rate_text(value).replace(".", ",")


def parse_period(raw: str) -> tuple[date, date, str]:
    """``MM.JJJJ`` for a month or ``Q1.JJJJ`` for a quarter."""
    raw = raw.strip()
    if match := _PERIOD_MONTH.match(raw):
        month, year = int(match.group(1)), int(match.group(2))
        if not 1 <= month <= 12:
            raise ValueError("Monat muss 01 bis 12 sein")
        first, months, label = date(year, month, 1), 1, f"{month:02d}.{year}"
    elif match := _PERIOD_QUARTER.match(raw):
        quarter, year = int(match.group(1)), int(match.group(2))
        first, months, label = date(year, 3 * quarter - 2, 1), 3, f"Q{quarter}.{year}"
    else:
        raise ValueError("als MM.JJJJ (Monat) oder Q1.JJJJ (Quartal) angeben")
    return first, _add_months(first, months), label


def _add_months(first: date, months: int) -> date:
    """First day ``months`` after ``first``; the period is [first, end)."""
    total = first.month - 1 + months
    return date(first.year + total // 12, total % 12 + 1, 1)


# --- computation ---------------------------------------------------------------------------------

def _side(row: dict[str, str]) -> str | None:
    """Soll or Haben of the non-partner account; None if both or neither are partner accounts."""
    other = "2" if row["buchcode"] == "1" else "1"
    sides = [side for account, side in ((row["konto"], row["buchcode"]), (row["gkonto"], other))
             if account[:1] not in ("2", "3")]
    return sides[0] if len(sides) == 1 and row["buchcode"] in {"1", "2"} else None


def _unassigned(result: dict, line: int, row: dict[str, str], reason: str) -> None:
    result["unzugeordnet"].append({"zeile": line, "belegnr": row.get("belegnr", ""),
                                   "steuercode": row.get("steuercode", ""), "prozent": row.get("prozent", ""),
                                   "betrag": row.get("betrag", ""), "grund": reason})


def _book(result: dict, line: int, row: dict[str, str], rules: dict) -> None:
    try:
        rate, gross, tax = _decimal(row["prozent"]), _decimal(row["betrag"]), _decimal(row["steuer"])
    except ValueError:
        return _unassigned(result, line, row, "prozent, betrag oder steuer ist keine Zahl mit Dezimalkomma")
    rule = rule_for(rules, row["steuercode"], rate)
    if rule is None:
        return _unassigned(result, line, row, f"Steuercode {row['steuercode']} mit {pct(rate)} % "
                                              "hat keine Zuordnung zu einer Kennzahl")
    if not rule.relevant and tax:
        return _unassigned(result, line, row, f"Steuercode {row['steuercode']} ist laut Zuordnung nicht "
                                              f"UVA-relevant, die Zeile trägt aber Steuer {fmt(tax)}")
    if not rule.relevant:
        result["zeilen"]["nicht_relevant"] += 1
        return None
    side = _side(row)
    if side is None:
        return _unassigned(result, line, row, "Soll/Haben-Seite nicht bestimmbar (Konto und Gegenkonto "
                                              "sind beide Personen-/Bankkonten oder beide Sachkonten)")
    sign = (1 if side == ("1" if rule.eingang else "2") else -1) * (-1 if gross < 0 else 1)
    gross, tax = abs(gross), abs(tax)
    base = gross if rule.netto else gross - tax
    expected = (base * rate / 100).quantize(TOLERANCE) if rule.steuer or rule.vorsteuer else Decimal(0)
    if abs(expected - tax) > TOLERANCE:
        result["plausibilitaet"].append(f"Zeile {line} (Beleg {row['belegnr']}): Steuer {fmt(tax)} passt nicht zu "
                                        f"{pct(rate)} % von {fmt(base)} (erwartet {fmt(expected)})")
    for kz in rule.bemessung:
        result["basis"][kz] = result["basis"].get(kz, Decimal(0)) + sign * base
    for kz in filter(None, (rule.steuer, rule.vorsteuer)):
        result["steuer"][kz] = result["steuer"].get(kz, Decimal(0)) + sign * tax
    if sign < 0:  # credit note, reversal: named so the report can explain it
        result["minderungen"].append({"zeile": line, "belegnr": row["belegnr"], "text": row.get("text", ""),
                                      "kennzahlen": sorted(set(rule.bemessung) | set(filter(None, (rule.steuer, rule.vorsteuer)))),
                                      "bemessungsgrundlage": base, "steuer": tax})
    result["zeilen"]["gebucht"] += 1
    result["belege"].add(row["belegnr"])
    return None


def compute(content: str, period: tuple[date, date, str], rules: dict) -> dict:
    """Kennzahlen with base and tax, the payable amount, unassigned rows and checks (Decimals)."""
    first, end, label = period
    if not content.lstrip("﻿").strip():
        raise ValueError("Datei ist leer")
    header, cells = csv_rows(content)
    missing = [name for name in REQUIRED if name not in header]
    rows = [(line, dict(zip(header, (v.strip() for v in values)))) for line, values in cells]
    overflow = {line for line, values in cells if extra_cells(values, len(header))}
    if missing:
        raise ValueError("Pflichtspalte fehlt: " + ", ".join(missing))
    if not rows:
        raise ValueError("Keine Buchungszeilen")
    result = {"zeitraum": label, "von": first, "bis": end, "basis": {}, "steuer": {}, "unzugeordnet": [],
              "plausibilitaet": [], "offene_punkte": [], "belege": set(), "minderungen": [],
              "namen": {row.get("belegnr", "") for _, row in rows} - {""},
              "zeilen": {"gesamt": len(rows), "gebucht": 0, "nicht_relevant": 0, "ausserhalb": 0}}
    for line, row in rows:
        if line in overflow:
            _unassigned(result, line, row, f"Zeile {line} {EXTRA_CELLS}")
            continue
        if any(k not in row for k in REQUIRED):
            _unassigned(result, line, row, "Zeile hat zu wenige Spalten")
            continue
        try:
            day = date(*reversed([int(p) for p in row["belegdatum"].split(".")]))
        except (ValueError, TypeError):
            _unassigned(result, line, row, f"belegdatum {row['belegdatum']!r} ist kein Datum TT.MM.JJJJ")
            continue
        if not first <= day < end:
            result["zeilen"]["ausserhalb"] += 1
            continue
        _book(result, line, row, rules)
    _finish(result)
    return result


def _clamp_negative(result: dict) -> None:
    """BMF "Entgeltsänderungen in der UVA": a negative base is entered as 0, its tax as a correction.

    The total (KZ 000 or 070) leaves the negative part out; output tax moves to KZ 090 and input tax to
    KZ 067. KZ 063, 067 and 090 carry the sign of their effect on the payable amount.
    """
    base, tax, open_points = result["basis"], result["steuer"], result["offene_punkte"]
    for kz in SALES_RATES + TAX_FREE + ("021",) + ACQUISITION_RATES + ("071",):
        value = base.get(kz, Decimal(0))
        if value >= 0:
            continue
        total = "070" if kz in ACQUISITION_RATES + ("071",) else "000"
        base[total] = base.get(total, Decimal(0)) - value
        base[kz] = Decimal(0)
        moved = tax.pop(kz, Decimal(0))
        tax["090"] = tax.get("090", Decimal(0)) + moved
        open_points.append(f"KZ {kz}: Bemessungsgrundlage rechnerisch {fmt(value)}; laut BMF mit 0 eingetragen und "
                           f"in KZ {total} nicht enthalten" + (f", Steuer {fmt(moved)} als Berichtigung in KZ 090"
                                                              if moved else ""))
    for kz in TAX_ONLY:
        if tax.get(kz, Decimal(0)) < 0:
            moved = tax.pop(kz)
            tax["090"] = tax.get("090", Decimal(0)) + moved
            open_points.append(f"KZ {kz}: Steuer rechnerisch {fmt(moved)}; laut BMF mit 0 eingetragen, "
                               f"Berichtigung in KZ 090")
    for kz in INPUT_TAX[:-2]:
        if tax.get(kz, Decimal(0)) < 0:
            moved = tax.pop(kz)
            tax["067"] = tax.get("067", Decimal(0)) - moved
            open_points.append(f"KZ {kz}: Vorsteuer rechnerisch {fmt(moved)}; laut BMF mit 0 eingetragen, "
                               f"Berichtigung {fmt(-moved)} in KZ 067")


def _finish(result: dict) -> None:
    base, tax, open_points = result["basis"], result["steuer"], result["offene_punkte"]
    _clamp_negative(result)
    open_points += [f"KZ {kz}: Bemessungsgrundlage {fmt(v)} ist negativ; mit der Kanzlei abstimmen"
                    for kz, v in sorted(base.items()) if v < 0]
    open_points += [f"Zeile {u['zeile']} (Beleg {u['belegnr'] or 'ohne Nummer'}, Betrag {u['betrag']}): "
                    f"{u['grund']}; nicht in der UVA enthalten" for u in result["unzugeordnet"]]
    result["plausibilitaet"] += _form_checks(result)
    open_points += result["plausibilitaet"]
    output = sum((tax.get(kz, Decimal(0)) for kz in SALES_RATES + ACQUISITION_RATES + TAX_ONLY + ("090",)),
                 Decimal(0))
    corrections = sum((tax.get(kz, Decimal(0)) for kz in ("062", "063", "067")), Decimal(0))
    deductible = sum((tax.get(kz, Decimal(0)) for kz in INPUT_TAX[:-2]), Decimal(0)) - corrections
    result.update(umsatzsteuer=output, vorsteuer=deductible, zahllast=output - deductible)


def _form_checks(result: dict) -> list[str]:
    """The BMF plausibility rules for form U 30 that bookings alone can break."""
    base, tax = result["basis"], result["steuer"]

    def b(*kzs: str) -> Decimal:
        return sum((base.get(kz, Decimal(0)) for kz in kzs), Decimal(0))

    problems = []
    taxable = b("000", "001") - b("021") - b(*TAX_FREE)
    if b(*SALES_RATES) != taxable:
        problems.append(f"Summe der Steuersatz-Kennzahlen {fmt(b(*SALES_RATES))} ≠ KZ 000 + 001 − 021 − steuerfreie "
                        f"Umsätze {fmt(taxable)} (BMF-Prüfung); Zuordnung prüfen")
    if b(*ACQUISITION_RATES) != b("070") - b("071"):
        problems.append(f"Erwerbe nach Steuersätzen {fmt(b(*ACQUISITION_RATES))} ≠ KZ 070 − 071 "
                        f"{fmt(b('070') - b('071'))} (BMF-Prüfung); Zuordnung prüfen")
    if tax.get("065") and not b("070"):
        problems.append("Vorsteuer aus innergemeinschaftlichem Erwerb (KZ 065) ohne Erwerb in KZ 070")
    for input_kz, debt_kz in DEBT_PAIRS:
        if tax.get(input_kz, Decimal(0)) > tax.get(debt_kz, Decimal(0)):
            problems.append(f"Vorsteuer KZ {input_kz} ist höher als die Steuerschuld KZ {debt_kz} (BMF-Prüfung)")
    if result["von"] < NEW_RATE_FROM and any(base.get(kz) for kz in NEW_RATE_KZ):
        problems.append("KZ 124/125 (4,9 %) sind erst für Zeiträume ab 07/2026 zulässig")
    return problems


def due_date(end: date) -> date:
    """15th of the second month after the period (end is the first day after it)."""
    return _add_months(end, 1).replace(day=15)


# --- output --------------------------------------------------------------------------------------

def fmt(value: Decimal) -> str:
    sign = "-" if value < 0 else ""
    whole, cents = f"{abs(value):.2f}".split(".")
    return f"{sign}{int(whole):,}".replace(",", ".") + f",{cents}"


def kennzahlen(result: dict) -> list[dict]:
    """Non-zero Kennzahlen in form order, KZ 000 and 095 always."""
    rows = []
    for kz, (label, _) in KENNZAHLEN.items():
        base, tax = result["basis"].get(kz), result["steuer"].get(kz)
        if kz == "000":
            base = base or Decimal(0)
        if kz == "095":
            base, tax = None, result["zahllast"]
        if kz in ("000", "095") or base or tax:
            rows.append({"kz": kz, "bezeichnung": label, "bemessungsgrundlage": None if base is None else fmt(base),
                         "steuer": None if tax is None else fmt(tax)})
    return rows


def table(result: dict) -> str:
    lines = ["| KZ | Bezeichnung | Bemessungsgrundlage EUR | Steuer EUR |", "|---|---|---:|---:|"]
    lines += [f"| {r['kz']} | {r['bezeichnung']} | {r['bemessungsgrundlage'] or ''} | {r['steuer'] or ''} |"
              for r in kennzahlen(result)]
    word = "Zahllast" if result["zahllast"] >= 0 else "Gutschrift"
    lines += ["", f"Summe Umsatzsteuer {fmt(result['umsatzsteuer'])} EUR, abziehbare Vorsteuer "
                  f"{fmt(result['vorsteuer'])} EUR, {word} {fmt(abs(result['zahllast']))} EUR."]
    return "\n".join(lines) + "\n"


def pool(result: dict) -> list[tuple[Decimal, str]]:
    """Every value the report may cite, as (value, kind) like ``memo_check.pool``."""
    amounts = list(result["basis"].values()) + list(result["steuer"].values())
    amounts += [result["umsatzsteuer"], result["vorsteuer"], result["zahllast"], abs(result["zahllast"])]
    for problem in result["offene_punkte"]:  # includes unassigned rows with their amount
        amounts += [abs(t["number"]) for t in memo_check.tokens(problem) if t["number"] is not None]
    amounts += [m[key] for m in result["minderungen"] for key in ("bemessungsgrundlage", "steuer")]
    values = [(value, "eur") for value in amounts]
    values += [(Decimal(int(kz)), "any") for kz in KENNZAHLEN]
    values += [(rate, "pct") for _, rate in KENNZAHLEN.values() if rate is not None]
    values += [(Decimal(n), "any") for n in result["zeilen"].values()]
    values += [(Decimal(len(result["unzugeordnet"])), "any"), (Decimal(len(result["belege"])), "any")]
    values += [(Decimal(u["zeile"]), "any") for u in result["unzugeordnet"]]
    return values


_LEGAL = re.compile(r"(?:§|Art\.)\s*\d+[a-z]?(?:\s*(?:Abs\.|Z|lit\.)\s*\d*[a-z]?)*")
_PERIOD_TEXT = re.compile(r"(?<![\d.])(?:Q[1-4][./ ]?\d{4}|\d{1,2}\.\d{4}|\d{1,2}/\d{4}|[1-4]\.\s?Quartal\s\d{4})"
                          r"(?!\d)", re.IGNORECASE)


def _standalone(text: str) -> re.Pattern:
    """``text`` not as part of a longer number or word: '200,00' is not found in '1.200,00', 'B-1' not in 'B-12'."""
    return re.compile(r"(?<![\w.,])" + re.escape(text) + r"(?![\w]|[.,]\d)")


def check_report(content: str, result: dict) -> dict:
    """Every number in the report is backed, every Kennzahl value appears and open points are named."""
    cleaned = memo_check.blank(_PERIOD_TEXT, memo_check.blank(_LEGAL, content))
    for name in sorted(result["namen"] | {label for label, _ in KENNZAHLEN.values()}, key=len, reverse=True):
        cleaned = memo_check.blank(_standalone(name), cleaned)
    unknown = liquiditaet.check_text(cleaned, pool(result))
    missing = [f"KZ {r['kz']}: {value}" for r in kennzahlen(result)
               for value in (r["bemessungsgrundlage"], r["steuer"])
               if value and not _standalone(value.lstrip("-")).search(content)]
    if result["offene_punkte"] and OPEN_HEADING not in content:
        missing.append(OPEN_HEADING)
    internal = [name for name in INTERNAL if name in content]
    return {"bestanden": not unknown and not missing and not internal, "unbelegte_zahlen": unknown,
            "fehlende_angaben": missing, "interne_begriffe": internal}


def hints(result: dict, mapping_note: str) -> list[str]:
    found = [f"Zuordnung: {mapping_note}.",
             "Zeitpunkt ist das Belegdatum (Sollbesteuerung); bei Istbesteuerung oder abweichendem Leistungsdatum "
             "mit der Kanzlei abstimmen.",
             "Ob Eingangsrechnungen die Rechnungsmerkmale nach § 11 UStG erfüllen, ist aus der Buchungsdatei nicht "
             "prüfbar; Vorsteuer nur mit ordnungsgemäßer Rechnung.",
             "Vorbereitung, keine Abgabe: übermittelt wird über FinanzOnline durch die Kanzlei."]
    if result["zeilen"]["ausserhalb"]:
        count = result["zeilen"]["ausserhalb"]
        found.append(f"{count} {'Zeile liegt' if count == 1 else 'Zeilen liegen'} außerhalb des Zeitraums und "
                     f"{'ist' if count == 1 else 'sind'} nicht enthalten.")
    return found


def as_json(result: dict, mapping_note: str) -> dict:
    return {"zeitraum": result["zeitraum"], "faellig": f"{due_date(result['bis']):%d.%m.%Y}",
            "standardzuordnung": mapping_note == DEFAULT_NOTE,
            "kennzahlen": kennzahlen(result), "umsatzsteuer": fmt(result["umsatzsteuer"]),
            "vorsteuer": fmt(result["vorsteuer"]),
            "ergebnis": "Zahllast" if result["zahllast"] >= 0 else "Gutschrift",
            "betrag": fmt(abs(result["zahllast"])), "vollstaendig": not result["offene_punkte"],
            "unzugeordnet": result["unzugeordnet"], "plausibilitaet": result["plausibilitaet"],
            "offene_punkte": result["offene_punkte"], "zeilen": result["zeilen"],
            "minderungen": [{**m, "bemessungsgrundlage": fmt(m["bemessungsgrundlage"]), "steuer": fmt(m["steuer"])}
                            for m in result["minderungen"]],
            "hinweise": hints(result, mapping_note), "tabelle_md": table(result)}


# --- tool ----------------------------------------------------------------------------------------

def load_mapping(arguments: dict) -> tuple[dict, str]:
    if arguments.get("zuordnung") in (None, ""):
        source, note = DEFAULT_MAPPING, DEFAULT_NOTE
    else:
        source = datei(arguments, "zuordnung", ".csv", 1_000_000)
        note = f"Kanzleivorgabe {source.name}"
    try:
        return parse_mapping(read_text(source)), note
    except ValueError as exc:
        raise Fehler(f"{source.name}: {exc}") from exc


def tool(arguments: dict) -> dict:
    source = datei(arguments, "buchungen", ".csv", MAX_IMPORT_BYTES)
    try:
        period = parse_period(text(arguments.get("zeitraum"), "zeitraum", 20))
    except ValueError as exc:
        raise Fehler(f"zeitraum: {exc}") from exc
    rules, note = load_mapping(arguments)
    try:
        result = compute(read_text(source), period, rules)
    except ValueError as exc:
        raise Fehler(f"{source.name}: {exc}") from exc
    data = {"datei": str(source), **as_json(result, note)}
    if arguments.get("bericht") not in (None, ""):
        report = datei(arguments, "bericht", ".md", 1_000_000)
        data["bericht_pruefung"] = {"bericht": str(report), **check_report(read_text(report), result)}
    return data
