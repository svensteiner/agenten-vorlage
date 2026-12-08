"""Payment proposal: due supplier invoices as a SEPA credit transfer file for approval in banking.

Open items use the CSV of the bank reconciliation (``belegnr;partner;iban;betrag;faellig``,
``betrag`` negative for a payable) plus the optional columns ``skonto_prozent`` and
``skonto_bis``. An invoice is proposed when it is due by the cut-off date (``stichtag``) or when
its cash discount period ends by then and the execution date still lies within it. The bank
executes on TARGET2 business days only: a requested execution on a weekend or a TARGET2 holiday
(1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December) moves to the next business day,
and a discount that ends in between is reported as lost instead of being deducted. Every IBAN is
checked (mod 97) and, with a supplier master file (``partner;iban``, optional ``bic``), compared
with the known bank details: a different IBAN never goes into the file but becomes a question.
Credit notes of the same supplier (positive amounts of a partner that also has payables) are
offset against the proposed invoices, oldest first; a rest is reported.

The result is ``zahlungsvorschlag.xml`` (ISO 20022 pain.001.001.09, one batch, NbOfTxs and
CtrlSum on both levels, EndToEndId = document number), built with ``xml.etree`` and checked for
the mandatory fields before it is written, and ``zahlungsvorschlag.md``. Element names follow
the public ISO 20022 message definition; no third-party code is copied. This module never pays
and never contacts a bank: it writes two files that a person uploads and approves in banking.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import bmd, kennungen
from .abstimmung import fmt
from .mcp import Fehler, text
from .tabellen import datei, parse_any_amount, parse_date, read_table, read_text, records

NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
CENT = Decimal("0.01")
MAX_SKONTO_PROZENT = Decimal(10)
MAX_ROWS = 5000
MAX_NAME = 70
MAX_VERWENDUNG = 140
XML_NAME, MD_NAME = "zahlungsvorschlag.xml", "zahlungsvorschlag.md"
POSTEN_SPALTEN = ("belegnr", "partner", "iban", "betrag", "faellig")
_SEPA_ID = re.compile(r"^[A-Za-z0-9/\-?:().,'+ ]{1,35}$")
_BIC = re.compile(r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$")
_FORBIDDEN = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
SKONTO_VERPASST = "Skontofrist endet vor dem nächsten Bankarbeitstag"
HINWEIS = ("Das Werkzeug zahlt nicht und spricht mit keiner Bank. Die Datei wird im Online-Banking "
           "hochgeladen und dort von einer zeichnungsberechtigten Person geprüft und freigegeben.")


@dataclass(frozen=True)
class Posten:
    belegnr: str
    partner: str
    iban: str
    betrag: Decimal  # negative: payable, positive: credit note or receivable
    faellig: date | None
    skonto_prozent: Decimal | None
    skonto_bis: date | None


@dataclass(frozen=True)
class Zahlung:
    posten: Posten
    iban: str
    bic: str | None
    skonto: Decimal
    gutschrift: Decimal
    gutschriften: tuple[str, ...]
    hinweis: str

    @property
    def rechnung(self) -> Decimal:
        return -self.posten.betrag

    @property
    def betrag(self) -> Decimal:
        return self.rechnung - self.skonto - self.gutschrift


# --- input -----------------------------------------------------------------------------------

def _key(name: str) -> str:
    return " ".join(name.casefold().split())


def _prozent(raw: str) -> Decimal:
    value = parse_any_amount(raw)
    if not 0 < value <= MAX_SKONTO_PROZENT:
        raise ValueError(f"Skonto {raw} % liegt nicht über 0 und bis {MAX_SKONTO_PROZENT} %")
    return value


def _ascii_header(content: str) -> str:
    """``fällig`` or ``Fällig`` in the header line is ``faellig``; the rows stay as they are."""
    head, newline, rest = content.lstrip("﻿").partition("\n")
    return head.lower().replace("ä", "ae") + newline + rest


def _table(name: str, content: str, required: tuple[str, ...], optional: tuple[str, ...]) -> list[dict]:
    rows, problems = read_table(name, _ascii_header(content), required, optional)
    if problems:
        raise Fehler(problems[0])
    if len(rows) > MAX_ROWS:
        raise Fehler(f"{name}: mehr als {MAX_ROWS} Zeilen")
    return rows


def offene_posten(name: str, content: str) -> tuple[list[Posten], list[str]]:
    """The readable open items and the problems of every other row (file and line named)."""
    problems: list[str] = []
    rows = _table(name, content, POSTEN_SPALTEN, ("skonto_prozent", "skonto_bis"))
    parsed = records(rows, {"belegnr": str, "betrag": parse_any_amount}, problems,
                     {"partner": str, "iban": kennungen.normalize, "faellig": parse_date,
                      "skonto_prozent": _prozent, "skonto_bis": parse_date})
    items = []
    for row in parsed:
        if row["betrag"] == 0:
            problems.append(f"{row['_zeile']}: Betrag ist 0")
            continue
        items.append(Posten(row["belegnr"], row["partner"] or "", row["iban"] or "", row["betrag"],
                            row["faellig"], row["skonto_prozent"], row["skonto_bis"]))
    return items, problems


def lieferantenstamm(name: str, content: str) -> tuple[dict[str, dict[str, str | None]], list[str]]:
    """{partner key: {IBAN: BIC or None}}; invalid IBANs and BICs are named and left out."""
    problems: list[str] = []
    stamm: dict[str, dict[str, str | None]] = {}
    rows = _table(name, content, ("partner", "iban"), ("bic",))
    for row in records(rows, {"partner": str, "iban": kennungen.normalize}, problems, {"bic": str}):
        if not kennungen.iban_pruefen(row["iban"])["gueltig"]:
            problems.append(f"{row['_zeile']}: IBAN ist ungültig, Eintrag nicht verwendet")
            continue
        bic = (row["bic"] or "").upper() or None
        if bic and not _BIC.match(bic):
            problems.append(f"{row['_zeile']}: BIC {bic} hat nicht das Format einer BIC, ohne BIC verwendet")
            bic = None
        stamm.setdefault(_key(row["partner"]), {})[row["iban"]] = bic
    return stamm, problems


# --- bank business days ----------------------------------------------------------------------

def ostersonntag(year: int) -> date:
    """Easter Sunday of the Gregorian calendar (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _target2_feiertage(year: int) -> set[date]:
    """The TARGET2 closing days besides weekends; national holidays (8 December ...) are not among them."""
    easter = ostersonntag(year)
    return {date(year, 1, 1), easter - timedelta(days=2), easter + timedelta(days=1), date(year, 5, 1),
            date(year, 12, 25), date(year, 12, 26)}


def bankarbeitstag(day: date) -> date:
    """``day`` itself when SEPA credit transfers settle on it (TARGET2), else the next such day."""
    while day.weekday() >= 5 or day in _target2_feiertage(day.year):
        day += timedelta(days=1)
    return day


def voriger_bankarbeitstag(day: date) -> date:
    """``day`` itself when it is a TARGET2 business day, else the previous such day."""
    while bankarbeitstag(day) != day:
        day -= timedelta(days=1)
    return day


# --- selection -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Lauf:
    stichtag: date
    gewuenscht: date  # requested execution date; the bank executes on the next business day
    skonto_nutzen: bool

    @property
    def ausfuehrung(self) -> date:
        return bankarbeitstag(self.gewuenscht)

    @property
    def verschoben(self) -> bool:
        return self.ausfuehrung != self.gewuenscht


def _skonto_betrag(basis: Decimal, prozent: Decimal) -> Decimal:
    return (basis * prozent / 100).quantize(CENT, ROUND_HALF_UP)


def _skonto(p: Posten, lauf: Lauf) -> Decimal:
    """The cash discount in euro when it may be taken on the execution date, else 0."""
    if not (lauf.skonto_nutzen and p.skonto_prozent and p.skonto_bis and lauf.ausfuehrung <= p.skonto_bis):
        return Decimal(0)
    return _skonto_betrag(-p.betrag, p.skonto_prozent)


def _skonto_verpasst(p: Posten, lauf: Lauf) -> bool:
    """The discount would hold on the requested day but ends before the bank executes."""
    return bool(lauf.skonto_nutzen and p.skonto_prozent and p.skonto_bis
                and lauf.gewuenscht <= p.skonto_bis < lauf.ausfuehrung)


def _verpasst_text(p: Posten, lauf: Lauf) -> str:
    return f"{SKONTO_VERPASST} (Skonto bis {p.skonto_bis:%d.%m.%Y}, Ausführung {lauf.ausfuehrung:%d.%m.%Y})"


def _faellig_bis_stichtag(p: Posten, lauf: Lauf) -> bool:
    due = p.faellig is not None and p.faellig <= lauf.stichtag
    discount_ends = _skonto(p, lauf) > 0 and p.skonto_bis <= lauf.stichtag
    return due or discount_ends


def _hinweis(p: Posten, lauf: Lauf) -> str:
    notes = []
    if p.faellig and p.faellig < lauf.ausfuehrung:
        notes.append(f"überfällig seit {p.faellig:%d.%m.%Y}")
    if _skonto_verpasst(p, lauf):
        notes.append(_verpasst_text(p, lauf) + ": kein Skonto abgezogen")
    elif p.skonto_prozent and p.skonto_bis and lauf.ausfuehrung > p.skonto_bis:
        notes.append(f"Skontofrist am {p.skonto_bis:%d.%m.%Y} abgelaufen")
    elif p.skonto_prozent and p.skonto_bis and not lauf.skonto_nutzen:
        notes.append("Skonto möglich, aber nicht genutzt")
    if p.skonto_prozent and not p.skonto_bis:
        notes.append("Skonto ohne Frist angegeben, nicht abgezogen")
    return "; ".join(notes)


def _empfaenger(p: Posten, stamm: dict | None) -> tuple[str, str | None] | str:
    """(IBAN, BIC) of the recipient, or the reason why the invoice cannot go into the file."""
    if stamm is None:
        iban, bic = p.iban, None
        if not iban:
            return "IBAN fehlt und kein Lieferantenstamm angegeben"
    else:
        known = stamm.get(_key(p.partner))
        if not known:
            return ("Lieferant nicht im Lieferantenstamm: Bankverbindung über die bekannte Telefonnummer "
                    "bestätigen, dann im Stamm erfassen")
        if not p.iban and len(known) > 1:
            return "Beleg nennt keine IBAN und der Lieferantenstamm hat mehrere: Rückfrage"
        iban = p.iban or next(iter(known))
        if iban not in known:
            return (f"IBAN weicht vom Lieferantenstamm ab (Beleg {iban}, Stamm {', '.join(known)}): Rückfrage "
                    "über die bekannte Telefonnummer, nicht in die Datei")
        bic = known[iban]
    check = kennungen.iban_pruefen(iban)
    if not check["gueltig"]:
        return f"IBAN {iban} ist ungültig ({'; '.join(check['fehler'])})"
    return iban, bic


def _sepa_problem(p: Posten) -> str | None:
    if not _SEPA_ID.match(p.belegnr) or p.belegnr.startswith("/") or p.belegnr.endswith("/") or "//" in p.belegnr:
        return "Belegnummer ist als SEPA-Referenz ungeeignet (bis 35 Zeichen: Buchstaben, Ziffern, / - ? : ( ) . , ' +)"
    if not p.partner.strip():
        return "Empfänger (partner) fehlt"
    return None


@dataclass
class _Ergebnis:
    zahlungen: list[Zahlung]
    nicht_aufgenommen: list[dict]
    spaeter: list[Posten]
    gutschriften: list[dict]
    forderungen: int


def _nicht(p: Posten, grund: str) -> dict:
    return {"belegnr": p.belegnr, "partner": p.partner or None, "betrag": fmt(p.betrag), "grund": grund}


def auswaehlen(items: list[Posten], lauf: Lauf, stamm: dict | None) -> _Ergebnis:
    """Which payables are paid in this run, which wait, which need a question; credits offset."""
    suppliers = {_key(p.partner) for p in items if p.betrag < 0}
    result = _Ergebnis([], [], [], [], 0)
    seen: set[str] = set()
    credits: dict[str, list[Posten]] = {}
    for p in items:
        if p.belegnr.casefold() in seen:
            result.nicht_aufgenommen.append(_nicht(p, "Belegnummer steht doppelt in den offenen Posten: "
                                                      "nur der erste Eintrag zählt, Dublette prüfen"))
            continue
        seen.add(p.belegnr.casefold())
        if p.betrag > 0:
            if _key(p.partner) in suppliers:
                credits.setdefault(_key(p.partner), []).append(p)
            else:
                result.forderungen += 1
            continue
        _einordnen(p, lauf, stamm, result)
    return _verrechnen(result, credits)


def _einordnen(p: Posten, lauf: Lauf, stamm: dict | None, result: _Ergebnis) -> None:
    if not _faellig_bis_stichtag(p, lauf) and _skonto_verpasst(p, lauf) and p.skonto_bis <= lauf.stichtag:
        rest = "Fälligkeit fehlt, bitte nachtragen" if p.faellig is None else "sonst Zahlung zur Fälligkeit"
        result.nicht_aufgenommen.append(_nicht(p, _verpasst_text(p, lauf) + ": Skonto nur mit Ausführung an "
                                                  f"einem früheren Bankarbeitstag; {rest}"))
        return
    if p.faellig is None and not _faellig_bis_stichtag(p, lauf):
        result.nicht_aufgenommen.append(_nicht(p, "Fälligkeit fehlt: nicht geschätzt, bitte nachtragen"))
        return
    if not _faellig_bis_stichtag(p, lauf):
        result.spaeter.append(p)
        return
    recipient = _sepa_problem(p) or _empfaenger(p, stamm)
    if isinstance(recipient, str):
        result.nicht_aufgenommen.append(_nicht(p, recipient))
        return
    iban, bic = recipient
    result.zahlungen.append(Zahlung(p, iban, bic, _skonto(p, lauf), Decimal(0), (), _hinweis(p, lauf)))


def _anrechnen(zahlung: Zahlung, notes: list[list]) -> Zahlung:
    """Use the open credit notes (``[belegnr, remaining]``, updated here) on one invoice. The cash
    discount is then taken only on the amount actually paid, never on the credited part."""
    used, names = Decimal(0), []
    for note in notes:
        take = min(note[1], zahlung.rechnung - used)
        if take > 0:
            note[1] -= take
            used += take
            names.append(note[0])
    if not used:
        return zahlung
    skonto = _skonto_betrag(zahlung.rechnung - used, zahlung.posten.skonto_prozent) if zahlung.skonto else Decimal(0)
    return replace(zahlung, skonto=skonto, gutschrift=used, gutschriften=tuple(names))


def _verrechnen(result: _Ergebnis, credits: dict[str, list[Posten]]) -> _Ergebnis:
    """Offset each supplier's credit notes against its proposed invoices, oldest due date first."""
    open_notes = {supplier: [[c.belegnr, c.betrag] for c in notes] for supplier, notes in credits.items()}
    order = sorted(result.zahlungen, key=lambda z: (z.posten.faellig or date.max, z.posten.belegnr))
    paid = [_anrechnen(z, open_notes.get(_key(z.posten.partner), [])) for z in order]
    for supplier, notes in credits.items():
        total = sum((c.betrag for c in notes), Decimal(0))
        rest = sum((note[1] for note in open_notes[supplier]), Decimal(0))
        used = total - rest
        result.gutschriften.append({"belege": [c.belegnr for c in notes], "partner": notes[0].partner,
                                    "betrag": fmt(total), "verrechnet": fmt(used), "rest": fmt(rest),
                                    "status": _gutschrift_status(total, used)})
    result.zahlungen = [z for z in paid if z.betrag > 0]
    result.nicht_aufgenommen += [_nicht(z.posten, f"durch Gutschrift {', '.join(z.gutschriften)} vollständig "
                                                  "verrechnet, keine Überweisung")
                                 for z in paid if z.betrag <= 0]
    return result


def _gutschrift_status(total: Decimal, used: Decimal) -> str:
    if used == total:
        return "verrechnet"
    if used == 0:
        return "nicht verrechnet: keine fällige Rechnung dieses Lieferanten im Lauf, Rückfrage"
    return f"teilweise verrechnet, Rest {fmt(total - used)} offen: Rückfrage (Rückzahlung oder nächster Lauf)"


# --- pain.001 --------------------------------------------------------------------------------

def _clean(value: str, limit: int) -> str:
    return _CONTROL.sub(" ", value).strip()[:limit]


def _sub(parent: ET.Element, path_: str, value: str | None = None, **attrib: str) -> ET.Element:
    """Create ``a/b/c`` below ``parent`` and set the text of the last element."""
    element = parent
    for tag in path_.split("/"):
        element = ET.SubElement(element, f"{{{NS}}}{tag}")
    element.attrib.update(attrib)
    if value is not None:
        element.text = value
    return element


def _prozent_text(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def verwendungszweck(z: Zahlung) -> str:
    parts = [z.posten.belegnr]
    if z.skonto:
        parts.append(f"abzgl. {_prozent_text(z.posten.skonto_prozent)} % Skonto {fmt(z.skonto)}")
    if z.gutschrift:
        parts.append(f"abzgl. Gutschrift {', '.join(z.gutschriften)} {fmt(z.gutschrift)}")
    return _clean(" ".join(parts), MAX_VERWENDUNG)


def _amount(value: Decimal) -> str:
    return f"{value.quantize(CENT):.2f}"


def nachrichten_id(zahlungen: list[Zahlung], auftraggeber_iban: str, lauf: Lauf) -> str:
    """Same proposal, same id: the bank's duplicate check then refuses a second upload."""
    content = "|".join([auftraggeber_iban, lauf.ausfuehrung.isoformat()]
                       + [f"{z.posten.belegnr};{z.iban};{_amount(z.betrag)}" for z in zahlungen])
    return f"ZV{lauf.stichtag:%Y%m%d}-{hashlib.sha256(content.encode()).hexdigest()[:16].upper()}"


def pain001(zahlungen: list[Zahlung], auftraggeber: dict, lauf: Lauf, jetzt: datetime) -> bytes:
    """The pain.001.001.09 document: one batch, one transaction per invoice."""
    ET.register_namespace("", NS)
    total = _amount(sum((z.betrag for z in zahlungen), Decimal(0)))
    msg_id = nachrichten_id(zahlungen, auftraggeber["iban"], lauf)
    root = ET.Element(f"{{{NS}}}Document")
    initiation = _sub(root, "CstmrCdtTrfInitn")
    header = _sub(initiation, "GrpHdr")
    _sub(header, "MsgId", msg_id)
    _sub(header, "CreDtTm", jetzt.replace(microsecond=0).isoformat())
    _sub(header, "NbOfTxs", str(len(zahlungen)))
    _sub(header, "CtrlSum", total)
    _sub(header, "InitgPty/Nm", auftraggeber["name"])
    batch = _sub(initiation, "PmtInf")
    for tag, value in (("PmtInfId", f"{msg_id}-1"), ("PmtMtd", "TRF"), ("BtchBookg", "true"),
                       ("NbOfTxs", str(len(zahlungen))), ("CtrlSum", total), ("PmtTpInf/SvcLvl/Cd", "SEPA"),
                       ("ReqdExctnDt/Dt", lauf.ausfuehrung.isoformat()), ("Dbtr/Nm", auftraggeber["name"]),
                       ("DbtrAcct/Id/IBAN", auftraggeber["iban"])):
        _sub(batch, tag, value)
    if auftraggeber.get("bic"):
        _sub(batch, "DbtrAgt/FinInstnId/BICFI", auftraggeber["bic"])
    else:
        _sub(batch, "DbtrAgt/FinInstnId/Othr/Id", "NOTPROVIDED")
    _sub(batch, "ChrgBr", "SLEV")
    for z in zahlungen:
        _transaktion(batch, z)
    ET.indent(root)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


def _transaktion(batch: ET.Element, z: Zahlung) -> None:
    tx = _sub(batch, "CdtTrfTxInf")
    _sub(tx, "PmtId/EndToEndId", z.posten.belegnr)
    _sub(tx, "Amt/InstdAmt", _amount(z.betrag), Ccy="EUR")
    if z.bic:
        _sub(tx, "CdtrAgt/FinInstnId/BICFI", z.bic)
    _sub(tx, "Cdtr/Nm", _clean(z.posten.partner, MAX_NAME))
    _sub(tx, "CdtrAcct/Id/IBAN", z.iban)
    _sub(tx, "RmtInf/Ustrd", verwendungszweck(z))


_PFLICHT_KOPF = ("GrpHdr/MsgId", "GrpHdr/CreDtTm", "GrpHdr/NbOfTxs", "GrpHdr/CtrlSum", "GrpHdr/InitgPty/Nm")
_PFLICHT_BATCH = ("PmtInfId", "PmtMtd", "NbOfTxs", "CtrlSum", "PmtTpInf/SvcLvl/Cd", "ReqdExctnDt/Dt", "Dbtr/Nm",
                  "DbtrAcct/Id/IBAN", "DbtrAgt/FinInstnId", "ChrgBr")
_PFLICHT_TX = ("PmtId/EndToEndId", "Amt/InstdAmt", "Cdtr/Nm", "CdtrAcct/Id/IBAN")
_FEST = {"PmtMtd": "TRF", "PmtTpInf/SvcLvl/Cd": "SEPA", "ChrgBr": "SLEV"}


def _q(path_: str) -> str:
    return "/".join(f"{{{NS}}}{tag}" for tag in path_.split("/"))


def _value(parent: ET.Element, path_: str) -> str:
    element = parent.find(_q(path_))
    return "" if element is None else (element.text or "").strip()


def _present(parent: ET.Element, path_: str) -> bool:
    """The element exists and holds a value or child elements."""
    element = parent.find(_q(path_))
    return element is not None and bool((element.text or "").strip() or len(element))


def _decimal(raw: str) -> Decimal | None:
    return Decimal(raw) if re.fullmatch(r"\d+(\.\d{1,2})?", raw) else None


def struktur_pruefen(data: bytes) -> list[str]:
    """Mandatory fields, fixed codes, IBANs and both control sums of a pain.001.001.09 file."""
    if _FORBIDDEN.search(data):
        return ["XML mit DOCTYPE- oder ENTITY-Deklaration"]
    try:
        root = ET.fromstring(data)  # nosec B314 - DOCTYPE/ENTITY rejected above
    except ET.ParseError as exc:
        return [f"kein gültiges XML: {exc}"]
    initiation = root.find(_q("CstmrCdtTrfInitn"))
    if root.tag != f"{{{NS}}}Document" or initiation is None:
        return ["kein pain.001.001.09-Dokument (Document/CstmrCdtTrfInitn fehlt)"]
    problems = [f"Pflichtfeld {p} fehlt" for p in _PFLICHT_KOPF if not _present(initiation, p)]
    batches = initiation.findall(_q("PmtInf"))
    if not batches:
        problems.append("Pflichtfeld PmtInf fehlt")
    amounts: list[Decimal] = []
    for batch in batches:
        problems += _batch_problems(batch, amounts)
    problems += _summen_problems(_value(initiation, "GrpHdr/NbOfTxs"), _value(initiation, "GrpHdr/CtrlSum"),
                                 amounts, "GrpHdr")
    return problems


def _batch_problems(batch: ET.Element, all_amounts: list[Decimal]) -> list[str]:
    problems = [f"Pflichtfeld PmtInf/{p} fehlt" for p in _PFLICHT_BATCH if not _present(batch, p)]
    problems += [f"PmtInf/{p} muss {v} sein" for p, v in _FEST.items() if _value(batch, p) not in ("", v)]
    if _value(batch, "DbtrAcct/Id/IBAN") and not kennungen.iban_pruefen(_value(batch, "DbtrAcct/Id/IBAN"))["gueltig"]:
        problems.append("IBAN des Auftraggebers ist ungültig")
    amounts, ids = [], set()
    transactions = batch.findall(_q("CdtTrfTxInf"))
    if not transactions:
        problems.append("PmtInf enthält keine Überweisung")
    for tx in transactions:
        problems += _tx_problems(tx, amounts, ids)
    all_amounts += amounts
    return problems + _summen_problems(_value(batch, "NbOfTxs"), _value(batch, "CtrlSum"), amounts, "PmtInf")


def _tx_problems(tx: ET.Element, amounts: list[Decimal], ids: set[str]) -> list[str]:
    ref = _value(tx, "PmtId/EndToEndId") or "?"
    problems = [f"Überweisung {ref}: Pflichtfeld {p} fehlt" for p in _PFLICHT_TX if not _present(tx, p)]
    if ref in ids:
        problems.append(f"EndToEndId {ref} kommt doppelt vor")
    ids.add(ref)
    instructed = tx.find(_q("Amt/InstdAmt"))
    amount = _decimal(_value(tx, "Amt/InstdAmt"))
    if amount is None or amount <= 0 or instructed is None or instructed.get("Ccy") != "EUR":
        problems.append(f"Überweisung {ref}: Betrag muss positiv in EUR mit höchstens zwei Nachkommastellen sein")
    else:
        amounts.append(amount)
    iban = _value(tx, "CdtrAcct/Id/IBAN")
    if iban and not kennungen.iban_pruefen(iban)["gueltig"]:
        problems.append(f"Überweisung {ref}: IBAN des Empfängers ist ungültig")
    return problems


def _summen_problems(count: str, total: str, amounts: list[Decimal], where: str) -> list[str]:
    problems = []
    if count and count != str(len(amounts)):
        problems.append(f"{where}/NbOfTxs {count} passt nicht zu {len(amounts)} Überweisungen")
    if total and _decimal(total) != sum(amounts, Decimal(0)):
        problems.append(f"{where}/CtrlSum {total} passt nicht zur Summe {_amount(sum(amounts, Decimal(0)))}")
    return problems


# --- report ----------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return str(value or "").replace("|", "/").replace("\n", " ").strip()


def _md_table(header: list[str], rows: list[list[object]]) -> list[str]:
    if not rows:
        return ["Keine."]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _verschoben_satz(result: dict) -> str:
    if not result["ausfuehrung_gewuenscht"]:
        return ""
    return (f" Der {result['ausfuehrung_gewuenscht']} ist kein Bankarbeitstag (TARGET2); "
            f"die Bank führt am {result['ausfuehrung']} aus.")


def markdown(result: dict) -> str:
    s = result["summen"]
    lines = ["# Zahlungsvorschlag", "",
             f"Auftraggeber: {result['auftraggeber']['name']}, IBAN {result['auftraggeber']['iban']}. "
             f"Ausführung {result['ausfuehrung']}, Stichtag {result['stichtag']}.{_verschoben_satz(result)}", "",
             f"**Nichts ist bezahlt.** {HINWEIS}", "", "## Zusammenfassung", ""]
    lines += _md_table(["", "Anzahl", "Betrag"], [
        ["Überweisungen in der Datei", s["anzahl"], s["summe"]],
        ["Skontoersparnis", "", s["skonto"]],
        ["Durch Gutschriften verrechnet", "", s["verrechnet"]],
        ["Nicht aufgenommen (Rückfrage)", s["nicht_aufgenommen"], ""],
        ["Noch nicht fällig", s["spaeter"], s["spaeter_betrag"]],
        ["Forderungen (nicht Teil des Zahlungslaufs)", s["forderungen_ignoriert"], ""]])
    lines += ["", "## Überweisungen", ""]
    lines += _md_table(["Beleg", "Empfänger", "IBAN", "Fällig", "Rechnung", "Skonto", "Gutschrift", "Zahlbetrag",
                        "Hinweis"],
                       [[z["belegnr"], z["partner"], z["iban"], z["faellig"], z["rechnung"], z["skonto"],
                         z["gutschrift"], z["betrag"], z["hinweis"]] for z in result["zahlungen"]])
    lines += ["", "## Nicht aufgenommen – Rückfrage", ""]
    lines += _md_table(["Beleg", "Partner", "Betrag", "Grund"],
                       [[n["belegnr"], n["partner"], n["betrag"], n["grund"]] for n in result["nicht_aufgenommen"]])
    lines += ["", "## Gutschriften", ""]
    lines += _md_table(["Belege", "Partner", "Betrag", "Verrechnet", "Status"],
                       [[", ".join(g["belege"]), g["partner"], g["betrag"], g["verrechnet"], g["status"]]
                        for g in result["gutschriften"]])
    lines += ["", "## Noch nicht fällig", ""]
    lines += _md_table(["Beleg", "Partner", "Betrag", "Fällig", "Skonto bis"],
                       [[p["belegnr"], p["partner"], p["betrag"], p["faellig"], p["skonto_bis"]]
                        for p in result["spaeter_faellig"]])
    if result["warnungen"]:
        lines += ["", "## Warnungen", "", *[f"- {w}" for w in result["warnungen"]]]
    return "\n".join(lines) + "\n"


# --- MCP tool --------------------------------------------------------------------------------

def _datum(arguments: dict, key: str, default: date | None = None) -> date:
    if arguments.get(key) is None and default is not None:
        return default
    try:
        return parse_date(text(arguments.get(key), key, limit=20))
    except ValueError as exc:
        raise Fehler(f"{key}: {exc}") from exc


def _lauf(arguments: dict) -> Lauf:
    stichtag = _datum(arguments, "stichtag")
    skonto = arguments.get("skonto_nutzen", True)
    if not isinstance(skonto, bool):
        raise Fehler("skonto_nutzen ist true oder false.")
    return Lauf(stichtag, _datum(arguments, "ausfuehrung", stichtag), skonto)


def _auftraggeber(arguments: dict) -> dict:
    name = _clean(text(arguments.get("auftraggeber_name"), "auftraggeber_name", limit=200), MAX_NAME)
    check = kennungen.iban_pruefen(text(arguments.get("auftraggeber_iban"), "auftraggeber_iban", limit=60))
    if not check["gueltig"]:
        raise Fehler(f"auftraggeber_iban ist ungültig: {'; '.join(check['fehler'])}")
    raw_bic = arguments.get("auftraggeber_bic")
    bic = text(raw_bic, "auftraggeber_bic", limit=20).upper() if raw_bic not in (None, "") else None
    if bic and not _BIC.match(bic):
        raise Fehler(f"auftraggeber_bic {bic} hat nicht das Format einer BIC (8 oder 11 Zeichen).")
    return {"name": name, "iban": kennungen.normalize(check["iban"]), "bic": bic}


def _ziele(folder: Path) -> tuple[Path, Path]:
    targets = (folder / XML_NAME, folder / MD_NAME)
    for target in targets:
        if target.is_symlink():
            raise Fehler(f"{target.name} ist ein Link; abgebrochen.")
    return targets


def _lesen(arguments: dict) -> tuple[list[Posten], dict | None, list[str], Path]:
    source = datei(arguments, "offene_posten", ".csv", bmd.MAX_IMPORT_BYTES)
    items, warnings = offene_posten(source.name, read_text(source))
    stamm = None
    if arguments.get("lieferantenstamm") is not None:
        stamm_file = datei(arguments, "lieferantenstamm", ".csv", bmd.MAX_IMPORT_BYTES)
        stamm, notes = lieferantenstamm(stamm_file.name, read_text(stamm_file))
        warnings += notes
    else:
        warnings.append("Kein Lieferantenstamm angegeben: IBANs sind nur formal geprüft, nicht gegen die bekannte "
                        "Bankverbindung")
    return items, stamm, warnings, source.parent


def _zahlung_data(z: Zahlung) -> dict:
    return {"belegnr": z.posten.belegnr, "partner": z.posten.partner, "iban": z.iban, "bic": z.bic,
            "faellig": f"{z.posten.faellig:%d.%m.%Y}" if z.posten.faellig else None, "rechnung": fmt(z.rechnung),
            "skonto": fmt(z.skonto), "gutschrift": fmt(z.gutschrift), "betrag": fmt(z.betrag),
            "verwendungszweck": verwendungszweck(z), "hinweis": z.hinweis or None}


def _spaeter_data(p: Posten) -> dict:
    return {"belegnr": p.belegnr, "partner": p.partner or None, "betrag": fmt(-p.betrag),
            "faellig": f"{p.faellig:%d.%m.%Y}" if p.faellig else None,
            "skonto_bis": f"{p.skonto_bis:%d.%m.%Y}" if p.skonto_bis else None}


def _summen(e: _Ergebnis) -> dict:
    total = sum((z.betrag for z in e.zahlungen), Decimal(0))
    return {"anzahl": len(e.zahlungen), "summe": fmt(total),
            "skonto": fmt(sum((z.skonto for z in e.zahlungen), Decimal(0))),
            "verrechnet": fmt(sum((Decimal(g["verrechnet"].replace(",", ".")) for g in e.gutschriften), Decimal(0))),
            "nicht_aufgenommen": len(e.nicht_aufgenommen), "spaeter": len(e.spaeter),
            "spaeter_betrag": fmt(-sum((p.betrag for p in e.spaeter), Decimal(0))),
            "forderungen_ignoriert": e.forderungen}


def tool(arguments: dict, jetzt: datetime | None = None) -> dict:
    """``zahlungsvorschlag``: select, offset, write zahlungsvorschlag.xml and .md. Never pays."""
    lauf, auftraggeber = _lauf(arguments), _auftraggeber(arguments)
    items, stamm, warnings, folder = _lesen(arguments)
    xml_target, md_target = _ziele(folder)
    ergebnis = auswaehlen(items, lauf, stamm)
    result = {"hinweis": HINWEIS, "auftraggeber": {"name": auftraggeber["name"], "iban": auftraggeber["iban"]},
              "stichtag": f"{lauf.stichtag:%d.%m.%Y}", "ausfuehrung": f"{lauf.ausfuehrung:%d.%m.%Y}",
              "ausfuehrung_gewuenscht": f"{lauf.gewuenscht:%d.%m.%Y}" if lauf.verschoben else None,
              "summen": _summen(ergebnis), "zahlungen": [_zahlung_data(z) for z in ergebnis.zahlungen],
              "nicht_aufgenommen": ergebnis.nicht_aufgenommen, "gutschriften": ergebnis.gutschriften,
              "spaeter_faellig": [_spaeter_data(p) for p in ergebnis.spaeter], "warnungen": warnings,
              "zahlungsvorschlag_xml": None}
    if ergebnis.zahlungen:
        xml = pain001(ergebnis.zahlungen, auftraggeber, lauf, jetzt or datetime.now())
        problems = struktur_pruefen(xml)
        if problems:
            raise Fehler("Die erzeugte Datei besteht die Strukturprüfung nicht: " + "; ".join(problems))
        xml_target.write_bytes(xml)
        result.update(zahlungsvorschlag_xml=str(xml_target), xml_pruefung={"bestanden": True, "probleme": []})
    else:
        result["warnungen"] = warnings + ["Keine Überweisung im Vorschlag: zahlungsvorschlag.xml nicht geschrieben"]
        if xml_target.is_file():  # an older proposal must not be uploaded by mistake
            xml_target.unlink()
            result["warnungen"].append("Ältere zahlungsvorschlag.xml aus einem früheren Lauf entfernt")
    md_target.write_text(markdown(result), encoding="utf-8")
    result["zahlungsvorschlag_md"] = str(md_target)
    return result

