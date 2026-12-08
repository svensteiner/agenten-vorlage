"""Read structured e-invoices: ebInterface (AT), ZUGFeRD/Factur-X and XRechnung (CII and UBL).

An e-invoice carries the exact amounts, VAT rates, VAT IDs and IBAN as XML, either as a file
of its own or embedded in a PDF (``factur-x.xml``, ``zugferd-invoice.xml``, ``xrechnung.xml``).
``erechnung_lesen`` maps all three syntaxes to one result and checks it: line items against
the net total, net plus VAT against the gross total, the VAT per rate, the VAT ID format of
AT and DE (with check digit), the IBAN, and which invoice fields of § 11 UStG are missing.
Tax categories without VAT (UNCL5305 O, E, AE, K, G) need no rate; they need the note on the
exemption or the reverse charge instead, and AE/K also the customer's VAT ID.
The checks state facts about the fields; they are no legal assessment.

Standard library only. XML with DOCTYPE or ENTITY declarations is refused (XXE, entity
expansion) and sizes are capped. Element names follow the public specifications (ebInterface
6.0/6.1, UN/CEFACT CII D16B as used by EN 16931, OASIS UBL 2.1); no third-party code is copied.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

from pypdf import PdfReader

from .kennungen import iban_pruefen
from .mcp import Fehler, path

MAX_FILE_BYTES = 20_000_000
MAX_XML_BYTES = 10_000_000
TOLERANCE = Decimal("0.01")
MAX_AMOUNT_EXPONENT = 15  # amounts from 10^16 on are refused (Decimal precision, no real invoice)
CENT = Decimal("0.01")
SMALL_INVOICE_LIMIT = Decimal("400")  # § 11 Abs. 6 UStG: Kleinbetragsrechnung bis 400 € brutto
RECIPIENT_UID_LIMIT = Decimal("10000")  # § 11 Abs. 1 Z 3 lit. i UStG: UID des Empfängers darüber
EMBEDDED_NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml")
EBINTERFACE = "http://www.ebinterface.at/schema/"
EBINTERFACE_VERSIONS = {"6p0": "6.0", "6p1": "6.1"}
CII = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
UBL_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
UBL_CREDIT_NOTE = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
ZUGFERD_1 = "urn:ferd:CrossIndustryDocument:invoice:1p0"
# UNCL5305 categories without VAT on the invoice; the invoice must say why instead.
EXEMPT_CATEGORIES = {"O": "nicht steuerbar", "E": "steuerbefreit", "AE": "Übergang der Steuerschuld, Reverse Charge",
                     "K": "innergemeinschaftliche Lieferung", "G": "Ausfuhrlieferung"}
CUSTOMER_UID_CATEGORIES = ("AE", "K")  # § 19 Abs. 1 / Art. 11 UStG: UID des Empfängers Pflicht, keine Kleinbetragsrechnung
EXEMPTION_NOTE = "Hinweis auf Steuerbefreiung bzw. Übergang der Steuerschuld"
_DECLARATION = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_UID = {"AT": re.compile(r"^ATU\d{8}$"), "DE": re.compile(r"^DE\d{9}$")}
_CII_PROFILES = (("xrechnung", "XRechnung"), ("extended", "EXTENDED"), ("basicwl", "BASIC WL"),
                 ("basic", "BASIC"), ("minimum", "MINIMUM"), ("en16931", "EN 16931"))
_CII_TYPES = {"380": "Rechnung", "381": "Gutschrift", "384": "Korrekturrechnung", "389": "Gutschrift (Selbstfakturierung)",
              "326": "Teilrechnung", "386": "Vorauszahlungsrechnung"}
_EB_TYPES = {"Invoice": "Rechnung", "CreditMemo": "Gutschrift", "FinalSettlement": "Schlussrechnung",
             "InvoiceForAdvancePayment": "Vorauszahlungsrechnung", "InvoiceForPartialDelivery": "Teilrechnung",
             "SelfBilling": "Gutschrift (Selbstfakturierung)", "SubsequentCredit": "Nachträgliche Gutschrift",
             "SubsequentDebit": "Nachträgliche Belastung"}

TOOLS = [
    {"name": "erechnung_lesen",
     "description": "Liest eine E-Rechnung exakt aus dem XML: ebInterface (AT), ZUGFeRD/Factur-X und XRechnung "
                    "(CII und UBL), als .xml-Datei oder eingebettet in ein PDF. Liefert Rechnungsnummer, Datum, "
                    "Fälligkeit, Lieferant und Kunde mit UID und IBAN, Positionen, Summen je Steuersatz und "
                    "Zahlungsreferenz, dazu Prüfungen (Summenprobe, UID, IBAN, fehlende Angaben nach § 11 UStG). "
                    "Beträge sind exakte Dezimalzahlen mit Punkt. Hat dokument_lesen auf eine eingebettete "
                    "E-Rechnung hingewiesen, die Zahlen immer hiermit lesen statt aus dem PDF-Text.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["datei"],
                     "properties": {"datei": {"type": "string",
                                              "description": "Vollständiger Pfad zu .xml oder .pdf, z. B. ...\\rechnung.pdf"}}}},
]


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


# --- Checks ----------------------------------------------------------------------------------

def _check(name: str, left: Decimal, right: Decimal, detail: str) -> dict:
    return {"pruefung": name, "ok": abs(left - right) <= TOLERANCE,
            "detail": f"{detail}: {_money(left)} gegen {_money(right)}"}


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value.quantize(CENT) if value.as_tuple().exponent > -2 else value)


def _sum_checks(sums: dict, lines: list[dict]) -> list[dict]:
    checks, adjust = [], (sums["zuschlaege"] or 0) - (sums["abschlaege"] or 0)
    line_sum = _sum(line["netto"] for line in lines)
    if line_sum is not None and sums["positionen"] is not None:
        checks.append(_check("Positionen = Positionssumme", line_sum, sums["positionen"], "Summe der Positionen"))
    if sums["positionen"] is not None and sums["netto"] is not None:
        checks.append(_check("Positionssumme ± Zu-/Abschläge = Netto", sums["positionen"] + adjust, sums["netto"],
                             "Positionen mit Zu- und Abschlägen gegen Netto"))
    vat = _sum(tax.amount for tax in sums["ust"])
    if vat is not None and sums["ust_gesamt"] is not None:
        checks.append(_check("USt je Satz = USt gesamt", vat, sums["ust_gesamt"], "Summe USt je Satz"))
    for rate, basis, amount, category, _ in sums["ust"]:
        if None not in (rate, basis, amount):
            expected = (basis * rate / 100).quantize(CENT)
            checks.append(_check(f"USt {_plain(rate)} %", expected, amount, f"{_money(basis)} × {_plain(rate)} %"))
        if category in EXEMPT_CATEGORIES and amount is not None:
            checks.append(_check(f"Kategorie {category} ohne USt", Decimal(0), amount,
                                 f"Kategorie {category} ({EXEMPT_CATEGORIES[category]}) verlangt 0 USt"))
    total_vat = sums["ust_gesamt"] if sums["ust_gesamt"] is not None else vat
    if None not in (sums["netto"], total_vat, sums["brutto"]):
        checks.append(_check("Netto + USt = Brutto", sums["netto"] + total_vat, sums["brutto"], "Netto plus USt"))
    if None not in (sums["brutto"], sums["zahlbetrag"]):
        payable = (sums["brutto"] - (sums["vorauszahlung"] or 0) + (sums["rundung"] or 0)
                   + (sums["nach_steuer"] or 0))
        checks.append(_check("Brutto − Vorauszahlung = Zahlbetrag", payable, sums["zahlbetrag"],
                             "Brutto abzüglich Vorauszahlung, mit Rundung"))
    return checks


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _at_check_digit(digits: str) -> int:
    total = sum(int(d) if i % 2 == 0 else sum(divmod(2 * int(d), 10)) for i, d in enumerate(digits[:7]))
    return (10 - (total + 4) % 10) % 10


def _de_check_digit(digits: str) -> int:
    product = 10
    for digit in digits[:8]:
        total = (int(digit) + product) % 10 or 10
        product = 2 * total % 11
    return (11 - product) % 10


def uid_pruefen(value: str | None) -> dict | None:
    """Format and check digit of an Austrian (ATU…) or German (DE…) VAT ID; other countries unchecked."""
    if value is None:
        return None
    uid = re.sub(r"[\s.-]", "", value).upper()
    country = uid[:2]
    if country not in _UID:
        return {"uid": uid, "gueltig": None, "fehler": [], "hinweis": f"UID-Format für {country or '?'} nicht geprüft"}
    if not _UID[country].match(uid):
        shape = "ATU und 8 Ziffern" if country == "AT" else "DE und 9 Ziffern"
        return {"uid": uid, "gueltig": False, "fehler": [f"UID {country} hat die Form {shape}"]}
    digits = uid[3:] if country == "AT" else uid[2:]
    expected = _at_check_digit(digits) if country == "AT" else _de_check_digit(digits)
    problems = [] if int(digits[-1]) == expected else ["Prüfziffer stimmt nicht: Tippfehler oder erfundene UID"]
    return {"uid": uid, "gueltig": not problems, "fehler": problems}


def _tax_fields(taxes: list[TaxLine], full: bool) -> dict:
    """Rate and tax amount for taxed subtotals; for O/E/AE/K/G the note on why there is no VAT."""
    taxed = [tax for tax in taxes if tax.category not in EXEMPT_CATEGORIES]
    exempt = [tax for tax in taxes if tax.category in EXEMPT_CATEGORIES]
    fields = {"Steuersatz": bool(taxes) and all(tax.rate is not None for tax in taxed)}
    if full:
        fields["Steuerbetrag"] = not taxed or any(tax.amount is not None for tax in taxed)
    unexplained = sorted({tax.category for tax in exempt if not tax.reason})
    if exempt:
        label = f"{EXEMPTION_NOTE} (Kategorie {', '.join(unexplained)})" if unexplained else EXEMPTION_NOTE
        fields[label] = not unexplained
    return fields


def _customer_uid_field(invoice: dict, reverse_charge: bool) -> dict:
    gross = invoice["summen"]["brutto"]
    if reverse_charge:
        return {"UID des Kunden (Übergang der Steuerschuld bzw. innergemeinschaftliche Lieferung)":
                invoice["kunde"]["uid"]}
    if gross is not None and gross > RECIPIENT_UID_LIMIT:
        return {"UID des Kunden (Rechnung über 10.000 € brutto)": invoice["kunde"]["uid"]}
    return {}


def _required_fields(invoice: dict) -> tuple[list[str], str]:
    """Missing invoice fields of § 11 UStG (AT) and which rule set was applied."""
    gross, taxes = invoice["summen"]["brutto"], invoice["summen"]["ust"]
    reverse_charge = any(tax.category in CUSTOMER_UID_CATEGORIES for tax in taxes)
    small = gross is not None and abs(gross) <= SMALL_INVOICE_LIMIT and not reverse_charge
    supplier, customer, lines = invoice["lieferant"], invoice["kunde"], invoice["positionen"]
    fields = {
        "Name des Lieferanten": supplier["name"], "Anschrift des Lieferanten": supplier["anschrift"],
        "Rechnungsdatum": invoice["datum"], "Liefer-/Leistungsdatum oder -zeitraum": invoice["leistungsdatum"],
        "Positionen mit Menge und Bezeichnung": lines and all(line["text"] and line["menge"] is not None
                                                              for line in lines),
        **_tax_fields(taxes, full=not small),
    }
    if not small:
        fields.update({
            "Name des Kunden": customer["name"], "Anschrift des Kunden": customer["anschrift"],
            "Rechnungsnummer": invoice["rechnungsnummer"], "Entgelt (Netto)": invoice["summen"]["netto"] is not None,
            "UID des Lieferanten": supplier["uid"], **_customer_uid_field(invoice, reverse_charge)})
    rules = "Kleinbetragsrechnung bis 400 € brutto (§ 11 Abs. 6 UStG)" if small else "§ 11 Abs. 1 UStG"
    return [name for name, value in fields.items() if not value], rules


def _checks(invoice: dict) -> dict:
    missing, rules = _required_fields(invoice)
    sums = _sum_checks(invoice["summen"], invoice["positionen"])
    iban = invoice["lieferant"]["iban"]
    return {"summenprobe": sums, "uid_lieferant": uid_pruefen(invoice["lieferant"]["uid"]),
            "uid_kunde": uid_pruefen(invoice["kunde"]["uid"]),
            "iban": iban_pruefen(iban) if iban else None,
            "pflichtangaben_regel": rules, "pflichtangaben_fehlend": missing}


def _verdict(checks: dict) -> list[str]:
    problems = [f"Summenprobe: {c['pruefung']} ({c['detail']})" for c in checks["summenprobe"] if not c["ok"]]
    for key, label in (("uid_lieferant", "UID Lieferant"), ("uid_kunde", "UID Kunde"), ("iban", "IBAN")):
        if checks[key] and checks[key]["gueltig"] is False:
            problems.append(f"{label}: {'; '.join(checks[key]['fehler'])}")
    if checks["pflichtangaben_fehlend"]:
        problems.append("Fehlende Angaben: " + ", ".join(checks["pflichtangaben_fehlend"]))
    return problems


def _shown(invoice: dict) -> dict:
    """Decimals as exact strings for JSON."""
    sums = invoice["summen"]
    return {**invoice,
            "positionen": [{**line, "menge": _plain(line["menge"]) if line["menge"] is not None else None,
                            "netto": _money(line["netto"]),
                            "ust_satz": _plain(line["ust_satz"]) if line["ust_satz"] is not None else None}
                           for line in invoice["positionen"]],
            "summen": {**{key: _money(value) for key, value in sums.items() if key != "ust"},
                       "ust": [{"satz": _plain(tax.rate) if tax.rate is not None else None,
                                "basis": _money(tax.basis), "betrag": _money(tax.amount),
                                "kategorie": tax.category, "befreiungsgrund": tax.reason} for tax in sums["ust"]]}}


# --- Sources ---------------------------------------------------------------------------------

def embedded_invoices(reader: PdfReader) -> list[str]:
    """Names of embedded files that are e-invoices by their standard name (ZUGFeRD, Factur-X, XRechnung)."""
    return [name for name in reader.attachments if name.casefold() in EMBEDDED_NAMES]


def _from_pdf(source: Path) -> tuple[str, bytes]:
    try:
        reader = PdfReader(str(source), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise Fehler(f"{source.name} ist passwortgeschützt; bitte eine ungeschützte Fassung ablegen.")
        attachments = reader.attachments  # lazy: names only, contents are read on access
    except Fehler:
        raise
    except Exception as exc:  # pypdf raises many types for broken or exotic files
        raise Fehler(f"{source.name} ist als PDF nicht lesbar ({type(exc).__name__}).") from exc
    names = [name for name in attachments if name.casefold() in EMBEDDED_NAMES]
    names += [name for name in attachments if name.casefold().endswith(".xml") and name not in names]
    if not names:
        raise Fehler(f"{source.name} enthält keine eingebettete E-Rechnung (factur-x.xml, zugferd-invoice.xml, "
                     "xrechnung.xml); den Rechnungstext mit dokument_lesen lesen.")
    try:
        content = attachments[names[0]][0]  # only the chosen attachment is decompressed
    except Exception as exc:  # broken or oversized stream; pypdf caps the decompressed size
        raise Fehler(f"{source.name}: Anhang {names[0]} ist nicht lesbar ({type(exc).__name__}).") from exc
    return f"{source.name}, Anhang {names[0]}", content


def _source(arguments: dict) -> Path:
    source = path(arguments.get("datei"), "datei")
    if not source.is_file():
        raise Fehler(f"Datei fehlt: {source}")
    if source.stat().st_size > MAX_FILE_BYTES:
        raise Fehler(f"{source.name} ist größer als {MAX_FILE_BYTES // 1_000_000} MB; nicht gelesen.")
    if source.suffix.lower() not in (".xml", ".pdf"):
        raise Fehler(f"{source.name}: E-Rechnungen kommen als .xml oder als PDF mit eingebetteter XML; "
                     "andere Dateien mit dokument_lesen lesen.")
    return source


def lesen(arguments: dict) -> dict:
    """Read one e-invoice file (.xml or PDF with embedded XML) and check it."""
    source = _source(arguments)
    if source.suffix.lower() == ".pdf":
        where, data = _from_pdf(source)
    else:
        where, data = source.name, source.read_bytes()
    invoice = read_invoice(data, where)
    checks = _checks(invoice)
    notes = ["Pflichtangaben: nur Vollständigkeit der Rechnungsfelder nach § 11 UStG (AT), kein Rechtsurteil."]
    if invoice["waehrung"] not in (None, "EUR"):
        notes.append(f"Währung {invoice['waehrung']}: die Grenzen 400 € und 10.000 € wurden auf den Betrag "
                     "ohne Umrechnung angewandt.")
    if invoice["profil"] in ("MINIMUM", "BASIC WL"):
        notes.append(f"Profil {invoice['profil']} enthält keine Positionen; diese stehen nur im PDF-Text.")
    notes += [f"Steuerkategorie {code} ({EXEMPT_CATEGORIES[code]}): ohne Steuersatz geprüft; Pflicht ist der "
              f"{EXEMPTION_NOTE}." for code in sorted({tax.category for tax in invoice["summen"]["ust"]})
              if code in EXEMPT_CATEGORIES]
    problems = _verdict(checks)
    return {"datei": str(source), "quelle": where, **_shown(invoice), "pruefungen": checks,
            "auffaelligkeiten": problems, "alles_ok": not problems, "hinweise": notes}
