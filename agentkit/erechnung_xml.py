"""E-invoice XML: parse safely and map ebInterface, CII and UBL to one invoice shape.

Split from ``erechnung``, which checks the mapped invoice and serves ``erechnung_lesen``. XML with
DOCTYPE or ENTITY declarations is refused (XXE, entity expansion) and sizes are capped. Element
names follow the public specifications (ebInterface 6.0/6.1, UN/CEFACT CII D16B as used by
EN 16931, OASIS UBL 2.1); no third-party code is copied.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import NamedTuple
from xml.etree import ElementTree

from .mcp import Fehler

MAX_XML_BYTES = 10_000_000
MAX_AMOUNT_EXPONENT = 15  # amounts from 10^16 on are refused (Decimal precision, no real invoice)
EBINTERFACE = "http://www.ebinterface.at/schema/"
EBINTERFACE_VERSIONS = {"6p0": "6.0", "6p1": "6.1"}
CII = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
UBL_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
UBL_CREDIT_NOTE = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
ZUGFERD_1 = "urn:ferd:CrossIndustryDocument:invoice:1p0"
_DECLARATION = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_CII_PROFILES = (("xrechnung", "XRechnung"), ("extended", "EXTENDED"), ("basicwl", "BASIC WL"),
                 ("basic", "BASIC"), ("minimum", "MINIMUM"), ("en16931", "EN 16931"))
_CII_TYPES = {"380": "Rechnung", "381": "Gutschrift", "384": "Korrekturrechnung", "389": "Gutschrift (Selbstfakturierung)",
              "326": "Teilrechnung", "386": "Vorauszahlungsrechnung"}
_EB_TYPES = {"Invoice": "Rechnung", "CreditMemo": "Gutschrift", "FinalSettlement": "Schlussrechnung",
             "InvoiceForAdvancePayment": "Vorauszahlungsrechnung", "InvoiceForPartialDelivery": "Teilrechnung",
             "SelfBilling": "Gutschrift (Selbstfakturierung)", "SubsequentCredit": "Nachträgliche Gutschrift",
             "SubsequentDebit": "Nachträgliche Belastung"}


class TaxLine(NamedTuple):
    """One VAT subtotal: rate, taxable amount, tax, UNCL5305 category and exemption reason (text or code)."""
    rate: Decimal | None
    basis: Decimal | None
    amount: Decimal | None
    category: str | None
    reason: str | None


def _category(raw: str | None) -> str | None:
    return raw.strip().upper() if raw and raw.strip() else None


# --- XML -----------------------------------------------------------------------------------

def parse_xml(data: bytes, where: str) -> tuple[str, ElementTree.Element]:
    """(root namespace, root) without DTD; namespace prefixes are removed from all tags."""
    if len(data) > MAX_XML_BYTES:
        raise Fehler(f"{where} ist größer als {MAX_XML_BYTES // 1_000_000} MB; nicht gelesen.")
    if not data.strip():
        raise Fehler(f"{where} ist leer; die Originaldatei vom Rechnungssteller anfordern.")
    if b"\x00" in data[:200]:
        raise Fehler(f"{where} ist UTF-16-kodiert; bitte als UTF-8 exportieren.")
    if _DECLARATION.search(data):
        raise Fehler(f"{where} enthält DOCTYPE- oder ENTITY-Deklarationen; aus Sicherheitsgründen nicht gelesen.")
    try:
        root = ElementTree.fromstring(data)  # nosec B314 - DOCTYPE/ENTITY rejected above
    except ElementTree.ParseError as exc:
        line, column = exc.position
        raise Fehler(f"{where} ist kein gültiges XML (Zeile {line}, Spalte {column}); die Originaldatei vom "
                     "Rechnungssteller anfordern.") from exc
    namespace = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else ""
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    return namespace, root


def _text(node: ElementTree.Element | None, route: str = "") -> str | None:
    found = node.find(route) if node is not None and route else node
    if found is None or found.text is None or not found.text.strip():
        return None
    return " ".join(found.text.split())


def _amount(node: ElementTree.Element | None, route: str = "") -> Decimal | None:
    raw = _text(node, route)
    if raw is None:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise Fehler(f"Betrag {raw!r} in {route or node.tag} ist keine Zahl.") from exc
    if not value.is_finite():
        raise Fehler(f"Betrag {raw!r} in {route or node.tag} ist keine Zahl.")
    if value and value.adjusted() > MAX_AMOUNT_EXPONENT:
        raise Fehler(f"Betrag {raw!r} in {route or node.tag} ist unplausibel groß; nicht gelesen.")
    return value


def _date(raw: str | None) -> str | None:
    """ISO (2026-03-15) or CII format 102 (20260315) as TT.MM.JJJJ; anything else as written."""
    if raw is None:
        return None
    for pattern in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(raw[:10], pattern).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return raw


def _join(*parts: str | None) -> str | None:
    shown = [part for part in parts if part]
    return ", ".join(shown) or None


def _period(start: str | None, end: str | None) -> str | None:
    """A delivery period as 'TT.MM.JJJJ bis TT.MM.JJJJ', or the one date that is given."""
    start, end = _date(start), _date(end)
    return f"{start} bis {end}" if start and end else start or end


def _sum(values) -> Decimal | None:
    values = [value for value in values if value is not None]
    return sum(values, Decimal(0)) if values else None


# --- ebInterface ---------------------------------------------------------------------------

def _eb_party(party: ElementTree.Element | None) -> dict:
    address = party.find("Address") if party is not None else None
    return {"name": _text(address, "Name"),
            "anschrift": _join(_text(address, "Street"), _join(_text(address, "ZIP"), _text(address, "Town")),
                               _text(address, "Country")),
            "uid": _text(party, "VATIdentificationNumber")}


def _eb_delivery(root: ElementTree.Element) -> str | None:
    delivery = root.find("Delivery")
    if delivery is None:
        return None
    period = delivery.find("Period")
    if period is not None:
        return _period(_text(period, "FromDate"), _text(period, "ToDate"))
    return _date(_text(delivery, "Date"))


def _eb_lines(root: ElementTree.Element) -> list[dict]:
    lines = []
    for item in root.iter("ListLineItem"):
        quantity = item.find("Quantity")
        lines.append({"text": _text(item, "Description"), "menge": _amount(item, "Quantity"),
                      "einheit": quantity.get("Unit") if quantity is not None else None,
                      "netto": _amount(item, "LineItemAmount"), "ust_satz": _amount(item, "TaxItem/TaxPercent")})
    return lines


def _eb_adjustments(root: ElementTree.Element, *kinds: str) -> Decimal | None:
    """Document-level reductions or surcharges (Reduction, Surcharge, OtherVATableTax)."""
    details = root.find("ReductionAndSurchargeDetails")
    return None if details is None else _sum(_amount(node, "Amount") for node in details if node.tag in kinds)


def _eb_tax(item: ElementTree.Element) -> TaxLine:
    """A Tax/TaxItem; the reason is TaxExemption (text or TaxExemptionCode) or the item's Comment."""
    percent, exemption = item.find("TaxPercent"), item.find("TaxExemption")
    reason = (_text(exemption) or (exemption.get("TaxExemptionCode") if exemption is not None else None)
              or _text(item, "Comment"))
    return TaxLine(_amount(item, "TaxPercent"), _amount(item, "TaxableAmount"), _amount(item, "TaxAmount"),
                   _category(percent.get("TaxCategoryCode") if percent is not None else None), reason)


def _read_ebinterface(namespace: str, root: ElementTree.Element) -> dict:
    version = namespace[len(EBINTERFACE):].strip("/")
    if version not in EBINTERFACE_VERSIONS:
        raise Fehler(f"ebInterface {version.replace('p', '.')} wird nicht gelesen; unterstützt sind "
                     f"{', '.join(EBINTERFACE_VERSIONS.values())}. Bitte als ebInterface 6.1 exportieren.")
    transfer = root.find("PaymentMethod/UniversalBankTransaction")
    taxes = [_eb_tax(item) for item in root.findall("Tax/TaxItem")]
    supplier = _eb_party(root.find("Biller"))
    supplier["iban"] = _text(transfer, "BeneficiaryAccount/IBAN")
    lines = _eb_lines(root)
    return {
        "format": f"ebInterface {EBINTERFACE_VERSIONS[version]}", "profil": None,
        "rechnungsart": _EB_TYPES.get(root.get("DocumentType", ""), root.get("DocumentType")),
        "rechnungsnummer": _text(root, "InvoiceNumber"), "datum": _date(_text(root, "InvoiceDate")),
        "leistungsdatum": _eb_delivery(root), "faelligkeit": _date(_text(root, "PaymentConditions/DueDate")),
        "lieferant": supplier, "kunde": _eb_party(root.find("InvoiceRecipient")),
        "positionen": lines, "waehrung": root.get("InvoiceCurrency"),
        "zahlungsreferenz": _text(transfer, "PaymentReference"),
        "summen": {"positionen": _sum(line["netto"] for line in lines),
                   "abschlaege": _eb_adjustments(root, "Reduction"),
                   "zuschlaege": _eb_adjustments(root, "Surcharge", "OtherVATableTax"),
                   "netto": _sum(tax.basis for tax in taxes), "ust": taxes, "ust_gesamt": None,
                   "brutto": _amount(root, "TotalGrossAmount"), "vorauszahlung": _amount(root, "PrepaidAmount"),
                   "rundung": _amount(root, "RoundingAmount"),
                   "nach_steuer": _sum(_amount(node, "LineItemAmount") for node in root.iter("BelowTheLineItem")),
                   "zahlbetrag": _amount(root, "PayableAmount")}}


# --- CII (ZUGFeRD / Factur-X / XRechnung) ----------------------------------------------------

def _cii_party(party: ElementTree.Element | None) -> dict:
    address = party.find("PostalTradeAddress") if party is not None else None
    uid = None
    for registration in party.findall("SpecifiedTaxRegistration/ID") if party is not None else []:
        if registration.get("schemeID", "VA") == "VA":
            uid = _text(registration)
    return {"name": _text(party, "Name"),
            "anschrift": _join(_text(address, "LineOne"), _join(_text(address, "PostcodeCode"),
                                                                _text(address, "CityName")),
                               _text(address, "CountryID")),
            "uid": uid}


def _cii_profile(root: ElementTree.Element) -> tuple[str, str | None]:
    guideline = _text(root, "ExchangedDocumentContext/GuidelineSpecifiedDocumentContextParameter/ID") or ""
    lowered = guideline.lower()
    profile = next((name for key, name in _CII_PROFILES if key in lowered), None)
    return ("XRechnung (CII)" if profile == "XRechnung" else "ZUGFeRD/Factur-X (CII)"), profile


def _cii_lines(transaction: ElementTree.Element) -> list[dict]:
    lines = []
    for item in transaction.findall("IncludedSupplyChainTradeLineItem"):
        quantity = item.find("SpecifiedLineTradeDelivery/BilledQuantity")
        settlement = item.find("SpecifiedLineTradeSettlement")
        lines.append({"text": _text(item, "SpecifiedTradeProduct/Name"),
                      "menge": _amount(quantity), "einheit": quantity.get("unitCode") if quantity is not None else None,
                      "netto": _amount(settlement, "SpecifiedTradeSettlementLineMonetarySummation/LineTotalAmount"),
                      "ust_satz": _amount(settlement, "ApplicableTradeTax/RateApplicablePercent")})
    return lines


def _cii_delivery(transaction: ElementTree.Element) -> str | None:
    day = _text(transaction, "ApplicableHeaderTradeDelivery/ActualDeliverySupplyChainEvent/OccurrenceDateTime/DateTimeString")
    if day:
        return _date(day)
    period = transaction.find("ApplicableHeaderTradeSettlement/BillingSpecifiedPeriod")
    if period is None:
        return None
    return _period(_text(period, "StartDateTime/DateTimeString"), _text(period, "EndDateTime/DateTimeString"))


def _currency_amount(nodes: list[ElementTree.Element], currency: str | None) -> Decimal | None:
    """The amount in the invoice currency when a total is given twice (BT-110 and BT-111)."""
    matching = [node for node in nodes if node.get("currencyID") in (None, currency)]
    return _amount((matching or nodes)[0]) if nodes else None


def _read_cii(root: ElementTree.Element) -> dict:
    transaction = root.find("SupplyChainTradeTransaction")
    if transaction is None:
        raise Fehler("CII-Rechnung ohne SupplyChainTradeTransaction; die Datei ist unvollständig.")
    agreement = transaction.find("ApplicableHeaderTradeAgreement")
    settlement = transaction.find("ApplicableHeaderTradeSettlement")
    totals = settlement.find("SpecifiedTradeSettlementHeaderMonetarySummation") if settlement is not None else None
    currency = _text(settlement, "InvoiceCurrencyCode")
    taxes = [TaxLine(_amount(tax, "RateApplicablePercent"), _amount(tax, "BasisAmount"),
                     _amount(tax, "CalculatedAmount"), _category(_text(tax, "CategoryCode")),
                     _text(tax, "ExemptionReason") or _text(tax, "ExemptionReasonCode"))
             for tax in (settlement.findall("ApplicableTradeTax") if settlement is not None else [])]
    supplier = _cii_party(agreement.find("SellerTradeParty") if agreement is not None else None)
    supplier["iban"] = _text(settlement, "SpecifiedTradeSettlementPaymentMeans/PayeePartyCreditorFinancialAccount/IBANID")
    form, profile = _cii_profile(root)
    type_code = _text(root, "ExchangedDocument/TypeCode")
    return {
        "format": form, "profil": profile, "rechnungsart": _CII_TYPES.get(type_code or "", type_code),
        "rechnungsnummer": _text(root, "ExchangedDocument/ID"),
        "datum": _date(_text(root, "ExchangedDocument/IssueDateTime/DateTimeString")),
        "leistungsdatum": _cii_delivery(transaction),
        "faelligkeit": _date(_text(settlement, "SpecifiedTradePaymentTerms/DueDateDateTime/DateTimeString")),
        "lieferant": supplier,
        "kunde": _cii_party(agreement.find("BuyerTradeParty") if agreement is not None else None),
        "positionen": _cii_lines(transaction), "waehrung": currency,
        "zahlungsreferenz": _text(settlement, "PaymentReference"),
        "summen": {"positionen": _amount(totals, "LineTotalAmount"), "abschlaege": _amount(totals, "AllowanceTotalAmount"),
                   "zuschlaege": _amount(totals, "ChargeTotalAmount"), "netto": _amount(totals, "TaxBasisTotalAmount"),
                   "ust": taxes,
                   "ust_gesamt": _currency_amount(totals.findall("TaxTotalAmount") if totals is not None else [], currency),
                   "brutto": _amount(totals, "GrandTotalAmount"), "vorauszahlung": _amount(totals, "TotalPrepaidAmount"),
                   "rundung": _amount(totals, "RoundingAmount"), "nach_steuer": None,
                   "zahlbetrag": _amount(totals, "DuePayableAmount")}}


# --- UBL (XRechnung, Peppol) -----------------------------------------------------------------

def _ubl_party(holder: ElementTree.Element | None) -> dict:
    party = holder.find("Party") if holder is not None else None
    address = party.find("PostalAddress") if party is not None else None
    uid = None
    for scheme in party.findall("PartyTaxScheme") if party is not None else []:
        if (_text(scheme, "TaxScheme/ID") or "VAT").upper() == "VAT":
            uid = _text(scheme, "CompanyID")
    return {"name": _text(party, "PartyLegalEntity/RegistrationName") or _text(party, "PartyName/Name"),
            "anschrift": _join(_text(address, "StreetName"), _join(_text(address, "PostalZone"),
                                                                   _text(address, "CityName")),
                               _text(address, "Country/IdentificationCode")),
            "uid": uid}


def _ubl_lines(root: ElementTree.Element, credit: bool) -> list[dict]:
    lines = []
    for item in root.findall("CreditNoteLine" if credit else "InvoiceLine"):
        quantity = item.find("CreditedQuantity" if credit else "InvoicedQuantity")
        lines.append({"text": _text(item, "Item/Name"), "menge": _amount(quantity),
                      "einheit": quantity.get("unitCode") if quantity is not None else None,
                      "netto": _amount(item, "LineExtensionAmount"),
                      "ust_satz": _amount(item, "Item/ClassifiedTaxCategory/Percent")})
    return lines


def _ubl_delivery(root: ElementTree.Element) -> str | None:
    day = _text(root, "Delivery/ActualDeliveryDate")
    if day:
        return _date(day)
    period = root.find("InvoicePeriod")
    if period is None:
        return None
    return _period(_text(period, "StartDate"), _text(period, "EndDate"))


def _read_ubl(root: ElementTree.Element, credit: bool) -> dict:
    customization = _text(root, "CustomizationID") or ""
    form = ("XRechnung (UBL)" if "xrechnung" in customization.lower()
            else "Peppol BIS (UBL)" if "peppol" in customization.lower() else "UBL")
    currency = _text(root, "DocumentCurrencyCode")
    tax_totals = root.findall("TaxTotal")
    taxes = [TaxLine(_amount(sub, "TaxCategory/Percent"), _amount(sub, "TaxableAmount"), _amount(sub, "TaxAmount"),
                     _category(_text(sub, "TaxCategory/ID")),
                     _text(sub, "TaxCategory/TaxExemptionReason") or _text(sub, "TaxCategory/TaxExemptionReasonCode"))
             for total in tax_totals for sub in total.findall("TaxSubtotal")]
    totals = root.find("LegalMonetaryTotal")
    supplier = _ubl_party(root.find("AccountingSupplierParty"))
    supplier["iban"] = _text(root, "PaymentMeans/PayeeFinancialAccount/ID")
    type_code = _text(root, "CreditNoteTypeCode" if credit else "InvoiceTypeCode")
    return {
        "format": form, "profil": customization or None,
        "rechnungsart": "Gutschrift" if credit else _CII_TYPES.get(type_code or "", type_code or "Rechnung"),
        "rechnungsnummer": _text(root, "ID"), "datum": _date(_text(root, "IssueDate")),
        "leistungsdatum": _ubl_delivery(root),
        "faelligkeit": _date(_text(root, "DueDate") or _text(root, "PaymentMeans/PaymentDueDate")),
        "lieferant": supplier, "kunde": _ubl_party(root.find("AccountingCustomerParty")),
        "positionen": _ubl_lines(root, credit), "waehrung": currency,
        "zahlungsreferenz": _text(root, "PaymentMeans/PaymentID"),
        "summen": {"positionen": _amount(totals, "LineExtensionAmount"), "abschlaege": _amount(totals, "AllowanceTotalAmount"),
                   "zuschlaege": _amount(totals, "ChargeTotalAmount"), "netto": _amount(totals, "TaxExclusiveAmount"),
                   "ust": taxes, "ust_gesamt": _currency_amount([t.find("TaxAmount") for t in tax_totals
                                                                 if t.find("TaxAmount") is not None], currency),
                   "brutto": _amount(totals, "TaxInclusiveAmount"), "vorauszahlung": _amount(totals, "PrepaidAmount"),
                   "rundung": _amount(totals, "PayableRoundingAmount"), "nach_steuer": None,
                   "zahlbetrag": _amount(totals, "PayableAmount")}}


def read_invoice(data: bytes, where: str) -> dict:
    """The invoice fields in one shape, whatever the syntax; Fehler for anything else."""
    namespace, root = parse_xml(data, where)
    if namespace.startswith(EBINTERFACE) and root.tag == "Invoice":
        return _read_ebinterface(namespace, root)
    if namespace == CII and root.tag == "CrossIndustryInvoice":
        return _read_cii(root)
    if namespace in (UBL_INVOICE, UBL_CREDIT_NOTE) and root.tag in ("Invoice", "CreditNote"):
        return _read_ubl(root, root.tag == "CreditNote")
    if namespace == ZUGFERD_1:
        raise Fehler(f"{where} ist ZUGFeRD 1.0; das wird nicht gelesen. PDF mit dokument_lesen als Text lesen.")
    raise Fehler(f"{where} ist keine bekannte E-Rechnung (Wurzel {root.tag}, Namensraum {namespace or 'keiner'}). "
                 "Gelesen werden ebInterface 6.x, ZUGFeRD/Factur-X und XRechnung (CII oder UBL).")
