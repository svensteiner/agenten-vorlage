# Copyright 2026 TORUS INVESTMENTS AG
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Source: https://github.com/lambdadevelopment/lambda-erp/blob/
#         b0c85aab3bca65f26fd3179f0b2806e717b32059/lambda_erp/accounting/camt.py
# Changes by AgentKit (2026-12-08):
# - defusedxml replaced by the standard library parser; documents with a DOCTYPE or ENTITY
#   declaration, NUL bytes (non-UTF-8 encodings) or more than MAX_XML_BYTES are refused
# - accepts camt.053.001.02/.04/.08 and the camt.052 report and camt.054 notification
# - opening balance falls back to PRCD; the balance check is a field, not only a warning
# - a single TxDtls without its own amount takes the entry amount
# - ZIP upload handling, raw XML, hash and unused reference fields removed
# - messages translated to German for the model and the user

"""Safe, namespace-tolerant parsing of ISO 20022 CAMT bank statements.

A CAMT ``Ntry`` is the bank movement; its optional ``TxDtls`` stay underneath it. Flattening
the details would count a batch booking twice and the movements would no longer add up to the
statement balances.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

MAX_XML_BYTES = 20_000_000
_VERSIONS = {"053": ("BkToCstmrStmt", "Stmt"), "052": ("BkToCstmrAcctRpt", "Rpt"),
             "054": ("BkToCstmrDbtCdtNtfctn", "Ntfctn")}
SUPPORTED_NAMESPACES = {f"urn:iso:std:iso:20022:tech:xsd:camt.{kind}.001.{version}"
                        for kind in _VERSIONS for version in ("02", "04", "08")}
_PLACEHOLDER_REFERENCES = {"NOTPROVIDED", "NOTAVAILABLE", "NOTAPPLICABLE"}
_FORBIDDEN = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


class CamtError(ValueError):
    """The file is unsafe, malformed or not a supported CAMT message."""


@dataclass
class CamtDetail:
    amount: Decimal
    end_to_end_id: str | None = None
    debtor_name: str | None = None
    debtor_iban: str | None = None
    creditor_name: str | None = None
    creditor_iban: str | None = None
    creditor_reference: str | None = None
    remittance_information: str | None = None


@dataclass
class CamtEntry:
    index: int
    amount: Decimal
    currency: str
    credit_debit_indicator: str
    status: str
    booking_date: str | None
    value_date: str | None
    reversal: bool
    account_service_reference: str | None
    description: str | None
    batch_transaction_count: int | None
    details: list[CamtDetail] = field(default_factory=list)

    @property
    def signed_amount(self) -> Decimal:
        return self.amount if self.credit_debit_indicator == "CRDT" else -self.amount


@dataclass
class CamtStatement:
    index: int
    statement_id: str
    schema_version: str
    account_iban: str
    account_currency: str
    from_date: str | None
    to_date: str | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    booked_movement: Decimal
    entries: list[CamtEntry]
    warnings: list[str] = field(default_factory=list)

    @property
    def balance_ok(self) -> bool | None:
        """Opening + booked movements = closing; None when the message has no balances."""
        if self.opening_balance is None or self.closing_balance is None:
            return None
        return self.opening_balance + self.booked_movement == self.closing_balance


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(node, name: str):
    if node is None:
        return []
    return [item for item in node if _local(item.tag) == name]


def _child(node, name: str):
    return next(iter(_children(node, name)), None)


def _path(node, *names: str):
    for name in names:
        node = _child(node, name)
        if node is None:
            return None
    return node


def _text(node, *names: str) -> str | None:
    target = _path(node, *names)
    if target is None:
        return None
    value = (target.text or "").strip()
    return value or None


def _texts(node, name: str) -> list[str]:
    return [(item.text or "").strip() for item in _children(node, name) if (item.text or "").strip()]


def _meaningful_reference(value: str | None) -> str | None:
    if not value or re.sub(r"[\s_-]", "", value).upper() in _PLACEHOLDER_REFERENCES:
        return None
    return value


def _decimal(value: str | None, where: str) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise CamtError(f"{where}: Betrag {value!r} ist keine Zahl") from exc


def _date(node, name: str) -> str | None:
    holder = _child(node, name)
    value = _text(holder, "Dt") or _text(holder, "DtTm")
    return value[:10] if value else None


def _party_name(related_parties, role: str) -> str | None:
    party = _child(related_parties, role)
    # camt.053.001.08 wraps the party in Pty; .02 and .04 place Nm directly.
    return _text(party, "Pty", "Nm") or _text(party, "Nm")


def _party_iban(related_parties, role: str) -> str | None:
    account = _child(related_parties, f"{role}Acct")
    return _text(account, "Id", "IBAN") or _text(account, "Id", "Othr", "Id")


def _creditor_reference(remittance) -> tuple[str | None, list[str]]:
    reference, notes = None, []
    for structured in _children(remittance, "Strd"):
        reference = reference or _text(structured, "CdtrRefInf", "Ref")
        notes.extend(_texts(structured, "AddtlRmtInf"))
    return reference, notes


def _parse_detail(node, where: str, fallback: Decimal | None) -> CamtDetail:
    """``fallback`` is the entry amount, used when the only detail carries no amount itself."""
    amount_node = _child(node, "Amt")
    if amount_node is None:
        amount_node = _path(node, "AmtDtls", "TxAmt", "Amt")
    if amount_node is None and fallback is None:
        raise CamtError(f"{where}: Teilbuchung ohne Betrag")
    parties = _child(node, "RltdPties")
    remittance = _child(node, "RmtInf")
    reference, notes = _creditor_reference(remittance)
    return CamtDetail(
        amount=fallback if amount_node is None else _decimal((amount_node.text or "").strip(), where),
        end_to_end_id=_meaningful_reference(_text(node, "Refs", "EndToEndId")),
        debtor_name=_party_name(parties, "Dbtr"),
        debtor_iban=_party_iban(parties, "Dbtr"),
        creditor_name=_party_name(parties, "Cdtr"),
        creditor_iban=_party_iban(parties, "Cdtr"),
        creditor_reference=reference,
        remittance_information="\n".join(_texts(remittance, "Ustrd") + notes) or None,
    )


def _batch_count(node, where: str) -> int | None:
    count = None
    for group in _children(node, "NtryDtls"):
        raw = _text(group, "Btch", "NbOfTxs")
        if raw is not None:
            if not raw.isdigit():
                raise CamtError(f"{where}: Anzahl der Sammelbuchung {raw!r} ist keine Zahl")
            count = int(raw)
    return count


def _parse_entry(node, index: int, account_currency: str) -> CamtEntry:
    where = f"Buchung {index}"
    amount_node = _child(node, "Amt")
    amount = _decimal(_text(node, "Amt"), where)
    direction = _text(node, "CdtDbtInd") or ""
    if amount is None or amount < 0:
        raise CamtError(f"{where}: Betrag fehlt oder ist negativ")
    if direction not in {"CRDT", "DBIT"}:
        raise CamtError(f"{where}: Soll/Haben-Kennzeichen {direction!r} ist weder CRDT noch DBIT")
    nodes = [detail for group in _children(node, "NtryDtls") for detail in _children(group, "TxDtls")]
    details = [_parse_detail(detail, where, amount if len(nodes) == 1 else None) for detail in nodes]
    return CamtEntry(
        index=index,
        amount=amount,
        currency=(amount_node.attrib.get("Ccy") or account_currency).upper(),
        credit_debit_indicator=direction,
        status=_text(node, "Sts", "Cd") or _text(node, "Sts") or "",
        booking_date=_date(node, "BookgDt"),
        value_date=_date(node, "ValDt"),
        reversal=(_text(node, "RvslInd") or "").lower() == "true",
        account_service_reference=_meaningful_reference(_text(node, "AcctSvcrRef")),
        description=_text(node, "AddtlNtryInf"),
        batch_transaction_count=_batch_count(node, where),
        details=details,
    )


def _balances(node) -> dict[str, Decimal]:
    balances = {}
    for balance in _children(node, "Bal"):
        code = _text(balance, "Tp", "CdOrPrtry", "Cd") or _text(balance, "Tp", "CdOrPrtry", "Prtry")
        amount = _decimal(_text(balance, "Amt"), f"Saldo {code}")
        if code and amount is not None:
            balances[code] = amount if _text(balance, "CdtDbtInd") == "CRDT" else -amount
    return balances


def _entry_warnings(entries: list[CamtEntry]) -> list[str]:
    warnings = []
    pending = sum(entry.status != "BOOK" for entry in entries)
    if pending:
        warnings.append(f"{pending} Buchung(en) noch nicht gebucht (vorgemerkt); nicht in den Bewegungen enthalten")
    for entry in entries:
        if entry.status == "BOOK" and not entry.booking_date and not entry.value_date:
            warnings.append(f"Buchung {entry.index} hat weder Buchungs- noch Valutadatum")
        if entry.batch_transaction_count is not None and entry.batch_transaction_count != len(entry.details):
            warnings.append(f"Buchung {entry.index} meldet {entry.batch_transaction_count} Teilbuchungen, "
                            f"enthält aber {len(entry.details)}")
        if len(entry.details) > 1 and sum((d.amount for d in entry.details), Decimal(0)) != entry.amount:
            warnings.append(f"Buchung {entry.index}: Summe der Teilbuchungen ist nicht der Buchungsbetrag")
    return warnings


def _parse_statement(node, index: int, namespace: str) -> CamtStatement:
    account = _child(node, "Acct")
    iban = _text(account, "Id", "IBAN") or _text(account, "Id", "Othr", "Id")
    currency = (_text(account, "Ccy") or "").upper()
    statement_id = _text(node, "Id")
    if not iban or not statement_id:
        raise CamtError(f"Auszug {index}: Kennung oder Konto-IBAN fehlt")
    entries = [_parse_entry(entry, i, currency) for i, entry in enumerate(_children(node, "Ntry"), 1)]
    balances = _balances(node)
    statement = CamtStatement(
        index=index,
        statement_id=statement_id,
        schema_version=namespace.rsplit(":", 1)[-1],
        account_iban=re.sub(r"\s+", "", iban).upper(),
        account_currency=currency,
        from_date=(_text(node, "FrToDt", "FrDtTm") or _text(node, "FrToDt", "FrDt") or "")[:10] or None,
        to_date=(_text(node, "FrToDt", "ToDtTm") or _text(node, "FrToDt", "ToDt") or "")[:10] or None,
        opening_balance=balances.get("OPBD", balances.get("PRCD")),
        closing_balance=balances.get("CLBD"),
        booked_movement=sum((e.signed_amount for e in entries if e.status == "BOOK"), Decimal(0)),
        entries=entries,
        warnings=_entry_warnings(entries),
    )
    if statement.balance_ok is False:
        statement.warnings.append("Anfangssaldo plus gebuchte Bewegungen ergibt nicht den Endsaldo")
    return statement


def _root(data: bytes):
    if not data:
        raise CamtError("Die Datei ist leer")
    if len(data) > MAX_XML_BYTES:
        raise CamtError(f"Die Datei ist größer als {MAX_XML_BYTES // 1_000_000} MB")
    if b"\x00" in data:
        raise CamtError("Nur UTF-8-kodierte Kontoauszüge werden gelesen")
    if _FORBIDDEN.search(data):
        raise CamtError("XML mit DOCTYPE- oder ENTITY-Deklaration wird aus Sicherheitsgründen abgelehnt")
    try:
        return ET.fromstring(data)  # nosec B314 - DOCTYPE/ENTITY rejected above
    except ET.ParseError as exc:
        line, column = exc.position
        raise CamtError(f"Kein gültiges XML (Zeile {line}, Spalte {column}); den Kontoauszug erneut aus dem "
                        "Online-Banking als camt.053 exportieren") from exc


def parse_camt_xml(data: bytes) -> list[CamtStatement]:
    """All statements, reports or notifications of one CAMT 052/053/054 message."""
    root = _root(data)
    namespace = root.tag.split("}", 1)[0].lstrip("{") if "}" in root.tag else ""
    if namespace not in SUPPORTED_NAMESPACES:
        raise CamtError("Kein unterstütztes CAMT-Format; erwartet camt.052, camt.053 oder camt.054 "
                        "in Version 001.02, 001.04 oder 001.08")
    container, item = _VERSIONS[namespace.rsplit("camt.", 1)[-1][:3]]
    document = _child(root, container)
    statements = [_parse_statement(node, i, namespace) for i, node in enumerate(_children(document, item), 1)]
    if not statements:
        raise CamtError("Die Datei enthält keinen Kontoauszug")
    return statements


def mask_iban(iban: str) -> str:
    return f"{iban[:4]} … {iban[-4:]}" if len(iban) > 8 else iban
