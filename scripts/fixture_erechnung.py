"""Write the e-invoices of the eval case bmd-buchungsvorschlag/erechnung.

Two invented supplier invoices to Tischlerei Huber e.U. (names, numbers, VAT IDs and IBANs are
synthetic; check digits are valid):

- ``belege/hp-2026-1187.xml``: ebInterface 6.1 from an Austrian timber merchant, 20 % VAT, complete.
- ``belege/ds-4471.pdf``: a PDF with an embedded Factur-X XML (CII, EN 16931) from a German
  service company, reverse charge (category AE) *without* the note on the reverse charge.

Standard library only and deterministic, so the committed files can be regenerated and compared
byte for byte: ``python scripts/fixture_erechnung.py``. Both files survive git's line-ending
conversion unchanged: the XML has no line breaks and the PDF is marked binary by a NUL byte in
its header comment; the embedded XML is stored uncompressed (no zlib version in the bytes).
"""
from __future__ import annotations

import re
from pathlib import Path

CASE = Path(__file__).resolve().parents[1] / "agentkit" / "spezialisten" / "bmd-buchungsvorschlag" / "evals" / "erechnung"
XML_NAME = "belege/hp-2026-1187.xml"
PDF_NAME = "belege/ds-4471.pdf"
PDF_HEADER = b"%PDF-1.7\n%\x00\xe2\xe3\xcf\xd3\n"

CUSTOMER = {"name": "Tischlerei Huber e.U.", "street": "Stadtplatz 3", "zip": "4600", "town": "Wels",
            "country": "AT", "uid": "ATU66190472"}


def _one_line(xml: str) -> bytes:
    """Whitespace between tags removed: no line break for git to convert."""
    flat = re.sub(r"\s*\n\s*", " ", xml.strip())
    return re.sub(r">\s+<", "><", flat).encode("utf-8")


EBINTERFACE = f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="http://www.ebinterface.at/schema/6p1/" GeneratingSystem="AgentKit-Fixture"
         DocumentType="Invoice" InvoiceCurrency="EUR" Language="de">
  <InvoiceNumber>HP-2026-1187</InvoiceNumber>
  <InvoiceDate>2026-11-12</InvoiceDate>
  <Delivery><Date>2026-11-10</Date></Delivery>
  <Biller>
    <VATIdentificationNumber>ATU24681351</VATIdentificationNumber>
    <Address><Name>Holzhandel Pichler GmbH</Name><Street>Hafenstraße 21</Street><Town>Linz</Town>
      <ZIP>4020</ZIP><Country CountryCode="AT">Österreich</Country></Address>
  </Biller>
  <InvoiceRecipient>
    <VATIdentificationNumber>{CUSTOMER["uid"]}</VATIdentificationNumber>
    <Address><Name>{CUSTOMER["name"]}</Name><Street>{CUSTOMER["street"]}</Street><Town>{CUSTOMER["town"]}</Town>
      <ZIP>{CUSTOMER["zip"]}</ZIP><Country CountryCode="AT">Österreich</Country></Address>
  </InvoiceRecipient>
  <Details><ItemList>
    <ListLineItem><Description>Eichenbohlen 40 mm, luftgetrocknet</Description><Quantity Unit="MTQ">2.5</Quantity>
      <UnitPrice>1840.00</UnitPrice>
      <TaxItem><TaxableAmount>4600.00</TaxableAmount><TaxPercent TaxCategoryCode="S">20</TaxPercent></TaxItem>
      <LineItemAmount>4600.00</LineItemAmount></ListLineItem>
  </ItemList></Details>
  <Tax>
    <TaxItem><TaxableAmount>4600.00</TaxableAmount><TaxPercent TaxCategoryCode="S">20</TaxPercent>
      <TaxAmount>920.00</TaxAmount></TaxItem>
  </Tax>
  <TotalGrossAmount>5520.00</TotalGrossAmount>
  <PayableAmount>5520.00</PayableAmount>
  <PaymentMethod><UniversalBankTransaction>
    <BeneficiaryAccount><IBAN>AT723400000123456789</IBAN></BeneficiaryAccount>
    <PaymentReference>HP-2026-1187</PaymentReference>
  </UniversalBankTransaction></PaymentMethod>
  <PaymentConditions><DueDate>2026-12-12</DueDate></PaymentConditions>
</Invoice>"""

FACTUR_X = f"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
    xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
    xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
  <rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>
    <ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
  <rsm:ExchangedDocument><ram:ID>DS-4471</ram:ID><ram:TypeCode>380</ram:TypeCode>
    <ram:IssueDateTime><udt:DateTimeString format="102">20261118</udt:DateTimeString></ram:IssueDateTime>
  </rsm:ExchangedDocument>
  <rsm:SupplyChainTradeTransaction>
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:SpecifiedTradeProduct><ram:Name>Wartung CNC-Fräse vor Ort</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="HUR">6</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>AE</ram:CategoryCode>
          <ram:RateApplicablePercent>0</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>570.00</ram:LineTotalAmount>
        </ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:SpecifiedTradeProduct><ram:Name>Anfahrtspauschale</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="C62">1</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>AE</ram:CategoryCode>
          <ram:RateApplicablePercent>0</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>80.00</ram:LineTotalAmount>
        </ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>
    <ram:ApplicableHeaderTradeAgreement>
      <ram:SellerTradeParty><ram:Name>CNC-Service Bauer GmbH</ram:Name>
        <ram:PostalTradeAddress><ram:PostcodeCode>83022</ram:PostcodeCode><ram:LineOne>Am Gewerbering 7</ram:LineOne>
          <ram:CityName>Rosenheim</ram:CityName><ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">DE281459037</ram:ID></ram:SpecifiedTaxRegistration>
      </ram:SellerTradeParty>
      <ram:BuyerTradeParty><ram:Name>{CUSTOMER["name"]}</ram:Name>
        <ram:PostalTradeAddress><ram:PostcodeCode>{CUSTOMER["zip"]}</ram:PostcodeCode>
          <ram:LineOne>{CUSTOMER["street"]}</ram:LineOne><ram:CityName>{CUSTOMER["town"]}</ram:CityName>
          <ram:CountryID>AT</ram:CountryID></ram:PostalTradeAddress>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{CUSTOMER["uid"]}</ram:ID></ram:SpecifiedTaxRegistration>
      </ram:BuyerTradeParty>
    </ram:ApplicableHeaderTradeAgreement>
    <ram:ApplicableHeaderTradeDelivery><ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>
      <udt:DateTimeString format="102">20261116</udt:DateTimeString></ram:OccurrenceDateTime>
    </ram:ActualDeliverySupplyChainEvent></ram:ApplicableHeaderTradeDelivery>
    <ram:ApplicableHeaderTradeSettlement>
      <ram:PaymentReference>DS-4471</ram:PaymentReference>
      <ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
      <ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>
        <ram:PayeePartyCreditorFinancialAccount><ram:IBANID>DE09711500000020487315</ram:IBANID>
        </ram:PayeePartyCreditorFinancialAccount>
      </ram:SpecifiedTradeSettlementPaymentMeans>
      <ram:ApplicableTradeTax><ram:CalculatedAmount>0.00</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode>
        <ram:BasisAmount>650.00</ram:BasisAmount><ram:CategoryCode>AE</ram:CategoryCode>
        <ram:RateApplicablePercent>0</ram:RateApplicablePercent></ram:ApplicableTradeTax>
      <ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime>
        <udt:DateTimeString format="102">20261202</udt:DateTimeString></ram:DueDateDateTime>
      </ram:SpecifiedTradePaymentTerms>
      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>
        <ram:LineTotalAmount>650.00</ram:LineTotalAmount>
        <ram:TaxBasisTotalAmount>650.00</ram:TaxBasisTotalAmount>
        <ram:TaxTotalAmount currencyID="EUR">0.00</ram:TaxTotalAmount>
        <ram:GrandTotalAmount>650.00</ram:GrandTotalAmount>
        <ram:DuePayableAmount>650.00</ram:DuePayableAmount>
      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>
    </ram:ApplicableHeaderTradeSettlement>
  </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>"""

# The visible page says the same as the XML, and like the XML it lacks the reverse-charge note.
PAGE_LINES = [
    "CNC-Service Bauer GmbH, Am Gewerbering 7, 83022 Rosenheim, Deutschland",
    "USt-IdNr. DE281459037",
    "",
    "An: Tischlerei Huber e.U., Stadtplatz 3, 4600 Wels, Österreich, UID ATU66190472",
    "",
    "Rechnung DS-4471          Rechnungsdatum 18.11.2026          Leistungsdatum 16.11.2026",
    "",
    "6 Std.  Wartung CNC-Fräse vor Ort  à 95,00 EUR          570,00 EUR",
    "1       Anfahrtspauschale                                  80,00 EUR",
    "",
    "Nettobetrag 650,00 EUR    USt 0,00 EUR    Rechnungsbetrag 650,00 EUR",
    "Zahlbar bis 02.12.2026 auf DE09 7115 0000 0020 4873 15",
    "",
    "Diese Rechnung enthält die E-Rechnung factur-x.xml (EN 16931).",
]


def _pdf_text(line: str) -> bytes:
    escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return b"(" + escaped.encode("cp1252") + b") Tj T*"


def _stream(head: str, data: bytes) -> bytes:
    return f"<< {head} /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream"


def pdf_with_invoice(lines: list[str], attachment: str, xml: bytes) -> bytes:
    """A one-page PDF (Helvetica, WinAnsi) with ``xml`` embedded as ``attachment`` (Factur-X style)."""
    content = b"BT /F1 10 Tf 13 TL 56 790 Td " + b" ".join(_pdf_text(line) for line in lines) + b" ET"
    objects = {
        1: f"<< /Type /Catalog /Pages 2 0 R /Names << /EmbeddedFiles << /Names [({attachment}) 6 0 R] >> >> "
           "/AF [6 0 R] >>".encode("latin-1"),
        2: b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        4: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
           b"/Contents 5 0 R >>",
        5: _stream("", content),
        6: f"<< /Type /Filespec /F ({attachment}) /UF ({attachment}) /AFRelationship /Data "
           "/EF << /F 7 0 R >> >>".encode("latin-1"),
        7: _stream("/Type /EmbeddedFile /Subtype /text#2Fxml", xml),
    }
    out, offsets = bytearray(PDF_HEADER), []
    for number, body in objects.items():
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def fixtures() -> dict[str, bytes]:
    """Relative path in the case folder -> exact file bytes."""
    return {XML_NAME: _one_line(EBINTERFACE),
            PDF_NAME: pdf_with_invoice(PAGE_LINES, "factur-x.xml", _one_line(FACTUR_X))}


def main() -> None:
    for name, data in fixtures().items():
        target = CASE / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


if __name__ == "__main__":
    main()
