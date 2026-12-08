"""Bank reconciliation: match the movements of a CAMT statement against open items.

Open items come from a semicolon CSV (``belegnr;partner;iban;betrag;faellig``, ``betrag``
positive for a receivable that brings money in, negative for a payable) and/or from the
proposed bookings ``buchungen.csv`` (invoices of customers and suppliers). Each movement is
matched in four stages, strongest evidence first, and every stage runs over all movements
before the next one starts:

1. the document number appears in the remittance information or payment reference,
2. counterparty IBAN and exact amount,
3. exact amount and a similar counterparty name,
4. collective payment: the exact sum of two to five open items of the same partner.

A match states its stage and the reason. Partial payment, cash discount (up to 3 %) and
overpayment are categories of their own. When more than one item fits, nothing is assigned:
the movement is reported as ambiguous with its candidates. The method and the exception
categories follow the reconciliation skill of anthropics/knowledge-work-plugins (Apache-2.0),
see ``agentkit/skills/bankabstimmung``.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path

from . import bmd, camt, kennungen

SKONTO_MAX = Decimal("0.03")
MAX_SAMMEL_POSTEN = 5
MAX_PARTNER_POSTEN = 20
MAX_KANDIDATEN = 5
MAX_ROWS = 5000
NAME_RATIO = 0.85
CENT = Decimal("0.01")
STUFEN = {1: "Referenz", 2: "IBAN + Betrag", 3: "Betrag + Name", 4: "Sammelzahlung"}
ART = {"vollstaendig": "vollständig", "skonto": "Skonto", "teilzahlung": "Teilzahlung",
       "ueberzahlung": "Überzahlung"}
_SEPARATORS = r"[\s\-_/.]"
_NUMBER_JOINT = r"[\-_/.,]"  # joins the digits of one longer number, amount or date
_STOPWORDS = {"gmbh", "mbh", "gesmbh", "og", "kg", "ag", "eu", "e", "u", "co", "und", "familie", "firma",
              "herr", "frau", "ges", "ltd", "inc", "se"}
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


@dataclass(frozen=True)
class Posten:
    belegnr: str
    partner: str
    iban: str
    betrag: Decimal  # positive: money comes in, negative: money goes out
    faellig: str


@dataclass(frozen=True)
class Bewegung:
    nr: str
    datum: str | None
    betrag: Decimal
    name: str
    iban: str
    text: str


# --- input -----------------------------------------------------------------------------------

def betrag(raw: str) -> Decimal:
    """``2.400,00``, ``2400,00``, ``2400.00`` or ``-415,2``; raises ValueError otherwise."""
    value = re.sub(r"[\s€]|EUR", "", raw)
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", value):
        value = value.replace(".", "")
    if not re.fullmatch(r"-?\d+(\.\d{1,2})?", value):
        raise ValueError(f"'{raw}' ist kein Betrag wie 1.200,00")
    try:
        return Decimal(value)
    except InvalidOperation as exc:  # pragma: no cover - the pattern already excludes this
        raise ValueError(f"'{raw}' ist kein Betrag") from exc


def _datum(raw: str) -> str:
    for pattern in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Fälligkeit '{raw}' ist kein Datum TT.MM.JJJJ")


def _rows(text: str) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    text = text.lstrip("﻿")
    first = text.splitlines()[0] if text.strip() else ""
    reader = csv.reader(io.StringIO(text), delimiter=";" if ";" in first else ",")
    header = [name.strip().lower().replace("ä", "ae") for name in next(reader, [])]
    rows = []
    for line_no, values in enumerate(reader, start=2):
        if any(v.strip() for v in values):
            rows.append((line_no, {name: (values[i].strip() if i < len(values) else "")
                                   for i, name in enumerate(header)}))
    if len(rows) > MAX_ROWS:
        raise ValueError(f"mehr als {MAX_ROWS} Zeilen")
    return header, rows


def offene_posten(text: str) -> tuple[list[Posten], list[str]]:
    """Open items of a CSV; bad rows are skipped and named in the warnings."""
    header, rows = _rows(text)
    missing = [name for name in ("belegnr", "betrag") if name not in header]
    if missing:
        raise ValueError(f"Spalte fehlt: {', '.join(missing)} (erwartet belegnr;partner;iban;betrag;faellig)")
    items, warnings = [], []
    for line_no, row in rows:
        try:
            amount = betrag(row["betrag"])
            due = _datum(row["faellig"]) if row.get("faellig") else ""
        except ValueError as exc:
            warnings.append(f"offene Posten Zeile {line_no}: {exc}, übersprungen")
            continue
        if not row["belegnr"] or amount == 0:
            warnings.append(f"offene Posten Zeile {line_no}: Belegnummer oder Betrag fehlt, übersprungen")
            continue
        items.append(Posten(row["belegnr"], row.get("partner", ""), kennungen.normalize(row.get("iban", "")),
                            amount, due))
    return items, warnings


def _booking_sign(row: dict[str, str]) -> int:
    party = bmd.party(row)
    sign = 1 if party.startswith("D") else -1
    return -sign if row["buchcode"] == "2" else sign


def posten_aus_buchungen(text: str) -> tuple[list[Posten], list[str]]:
    """Customer and supplier invoices of a BMD import file; bank and other rows are no open items."""
    header, rows = _rows(text)
    missing = [name for name in ("konto", "gkonto", "belegnr", "belegdatum", "buchcode", "betrag", "text")
               if name not in header]
    if missing:
        raise ValueError(f"buchungen.csv: Pflichtspalte fehlt: {', '.join(missing)}")
    items, warnings = [], []
    for line_no, row in rows:
        if not row["belegnr"] or not bmd.party(row):
            continue
        try:
            amount = betrag(row["betrag"]) * _booking_sign(row)
            due = _datum(row["belegdatum"])
        except ValueError as exc:
            warnings.append(f"buchungen.csv Zeile {line_no}: {exc}, übersprungen")
            continue
        items.append(Posten(row["belegnr"], row["text"], "", amount, due))
    return items, warnings


def zusammenfuehren(*quellen: list[Posten]) -> tuple[list[Posten], list[str]]:
    """One list; a document number that appears twice is kept once (the first source wins)."""
    seen: dict[str, Posten] = {}
    warnings = []
    for item in (p for quelle in quellen for p in quelle):
        key = item.belegnr.upper()
        if key in seen:
            if seen[key].betrag != item.betrag:
                warnings.append(f"Beleg {item.belegnr} steht zweimal mit verschiedenen Beträgen in den offenen "
                                f"Posten; verwendet: {fmt(seen[key].betrag)}")
            continue
        seen[key] = item
    return list(seen.values()), warnings


def bewegungen(statements: list[camt.CamtStatement]) -> list[Bewegung]:
    """Booked movements; a batch entry with several details becomes one movement per detail."""
    result = []
    for statement in statements:
        prefix = f"{statement.index}/" if len(statements) > 1 else ""
        for entry in (e for e in statement.entries if e.status == "BOOK"):
            sign = 1 if entry.credit_debit_indicator == "CRDT" else -1
            details = entry.details or [camt.CamtDetail(amount=entry.amount)]
            for i, detail in enumerate(details, 1):
                nr = f"{prefix}{entry.index}" + (f".{i}" if len(details) > 1 else "")
                result.append(_movement(nr, entry, detail, sign))
    return result


def _movement(nr: str, entry: camt.CamtEntry, detail: camt.CamtDetail, sign: int) -> Bewegung:
    name, iban = bmd.counterparty(entry, detail)
    parts = (detail.remittance_information, detail.creditor_reference, detail.end_to_end_id, entry.description)
    return Bewegung(nr=nr, datum=entry.booking_date or entry.value_date, betrag=detail.amount * sign,
                    name=name or "", iban=kennungen.normalize(iban or ""),
                    text="\n".join(p for p in parts if p))


# --- matching --------------------------------------------------------------------------------

def fmt(value: Decimal) -> str:
    return f"{value.quantize(CENT):.2f}".replace(".", ",")


def _reference(belegnr: str) -> re.Pattern | None:
    """The document number as a whole word; separators may differ (AR-9, AR 9, AR9).

    A number is never read out of a longer number: "120" does not match "120,00" or "12.11.2026".
    """
    parts = [p for p in re.split(f"{_SEPARATORS}+", belegnr) if p]
    if sum(len(p) for p in parts) < 3:
        return None  # "9" would match any number in the text
    body = f"{_SEPARATORS}?".join(re.escape(p) for p in parts)
    before = rf"(?<!\d{_NUMBER_JOINT})" if parts[0][0].isdigit() else ""
    after = rf"(?!{_NUMBER_JOINT}\d)" if parts[-1][-1].isdigit() else ""
    return re.compile(rf"(?<![A-Za-z0-9]){before}{body}(?![A-Za-z0-9]){after}", re.IGNORECASE)


def _tokens(name: str) -> set[str]:
    plain = unicodedata.normalize("NFKC", name).lower().translate(_UMLAUTS)
    return {t for t in re.split(r"[^a-z0-9]+", plain)
            if len(t) >= 3 and not t.isdigit() and t not in _STOPWORDS}  # years and document numbers are no name


def aehnlich(a: str, b: str) -> bool:
    """Same partner by name: a shared significant word, or nearly the same spelling."""
    left, right = _tokens(a), _tokens(b)
    if not left or not right:
        return False
    return bool(left & right) or SequenceMatcher(None, " ".join(sorted(left)), " ".join(sorted(right))).ratio() >= NAME_RATIO


def _same_partner(bewegung: Bewegung, item: Posten) -> bool:
    return bool(bewegung.iban and bewegung.iban == item.iban) or aehnlich(bewegung.name, item.partner)


def _art(paid: Decimal, due: Decimal) -> tuple[str, Decimal]:
    """Category and difference (paid minus due, both as absolute amounts)."""
    difference = paid - due
    if difference == 0:
        return "vollstaendig", difference
    if difference > 0:
        return "ueberzahlung", difference
    return ("skonto" if -difference <= due * SKONTO_MAX else "teilzahlung"), difference


class _Abgleich:
    def __init__(self, items: list[Posten]):
        self.items = items
        self.frei = list(items)
        self.vergeben: dict[str, str] = {}  # belegnr -> movement nr
        self.ergebnis: dict[str, dict] = {}

    def zuordnen(self, b: Bewegung, posten: list[Posten], stufe: int, grund: str) -> None:
        total = sum((p.betrag for p in posten), Decimal(0))
        art, difference = _art(abs(b.betrag), abs(total))
        for item in posten:
            self.frei.remove(item)
            self.vergeben[item.belegnr] = b.nr
        entry = {"status": "zugeordnet", "belege": [p.belegnr for p in posten], "stufe": stufe,
                 "stufe_name": STUFEN[stufe], "art": art, "sammelzahlung": len(posten) > 1,
                 "differenz": fmt(difference), "begruendung": grund}
        if art == "skonto":
            entry["skonto_prozent"] = fmt(-difference / abs(total) * 100)
        self.ergebnis[b.nr] = entry

    def mehrdeutig(self, b: Bewegung, gruppen: list[list[Posten]], stufe: int, grund: str) -> None:
        self.ergebnis[b.nr] = {"status": "mehrdeutig", "stufe": stufe, "stufe_name": STUFEN[stufe],
                               "kandidaten": [[p.belegnr for p in g] for g in gruppen[:MAX_KANDIDATEN]],
                               "begruendung": grund}

    def stufe_referenz(self, b: Bewegung) -> None:
        named = [p for p in self.items if (pattern := _reference(p.belegnr)) and pattern.search(b.text)]
        if not named:
            return
        frei = [p for p in named if p in self.frei]
        taken = [f"{p.belegnr} (Bewegung {self.vergeben[p.belegnr]})" for p in named if p not in self.frei]
        if not frei:
            self.mehrdeutig(b, [named], 1, f"Verwendungszweck nennt {', '.join(taken)}, bereits zugeordnet: "
                                           "doppelt bezahlt oder Restzahlung?")
            return
        total = sum((p.betrag for p in frei), Decimal(0))
        if total == 0 or (total > 0) != (b.betrag > 0):
            self.mehrdeutig(b, [frei], 1, "Verwendungszweck nennt den Beleg, aber die Zahlungsrichtung passt "
                                          "nicht zum offenen Posten")
            return
        grund = f"Belegnummer {', '.join(p.belegnr for p in frei)} im Verwendungszweck"
        if taken:
            grund += f"; außerdem genannt und schon zugeordnet: {', '.join(taken)}"
        self.zuordnen(b, frei, 1, grund)

    def _exakt(self, b: Bewegung, stufe: int, passt, grund: str) -> None:
        candidates = [p for p in self.frei if p.betrag == b.betrag and passt(p)]
        if len(candidates) == 1:
            self.zuordnen(b, candidates, stufe, f"{grund} wie der offene Posten")
        elif candidates:
            self.mehrdeutig(b, [[p] for p in candidates], stufe,
                            f"{len(candidates)} offene Posten passen gleich gut ({grund})")

    def stufe_iban(self, b: Bewegung) -> None:
        if b.iban:
            self._exakt(b, 2, lambda p: p.iban == b.iban, "gleiche IBAN, gleicher Betrag")

    def stufe_name(self, b: Bewegung) -> None:
        self._exakt(b, 3, lambda p: aehnlich(b.name, p.partner), "gleicher Betrag, ähnlicher Name")

    def stufe_sammel(self, b: Bewegung) -> None:
        group = [p for p in self.frei if (p.betrag > 0) == (b.betrag > 0) and _same_partner(b, p)]
        group = group[:MAX_PARTNER_POSTEN]
        hits = [list(c) for n in range(2, min(MAX_SAMMEL_POSTEN, len(group)) + 1)
                for c in combinations(group, n) if sum((p.betrag for p in c), Decimal(0)) == b.betrag]
        if len(hits) == 1:
            self.zuordnen(b, hits[0], 4, f"Summe von {' + '.join(p.belegnr for p in hits[0])} ergibt genau "
                                         "den Betrag, gleicher Partner")
        elif hits:
            self.mehrdeutig(b, hits, 4, f"{len(hits)} Kombinationen offener Posten desselben Partners ergeben "
                                        "genau den Betrag")

    def hinweis(self, b: Bewegung) -> str:
        partner = [p for p in self.frei if (p.betrag > 0) == (b.betrag > 0) and _same_partner(b, p)]
        if partner:
            return "offene Posten desselben Partners: " + ", ".join(f"{p.belegnr} ({fmt(p.betrag)})"
                                                                     for p in partner[:MAX_KANDIDATEN])
        same = [p for p in self.frei if p.betrag == b.betrag]
        if same:
            return "gleicher Betrag, anderer Name: " + ", ".join(p.belegnr for p in same[:MAX_KANDIDATEN])
        return ""


def _bewegung_data(b: Bewegung) -> dict:
    return {"bewegung": b.nr, "datum": b.datum, "betrag": fmt(b.betrag), "gegenpartei": b.name or None}


def abgleichen(movements: list[Bewegung], items: list[Posten]) -> dict:
    """``zugeordnet``, ``mehrdeutig``, ``offen_bank``, ``offen_posten`` and ``summen``."""
    run = _Abgleich(items)
    for stage in (run.stufe_referenz, run.stufe_iban, run.stufe_name, run.stufe_sammel):
        for b in movements:
            if b.nr not in run.ergebnis:
                stage(b)
    zugeordnet, mehrdeutig, offen_bank = [], [], []
    for b in movements:
        entry = run.ergebnis.get(b.nr)
        if entry is None:
            offen_bank.append({**_bewegung_data(b), "text": b.text or None, "hinweis": run.hinweis(b) or None})
        else:
            target = zugeordnet if entry.pop("status") == "zugeordnet" else mehrdeutig
            target.append({**_bewegung_data(b), **entry})
    candidates: dict[str, list[str]] = {}
    for entry in mehrdeutig:
        for belegnr in {n for group in entry["kandidaten"] for n in group}:
            candidates.setdefault(belegnr, []).append(entry["bewegung"])
    offen_posten = [{"belegnr": p.belegnr, "partner": p.partner or None, "betrag": fmt(p.betrag),
                     "faellig": p.faellig or None, "kandidat_fuer": candidates.get(p.belegnr, [])}
                    for p in run.frei]
    return {"zugeordnet": zugeordnet, "mehrdeutig": mehrdeutig, "offen_bank": offen_bank,
            "offen_posten": offen_posten, "summen": _summen(movements, run, zugeordnet, mehrdeutig, offen_bank)}


def _summe(values) -> str:
    return fmt(sum((Decimal(v.replace(",", ".")) for v in values), Decimal(0)))


def _summen(movements, run, zugeordnet, mehrdeutig, offen_bank) -> dict:
    return {"bewegungen": len(movements), "zugeordnet": len(zugeordnet), "mehrdeutig": len(mehrdeutig),
            "offen_bank": len(offen_bank), "offen_posten": len(run.frei),
            "betrag_zugeordnet": _summe(e["betrag"] for e in zugeordnet),
            "betrag_mehrdeutig": _summe(e["betrag"] for e in mehrdeutig),
            "betrag_offen_bank": _summe(e["betrag"] for e in offen_bank),
            "offen_forderungen": fmt(sum((p.betrag for p in run.frei if p.betrag > 0), Decimal(0))),
            "offen_verbindlichkeiten": fmt(sum((p.betrag for p in run.frei if p.betrag < 0), Decimal(0))),
            "skonto_gewaehrt": _skonto(zugeordnet, incoming=True),
            "skonto_erhalten": _skonto(zugeordnet, incoming=False)}


def _skonto(zugeordnet: list[dict], incoming: bool) -> str:
    """Cash discount granted to customers (money in) or taken from suppliers (money out)."""
    return _summe(e["differenz"].lstrip("-") for e in zugeordnet
                  if e["art"] == "skonto" and (not e["betrag"].startswith("-")) == incoming)


# --- report ----------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return str(value or "").replace("|", "/").replace("\n", " ").strip()


def _table(header: list[str], rows: list[list[object]]) -> list[str]:
    if not rows:
        return ["Keine."]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _kategorie(entry: dict) -> str:
    label = ART[entry["art"]]
    if entry["art"] == "skonto":
        label += f" {entry['skonto_prozent']} % ({entry['differenz'].lstrip('-')})"
    elif entry["art"] == "teilzahlung":
        label += f", Rest {entry['differenz'].lstrip('-')} offen"
    elif entry["art"] == "ueberzahlung":
        label += f" {entry['differenz']}"
    return ("Sammelzahlung, " if entry["sammelzahlung"] else "") + label


def _kopf(auszuege: list[dict]) -> list[str]:
    lines = []
    for a in auszuege:
        check = {True: "stimmt", False: "stimmt NICHT", None: "keine Salden im Auszug"}[a["saldenpruefung"]]
        lines.append(f"Kontoauszug {a['auszug']}, Konto {a['konto']}, {a['von'] or '?'} bis {a['bis'] or '?'}; "
                     f"Saldenprüfung: {check}.")
    return lines


def markdown(result: dict) -> str:
    s = result["summen"]
    lines = ["# Bankabstimmung", "", *_kopf(result["auszuege"]), "", "## Zusammenfassung", ""]
    lines += _table(["", "Anzahl", "Betrag"], [
        ["Zugeordnet", s["zugeordnet"], s["betrag_zugeordnet"]],
        ["Mehrdeutig (Rückfrage)", s["mehrdeutig"], s["betrag_mehrdeutig"]],
        ["Bankbewegungen ohne Posten", s["offen_bank"], s["betrag_offen_bank"]],
        ["Offene Posten ohne Zahlung", s["offen_posten"], ""],
        ["– davon Forderungen", "", s["offen_forderungen"]],
        ["– davon Verbindlichkeiten", "", s["offen_verbindlichkeiten"]],
        ["Skonto an Kunden gewährt", "", s["skonto_gewaehrt"]],
        ["Skonto von Lieferanten erhalten", "", s["skonto_erhalten"]]])
    lines += ["", "## Zugeordnet", ""]
    lines += _table(["Bewegung", "Datum", "Betrag", "Gegenpartei", "Beleg", "Stufe", "Kategorie", "Begründung"],
                    [[e["bewegung"], e["datum"], e["betrag"], e["gegenpartei"], ", ".join(e["belege"]),
                      f"{e['stufe']} {e['stufe_name']}", _kategorie(e), e["begruendung"]]
                     for e in result["zugeordnet"]])
    lines += ["", "## Mehrdeutig – nicht zugeordnet, Rückfrage", ""]
    lines += _table(["Bewegung", "Datum", "Betrag", "Gegenpartei", "Kandidaten", "Begründung"],
                    [[e["bewegung"], e["datum"], e["betrag"], e["gegenpartei"],
                      " oder ".join(" + ".join(g) for g in e["kandidaten"]), e["begruendung"]]
                     for e in result["mehrdeutig"]])
    lines += ["", "## Bankbewegungen ohne Posten", ""]
    lines += _table(["Bewegung", "Datum", "Betrag", "Gegenpartei", "Text", "Hinweis"],
                    [[e["bewegung"], e["datum"], e["betrag"], e["gegenpartei"], e["text"], e["hinweis"]]
                     for e in result["offen_bank"]])
    lines += ["", "## Offene Posten ohne Zahlung", ""]
    lines += _table(["Beleg", "Partner", "Betrag", "Fällig", "Hinweis"],
                    [[p["belegnr"], p["partner"], p["betrag"], p["faellig"],
                      f"Kandidat für Bewegung {', '.join(p['kandidat_fuer'])}" if p["kandidat_fuer"] else ""]
                     for p in result["offen_posten"]])
    if result["warnungen"]:
        lines += ["", "## Warnungen", "", *[f"- {w}" for w in result["warnungen"]]]
    return "\n".join(lines) + "\n"


# --- MCP tool --------------------------------------------------------------------------------

def _items(arguments: dict) -> tuple[list[Posten], list[str], set[Path]]:
    from .mcp import Fehler

    sources, warnings, paths = [], [], set()
    for key, reader in (("offene_posten", offene_posten), ("buchungen", posten_aus_buchungen)):
        if arguments.get(key) is None:
            continue
        source = bmd.datei(arguments, key, ".csv", bmd.MAX_IMPORT_BYTES)
        try:
            items, notes = reader(bmd.read_text(source))
        except ValueError as exc:
            raise Fehler(f"{source.name}: {exc}") from exc
        sources.append(items)
        warnings += notes
        paths.add(source)
    if not sources:
        raise Fehler("offene_posten (CSV der offenen Posten) oder buchungen (buchungen.csv) angeben.")
    items, notes = zusammenfuehren(*sources)
    return items, warnings + notes, paths


def _ausgabe(arguments: dict, inputs: set[Path]) -> Path | None:
    from .mcp import Fehler, path

    if arguments.get("ausgabe") is None:
        return None
    target = path(arguments["ausgabe"], "ausgabe")
    if target.suffix.lower() != ".md" or not target.parent.is_dir() or target in inputs:
        raise Fehler(f"ausgabe muss eine .md-Datei in einem vorhandenen Ordner sein, die keine Eingabe ist, "
                     f"z. B. ...\\abstimmung.md: {target}")
    return target


def _auszug(data: dict) -> dict:
    return {**{k: data[k] for k in ("auszug", "konto", "von", "bis")},
            "saldenpruefung": data["saldenpruefung"]["stimmt"]}


def tool(arguments: dict) -> dict:
    """``bank_abgleichen``: read statement and open items, match, optionally write abstimmung.md."""
    source = bmd.datei(arguments, "kontoauszug", ".xml", camt.MAX_XML_BYTES)
    statements = bmd.read_statements(source)
    items, warnings, inputs = _items(arguments)
    target = _ausgabe(arguments, {source, *inputs})
    data = [bmd.statement_data(s) for s in statements]
    result = {"kontoauszug": str(source), "auszuege": [_auszug(d) for d in data],
              **abgleichen(bewegungen(statements), items),
              "warnungen": [w for d in data for w in d["warnungen"]] + warnings}
    if target is not None:
        target.write_text(markdown(result), encoding="utf-8")
        result["abstimmung_md"] = str(target)
    return result
