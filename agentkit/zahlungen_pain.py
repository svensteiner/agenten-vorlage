"""SEPA credit transfer file of the payment proposal: write and check ISO 20022 pain.001.001.09.

Split from ``zahlungen``, which selects the invoices. One batch, NbOfTxs and CtrlSum on both
levels, EndToEndId = document number, built with ``xml.etree``. Element names follow the public
ISO 20022 message definition; no third-party code is copied.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from decimal import Decimal
from typing import TYPE_CHECKING

from . import kennungen
from .abstimmung import fmt

if TYPE_CHECKING:
    from datetime import datetime

    from .zahlungen import Lauf, Zahlung

NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
CENT = Decimal("0.01")
MAX_NAME = 70
MAX_VERWENDUNG = 140
_FORBIDDEN = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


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
