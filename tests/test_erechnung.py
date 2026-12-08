"""erechnung_lesen: ebInterface, CII and UBL from synthetic fixtures written here, plus PDF embedding.

All fixtures are invented for these tests (names, numbers, IBANs); none is copied from a
specification's sample files.
"""

import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from agentkit import erechnung, erechnung_xml
from agentkit.mcp import Fehler

from tests.test_dokumente import make_pdf

SUPPLIER_UID = "ATU13585627"
CUSTOMER_UID = "DE136695976"
IBAN_AT = "AT611904300234573201"
IBAN_DE = "DE89370400440532013000"


def ebinterface(gross="1227.30", payable="1227.30", version="6p1", delivery="<Delivery><Date>2026-03-02</Date></Delivery>",
                recipient_uid=CUSTOMER_UID) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="http://www.ebinterface.at/schema/{version}/" GeneratingSystem="AgentKit-Test"
         DocumentType="Invoice" InvoiceCurrency="EUR" Language="de">
  <InvoiceNumber>AT-2026-0815</InvoiceNumber>
  <InvoiceDate>2026-03-05</InvoiceDate>
  {delivery}
  <Biller>
    <VATIdentificationNumber>{SUPPLIER_UID}</VATIdentificationNumber>
    <Address><Name>Werkstatt Huber KG</Name><Street>Erlenweg 4</Street><Town>Linz</Town><ZIP>4020</ZIP>
      <Country CountryCode="AT">Österreich</Country></Address>
  </Biller>
  <InvoiceRecipient>
    <VATIdentificationNumber>{recipient_uid}</VATIdentificationNumber>
    <Address><Name>Beispiel Handel GmbH</Name><Street>Am Markt 1</Street><Town>Passau</Town><ZIP>94032</ZIP>
      <Country CountryCode="DE">Deutschland</Country></Address>
  </InvoiceRecipient>
  <Details><ItemList>
    <ListLineItem><Description>Wartung Hydraulik</Description><Quantity Unit="HUR">12.5</Quantity>
      <UnitPrice>81.60</UnitPrice>
      <TaxItem><TaxableAmount>1020.00</TaxableAmount><TaxPercent TaxCategoryCode="S">20</TaxPercent></TaxItem>
      <LineItemAmount>1020.00</LineItemAmount></ListLineItem>
    <ListLineItem><Description>Fachbuch</Description><Quantity Unit="STK">1</Quantity><UnitPrice>3.00</UnitPrice>
      <TaxItem><TaxableAmount>3.00</TaxableAmount><TaxPercent TaxCategoryCode="AA">10</TaxPercent></TaxItem>
      <LineItemAmount>3.00</LineItemAmount></ListLineItem>
  </ItemList></Details>
  <Tax>
    <TaxItem><TaxableAmount>1020.00</TaxableAmount><TaxPercent TaxCategoryCode="S">20</TaxPercent><TaxAmount>204.00</TaxAmount></TaxItem>
    <TaxItem><TaxableAmount>3.00</TaxableAmount><TaxPercent TaxCategoryCode="AA">10</TaxPercent><TaxAmount>0.30</TaxAmount></TaxItem>
  </Tax>
  <TotalGrossAmount>{gross}</TotalGrossAmount>
  <PayableAmount>{payable}</PayableAmount>
  <PaymentMethod><UniversalBankTransaction>
    <BeneficiaryAccount><IBAN>{IBAN_AT}</IBAN></BeneficiaryAccount>
    <PaymentReference>RF18539007547034</PaymentReference>
  </UniversalBankTransaction></PaymentMethod>
  <PaymentConditions><DueDate>2026-04-04</DueDate></PaymentConditions>
</Invoice>""".encode()


def cii(guideline="urn:cen.eu:en16931:2017", line_total="500.00", seller_uid=CUSTOMER_UID, tax="95.00",
        grand="595.00") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
    xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
    xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
  <rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>
    <ram:ID>{guideline}</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
  <rsm:ExchangedDocument><ram:ID>RE-4711</ram:ID><ram:TypeCode>380</ram:TypeCode>
    <ram:IssueDateTime><udt:DateTimeString format="102">20260310</udt:DateTimeString></ram:IssueDateTime>
  </rsm:ExchangedDocument>
  <rsm:SupplyChainTradeTransaction>
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:SpecifiedTradeProduct><ram:Name>Beratung Jahresabschluss</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="HUR">4</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode>
          <ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>400.00</ram:LineTotalAmount>
        </ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:SpecifiedTradeProduct><ram:Name>Reisekosten pauschal</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="C62">1</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>100.00</ram:LineTotalAmount>
        </ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>
    <ram:ApplicableHeaderTradeAgreement>
      <ram:BuyerReference>04011000-12345-34</ram:BuyerReference>
      <ram:SellerTradeParty><ram:Name>Kanzlei Sommer GmbH</ram:Name>
        <ram:PostalTradeAddress><ram:PostcodeCode>80331</ram:PostcodeCode><ram:LineOne>Lindenstraße 9</ram:LineOne>
          <ram:CityName>München</ram:CityName><ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="FC">143/123/45678</ram:ID></ram:SpecifiedTaxRegistration>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{seller_uid}</ram:ID></ram:SpecifiedTaxRegistration>
      </ram:SellerTradeParty>
      <ram:BuyerTradeParty><ram:Name>Werkstatt Huber KG</ram:Name>
        <ram:PostalTradeAddress><ram:PostcodeCode>4020</ram:PostcodeCode><ram:LineOne>Erlenweg 4</ram:LineOne>
          <ram:CityName>Linz</ram:CityName><ram:CountryID>AT</ram:CountryID></ram:PostalTradeAddress>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{SUPPLIER_UID}</ram:ID></ram:SpecifiedTaxRegistration>
      </ram:BuyerTradeParty>
    </ram:ApplicableHeaderTradeAgreement>
    <ram:ApplicableHeaderTradeDelivery><ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>
      <udt:DateTimeString format="102">20260228</udt:DateTimeString></ram:OccurrenceDateTime>
    </ram:ActualDeliverySupplyChainEvent></ram:ApplicableHeaderTradeDelivery>
    <ram:ApplicableHeaderTradeSettlement>
      <ram:PaymentReference>RE-4711</ram:PaymentReference>
      <ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
      <ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>
        <ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{IBAN_DE}</ram:IBANID></ram:PayeePartyCreditorFinancialAccount>
      </ram:SpecifiedTradeSettlementPaymentMeans>
      <ram:ApplicableTradeTax><ram:CalculatedAmount>{tax}</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode>
        <ram:BasisAmount>500.00</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode>
        <ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>
      <ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime><udt:DateTimeString format="102">20260409</udt:DateTimeString>
      </ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>
      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>
        <ram:LineTotalAmount>{line_total}</ram:LineTotalAmount>
        <ram:TaxBasisTotalAmount>500.00</ram:TaxBasisTotalAmount>
        <ram:TaxTotalAmount currencyID="EUR">{tax}</ram:TaxTotalAmount>
        <ram:GrandTotalAmount>{grand}</ram:GrandTotalAmount>
        <ram:DuePayableAmount>{grand}</ram:DuePayableAmount>
      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>
    </ram:ApplicableHeaderTradeSettlement>
  </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>""".encode()


def ubl(root="Invoice", customization="urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0") -> bytes:
    kind = "CreditNote" if root == "CreditNote" else "Invoice"
    quantity = "CreditedQuantity" if kind == "CreditNote" else "InvoicedQuantity"
    due = "" if kind == "CreditNote" else "<cbc:DueDate>2026-04-15</cbc:DueDate>"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<{root} xmlns="urn:oasis:names:specification:ubl:schema:xsd:{kind}-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:CustomizationID>{customization}</cbc:CustomizationID>
  <cbc:ID>2026-UBL-17</cbc:ID>
  <cbc:IssueDate>2026-03-16</cbc:IssueDate>{due}
  <cbc:{kind}TypeCode>{'381' if kind == 'CreditNote' else '380'}</cbc:{kind}TypeCode>
  <cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
  <cac:InvoicePeriod><cbc:StartDate>2026-02-01</cbc:StartDate><cbc:EndDate>2026-02-28</cbc:EndDate></cac:InvoicePeriod>
  <cac:AccountingSupplierParty><cac:Party>
    <cac:PostalAddress><cbc:StreetName>Lindenstraße 9</cbc:StreetName><cbc:CityName>München</cbc:CityName>
      <cbc:PostalZone>80331</cbc:PostalZone><cac:Country><cbc:IdentificationCode>DE</cbc:IdentificationCode></cac:Country>
    </cac:PostalAddress>
    <cac:PartyTaxScheme><cbc:CompanyID>{CUSTOMER_UID}</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>
    <cac:PartyLegalEntity><cbc:RegistrationName>Kanzlei Sommer GmbH</cbc:RegistrationName></cac:PartyLegalEntity>
  </cac:Party></cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty><cac:Party>
    <cac:PartyName><cbc:Name>Stadtwerke Musterhausen</cbc:Name></cac:PartyName>
    <cac:PostalAddress><cbc:StreetName>Rathausplatz 2</cbc:StreetName><cbc:CityName>Musterhausen</cbc:CityName>
      <cbc:PostalZone>12345</cbc:PostalZone><cac:Country><cbc:IdentificationCode>DE</cbc:IdentificationCode></cac:Country>
    </cac:PostalAddress>
  </cac:Party></cac:AccountingCustomerParty>
  <cac:PaymentMeans><cbc:PaymentMeansCode>58</cbc:PaymentMeansCode><cbc:PaymentID>2026-UBL-17</cbc:PaymentID>
    <cac:PayeeFinancialAccount><cbc:ID>{IBAN_DE}</cbc:ID></cac:PayeeFinancialAccount></cac:PaymentMeans>
  <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">33.60</cbc:TaxAmount>
    <cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">120.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="EUR">22.80</cbc:TaxAmount>
      <cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent></cac:TaxCategory></cac:TaxSubtotal>
    <cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">154.29</cbc:TaxableAmount><cbc:TaxAmount currencyID="EUR">10.80</cbc:TaxAmount>
      <cac:TaxCategory><cbc:ID>AA</cbc:ID><cbc:Percent>7</cbc:Percent></cac:TaxCategory></cac:TaxSubtotal>
  </cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="EUR">284.29</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="EUR">274.29</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="EUR">307.89</cbc:TaxInclusiveAmount>
    <cbc:AllowanceTotalAmount currencyID="EUR">10.00</cbc:AllowanceTotalAmount>
    <cbc:PrepaidAmount currencyID="EUR">100.00</cbc:PrepaidAmount>
    <cbc:PayableAmount currencyID="EUR">207.89</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:{kind}Line><cbc:ID>1</cbc:ID><cbc:{quantity} unitCode="C62">3</cbc:{quantity}>
    <cbc:LineExtensionAmount currencyID="EUR">130.00</cbc:LineExtensionAmount>
    <cac:Item><cbc:Name>Wasserzähler</cbc:Name><cac:ClassifiedTaxCategory><cbc:Percent>19</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
  </cac:{kind}Line>
  <cac:{kind}Line><cbc:ID>2</cbc:ID><cbc:{quantity} unitCode="C62">1</cbc:{quantity}>
    <cbc:LineExtensionAmount currencyID="EUR">154.29</cbc:LineExtensionAmount>
    <cac:Item><cbc:Name>Fachliteratur</cbc:Name><cac:ClassifiedTaxCategory><cbc:Percent>7</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
  </cac:{kind}Line>
</{root}>""".encode()


def pdf_with(attachments: dict[str, bytes]) -> bytes:
    writer = PdfWriter(clone_from=io.BytesIO(make_pdf([["Rechnung RE-4711"]])))
    for name, data in attachments.items():
        writer.add_attachment(name, data)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class ErechnungTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name).resolve()

    def read(self, name: str, data: bytes) -> dict:
        target = self.folder / name
        target.write_bytes(data)
        return erechnung.lesen({"datei": str(target)})

    def failed(self, result: dict) -> list[str]:
        return [check["pruefung"] for check in result["pruefungen"]["summenprobe"] if not check["ok"]]


class EbInterfaceTests(ErechnungTestCase):
    def test_fields_amounts_and_checks(self):
        result = self.read("rechnung.xml", ebinterface())
        self.assertEqual("ebInterface 6.1", result["format"])
        self.assertEqual(("AT-2026-0815", "05.03.2026", "02.03.2026", "04.04.2026"),
                         (result["rechnungsnummer"], result["datum"], result["leistungsdatum"], result["faelligkeit"]))
        self.assertEqual({"name": "Werkstatt Huber KG", "anschrift": "Erlenweg 4, 4020, Linz, Österreich",
                          "uid": SUPPLIER_UID, "iban": IBAN_AT}, result["lieferant"])
        self.assertEqual(CUSTOMER_UID, result["kunde"]["uid"])
        self.assertEqual({"text": "Wartung Hydraulik", "menge": "12.5", "einheit": "HUR", "netto": "1020.00",
                          "ust_satz": "20"}, result["positionen"][0])
        self.assertEqual([{"satz": "20", "basis": "1020.00", "betrag": "204.00", "kategorie": "S", "befreiungsgrund": None},
                          {"satz": "10", "basis": "3.00", "betrag": "0.30", "kategorie": "AA", "befreiungsgrund": None}],
                         result["summen"]["ust"])
        self.assertEqual(("1023.00", "1227.30", "1227.30"),
                         (result["summen"]["netto"], result["summen"]["brutto"], result["summen"]["zahlbetrag"]))
        self.assertEqual(("EUR", "RF18539007547034", "Rechnung"),
                         (result["waehrung"], result["zahlungsreferenz"], result["rechnungsart"]))
        self.assertTrue(result["alles_ok"], result["auffaelligkeiten"])
        self.assertTrue(result["pruefungen"]["iban"]["gueltig"])
        self.assertTrue(result["pruefungen"]["uid_lieferant"]["gueltig"])
        self.assertEqual([], result["pruefungen"]["pflichtangaben_fehlend"])

    def test_gross_mismatch_is_found(self):
        result = self.read("falsch.xml", ebinterface(gross="1237.30", payable="1237.30"))
        self.assertEqual(["Netto + USt = Brutto"], self.failed(result))
        self.assertFalse(result["alles_ok"])
        self.assertIn("1237.30", result["auffaelligkeiten"][0])

    def test_period_missing_delivery_and_old_version(self):
        period = "<Delivery><Period><FromDate>2026-02-01</FromDate><ToDate>2026-02-28</ToDate></Period></Delivery>"
        self.assertEqual("01.02.2026 bis 28.02.2026", self.read("p.xml", ebinterface(delivery=period))["leistungsdatum"])
        result = self.read("ohne.xml", ebinterface(delivery=""))
        self.assertEqual(["Liefer-/Leistungsdatum oder -zeitraum"], result["pruefungen"]["pflichtangaben_fehlend"])
        with self.assertRaisesRegex(Fehler, "ebInterface 4.3 wird nicht gelesen"):
            self.read("alt.xml", ebinterface(version="4p3"))


class CiiTests(ErechnungTestCase):
    def test_factur_x_fields_and_checks(self):
        result = self.read("factur-x.xml", cii())
        self.assertEqual(("ZUGFeRD/Factur-X (CII)", "EN 16931"), (result["format"], result["profil"]))
        self.assertEqual(("RE-4711", "10.03.2026", "28.02.2026", "09.04.2026"),
                         (result["rechnungsnummer"], result["datum"], result["leistungsdatum"], result["faelligkeit"]))
        self.assertEqual(CUSTOMER_UID, result["lieferant"]["uid"])
        self.assertEqual("Lindenstraße 9, 80331, München, DE", result["lieferant"]["anschrift"])
        self.assertEqual([("Beratung Jahresabschluss", "4", "400.00", "19"), ("Reisekosten pauschal", "1", "100.00", "19")],
                         [(p["text"], p["menge"], p["netto"], p["ust_satz"]) for p in result["positionen"]])
        self.assertEqual("95.00", result["summen"]["ust_gesamt"])
        self.assertTrue(result["alles_ok"], result["auffaelligkeiten"])

    def test_profiles_and_xrechnung(self):
        xrechnung = self.read("x.xml", cii("urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"))
        self.assertEqual(("XRechnung (CII)", "XRechnung"), (xrechnung["format"], xrechnung["profil"]))
        minimum = self.read("m.xml", cii("urn:factur-x.eu:1p0:minimum"))
        self.assertEqual("MINIMUM", minimum["profil"])
        self.assertIn("keine Positionen", minimum["hinweise"][-1])
        basic = self.read("b.xml", cii("urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic"))
        self.assertEqual("BASIC", basic["profil"])

    def test_line_sum_and_vat_mismatch_are_found(self):
        result = self.read("summe.xml", cii(line_total="510.00"))
        self.assertEqual(["Positionen = Positionssumme", "Positionssumme ± Zu-/Abschläge = Netto"], self.failed(result))
        result = self.read("ust.xml", cii(tax="96.00", grand="596.00"))
        self.assertEqual(["USt 19 %"], self.failed(result))

    def test_wrong_uid_is_reported(self):
        result = self.read("uid.xml", cii(seller_uid="DE136695975"))
        self.assertFalse(result["pruefungen"]["uid_lieferant"]["gueltig"])
        self.assertIn("UID Lieferant: Prüfziffer stimmt nicht", result["auffaelligkeiten"][0])


class UblTests(ErechnungTestCase):
    def test_xrechnung_ubl_fields_and_checks(self):
        result = self.read("xr.xml", ubl())
        self.assertEqual("XRechnung (UBL)", result["format"])
        self.assertEqual(("2026-UBL-17", "16.03.2026", "01.02.2026 bis 28.02.2026", "15.04.2026"),
                         (result["rechnungsnummer"], result["datum"], result["leistungsdatum"], result["faelligkeit"]))
        self.assertEqual("Kanzlei Sommer GmbH", result["lieferant"]["name"])
        self.assertEqual("Stadtwerke Musterhausen", result["kunde"]["name"])
        self.assertEqual(("284.29", "10.00", "274.29", "33.60", "307.89", "207.89"),
                         tuple(result["summen"][k] for k in ("positionen", "abschlaege", "netto", "ust_gesamt",
                                                              "brutto", "zahlbetrag")))
        self.assertEqual("2026-UBL-17", result["zahlungsreferenz"])
        self.assertTrue(result["alles_ok"], result["auffaelligkeiten"])
        self.assertIn("Fachliteratur", [p["text"] for p in result["positionen"]])

    def test_credit_note_and_other_customizations(self):
        credit = self.read("gs.xml", ubl(root="CreditNote", customization="urn:fdc:peppol.eu:2017:poacc:billing:3.0"))
        self.assertEqual(("Peppol BIS (UBL)", "Gutschrift", None), (credit["format"], credit["rechnungsart"],
                                                                    credit["faelligkeit"]))
        self.assertEqual(["3", "1"], [p["menge"] for p in credit["positionen"]])
        self.assertEqual("UBL", self.read("u.xml", ubl(customization="eigen"))["format"])


class PdfTests(ErechnungTestCase):
    def test_embedded_factur_x_is_read(self):
        result = self.read("rechnung.pdf", pdf_with({"factur-x.xml": cii()}))
        self.assertEqual("rechnung.pdf, Anhang factur-x.xml", result["quelle"])
        self.assertEqual("RE-4711", result["rechnungsnummer"])

    def test_other_xml_attachment_is_tried_and_none_is_refused(self):
        result = self.read("eb.pdf", pdf_with({"beleg.xml": ebinterface()}))
        self.assertEqual("ebInterface 6.1", result["format"])
        with self.assertRaisesRegex(Fehler, "keine eingebettete E-Rechnung"):
            self.read("leer.pdf", make_pdf([["nur Text"]]))
        with self.assertRaisesRegex(Fehler, "als PDF nicht lesbar"):
            self.read("kaputt.pdf", b"%PDF-1.4 kaputt")


    def test_only_the_chosen_attachment_is_decompressed(self):
        data = pdf_with({"factur-x.xml": cii(), "anlage.xml": b"<x/>"})
        loaded = []
        original = erechnung.PdfReader._get_attachment_contents
        with patch.object(erechnung.PdfReader, "_get_attachment_contents",
                          side_effect=lambda *args, **kwargs: loaded.append(1) or original(*args, **kwargs)):
            self.assertEqual("RE-4711", self.read("zwei.pdf", data)["rechnungsnummer"])
        self.assertEqual(1, len(loaded))

    def test_unreadable_attachment_stream_is_refused(self):
        with patch.object(erechnung.PdfReader, "_get_attachment_contents", side_effect=ValueError("zlib")),                 self.assertRaisesRegex(Fehler, "Anhang factur-x.xml ist nicht lesbar"):
            self.read("defekt.pdf", pdf_with({"factur-x.xml": cii()}))


class BoundaryTests(ErechnungTestCase):
    def test_xxe_and_entities_are_refused(self):
        hostile = (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
                   b'<Invoice xmlns="http://www.ebinterface.at/schema/6p1/">&x;</Invoice>')
        with self.assertRaisesRegex(Fehler, "DOCTYPE"):
            self.read("xxe.xml", hostile)
        with self.assertRaisesRegex(Fehler, "DOCTYPE"):
            self.read("xxe.pdf", pdf_with({"factur-x.xml": hostile}))

    def test_unknown_broken_and_unsupported_files(self):
        with self.assertRaisesRegex(Fehler, "keine bekannte E-Rechnung"):
            self.read("fremd.xml", b"<Bestellung/>")
        with self.assertRaisesRegex(Fehler, "ZUGFeRD 1.0"):
            self.read("z1.xml", b'<CrossIndustryDocument xmlns="urn:ferd:CrossIndustryDocument:invoice:1p0"/>')
        with self.assertRaisesRegex(Fehler, "kein gültiges XML"):
            self.read("kaputt.xml", b"<Invoice>")
        with self.assertRaisesRegex(Fehler, "UTF-16"):
            self.read("u16.xml", "<a/>".encode("utf-16"))
        with self.assertRaisesRegex(Fehler, "keine Zahl"):
            self.read("betrag.xml", ebinterface(gross="zwölf"))
        with self.assertRaisesRegex(Fehler, "unplausibel groß"):
            self.read("riesig.xml", cii(grand="1E+40"))
        with self.assertRaisesRegex(Fehler, "SupplyChainTradeTransaction"):
            self.read("leer.xml", b'<CrossIndustryInvoice xmlns="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"/>')
        with self.assertRaisesRegex(Fehler, ".xml oder als PDF"):
            self.read("r.docx", b"x")
        with self.assertRaisesRegex(Fehler, "Datei fehlt"):
            erechnung.lesen({"datei": str(self.folder / "nix.xml")})
        with patch.object(erechnung_xml, "MAX_XML_BYTES", 10), self.assertRaisesRegex(Fehler, "größer als"):
            self.read("gross.xml", ebinterface())
        with patch.object(erechnung, "MAX_FILE_BYTES", 10), self.assertRaisesRegex(Fehler, "größer als"):
            self.read("gross2.xml", ebinterface())


class VariantTests(ErechnungTestCase):
    def test_document_level_reduction_in_ebinterface(self):
        data = ebinterface(gross="1215.30", payable="1215.30").replace(
            b"</Details>", b"</Details><ReductionAndSurchargeDetails><Reduction><BaseAmount>1020.00</BaseAmount>"
                           b"<Amount>10.00</Amount></Reduction></ReductionAndSurchargeDetails>").replace(
            b"<TaxableAmount>1020.00</TaxableAmount><TaxPercent TaxCategoryCode=\"S\">20</TaxPercent><TaxAmount>204.00",
            b"<TaxableAmount>1010.00</TaxableAmount><TaxPercent TaxCategoryCode=\"S\">20</TaxPercent><TaxAmount>202.00")
        result = self.read("rabatt.xml", data)
        self.assertEqual(("10.00", "1013.00"), (result["summen"]["abschlaege"], result["summen"]["netto"]))
        self.assertTrue(result["alles_ok"], result["auffaelligkeiten"])

    def test_delivery_variants_in_cii_and_ubl(self):
        no_day = cii().replace(b">20260228<", b"><")
        data = no_day.replace(
            b"<ram:PaymentReference>", b"<ram:BillingSpecifiedPeriod><ram:StartDateTime><udt:DateTimeString format=\"102\">"
            b"20260201</udt:DateTimeString></ram:StartDateTime><ram:EndDateTime><udt:DateTimeString format=\"102\">"
            b"2026-W09</udt:DateTimeString></ram:EndDateTime></ram:BillingSpecifiedPeriod><ram:PaymentReference>")
        self.assertEqual("01.02.2026 bis 2026-W09", self.read("periode.xml", data)["leistungsdatum"])
        self.assertIsNone(self.read("ohne.xml", no_day)["leistungsdatum"])
        day = ubl().replace(b"<cac:InvoicePeriod>", b"<cac:Delivery><cbc:ActualDeliveryDate>2026-03-01"
                                                    b"</cbc:ActualDeliveryDate></cac:Delivery><cac:InvoicePeriod>")
        self.assertEqual("01.03.2026", self.read("tag.xml", day)["leistungsdatum"])
        none = ubl().replace(b"<cac:InvoicePeriod>", b"<cac:Unused>").replace(b"</cac:InvoicePeriod>", b"</cac:Unused>")
        self.assertIsNone(self.read("keins.xml", none)["leistungsdatum"])

    def test_encrypted_pdf_is_refused(self):
        writer = PdfWriter(clone_from=io.BytesIO(pdf_with({"factur-x.xml": cii()})))
        writer.encrypt("geheim")
        buffer = io.BytesIO()
        writer.write(buffer)
        with self.assertRaisesRegex(Fehler, "passwortgeschützt"):
            self.read("geheim.pdf", buffer.getvalue())


    def test_foreign_currency_gets_a_note_on_the_euro_limits(self):
        result = self.read("chf.xml", ebinterface().replace(b'InvoiceCurrency="EUR"', b'InvoiceCurrency="CHF"'))
        self.assertTrue(any("Währung CHF" in note for note in result["hinweise"]))
        self.assertFalse(any("Währung" in note for note in self.read("eur.xml", ebinterface())["hinweise"]))


class UidAndRuleTests(unittest.TestCase):
    def test_uid_formats_and_check_digits(self):
        self.assertTrue(erechnung.uid_pruefen("ATU 1358 5627")["gueltig"])
        self.assertTrue(erechnung.uid_pruefen("DE 136 695 976")["gueltig"])
        self.assertIn("Prüfziffer", erechnung.uid_pruefen("ATU13585628")["fehler"][0])
        self.assertIn("ATU und 8 Ziffern", erechnung.uid_pruefen("AT13585627")["fehler"][0])
        self.assertIn("DE und 9 Ziffern", erechnung.uid_pruefen("DE12345")["fehler"][0])
        self.assertIsNone(erechnung.uid_pruefen("FR40303265045")["gueltig"])
        self.assertIsNone(erechnung.uid_pruefen(None))

    def test_small_invoice_and_large_invoice_rules(self):
        invoice = erechnung.read_invoice(ebinterface(recipient_uid=""), "t.xml")
        missing, rules = erechnung._required_fields(invoice)
        self.assertEqual("§ 11 Abs. 1 UStG", rules)
        self.assertEqual([], missing)
        large = erechnung.read_invoice(ebinterface(gross="12227.30", recipient_uid=""), "t.xml")
        self.assertEqual(["UID des Kunden (Rechnung über 10.000 € brutto)"], erechnung._required_fields(large)[0])
        small = {**invoice, "summen": {**invoice["summen"], "brutto": erechnung.Decimal("120")},
                 "rechnungsnummer": None, "kunde": {"name": None, "anschrift": None, "uid": None}}
        missing, rules = erechnung._required_fields(small)
        self.assertEqual([], missing)
        self.assertIn("Kleinbetragsrechnung", rules)


NOTE = "Hinweis auf Steuerbefreiung bzw. Übergang der Steuerschuld"
RC_UID = "UID des Kunden (Übergang der Steuerschuld bzw. innergemeinschaftliche Lieferung)"


def cii_category(category: str, reason: str = "", rate: str = "<ram:RateApplicablePercent>0</ram:RateApplicablePercent>",
                 tax: str = "0.00", grand: str = "500.00") -> bytes:
    """The CII fixture without VAT: one header tax line of ``category``, optional ExemptionReason."""
    data = cii(tax=tax, grand=grand)
    data = data.replace(b"<ram:CategoryCode>S</ram:CategoryCode>", f"<ram:CategoryCode>{category}</ram:CategoryCode>".encode())
    data = data.replace(f"<ram:CalculatedAmount>{tax}</ram:CalculatedAmount>".encode(),
                        f"<ram:CalculatedAmount>{tax}</ram:CalculatedAmount>{reason}".encode() if tax else b"")
    header_rate = b"<ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>\n      <ram:SpecifiedTradePaymentTerms>"
    assert header_rate in data
    return data.replace(header_rate, f"{rate}</ram:ApplicableTradeTax>\n      <ram:SpecifiedTradePaymentTerms>".encode())


class TaxCategoryTests(ErechnungTestCase):
    def test_not_taxable_needs_no_rate_but_the_note(self):
        result = self.read("o.xml", cii_category("O", rate="", tax=""))
        self.assertEqual([f"{NOTE} (Kategorie O)"], result["pruefungen"]["pflichtangaben_fehlend"])
        self.assertEqual({"satz": None, "basis": "500.00", "betrag": None, "kategorie": "O", "befreiungsgrund": None},
                         result["summen"]["ust"][0])
        self.assertTrue(any("Steuerkategorie O (nicht steuerbar)" in note for note in result["hinweise"]))
        reason = "<ram:ExemptionReason>Nicht steuerbar, Leistungsort Drittland</ram:ExemptionReason>"
        data = cii_category("O", rate="", tax="").replace(b"<ram:BasisAmount>", reason.encode() + b"<ram:BasisAmount>")
        explained = self.read("o2.xml", data)
        self.assertEqual([], explained["pruefungen"]["pflichtangaben_fehlend"])
        self.assertEqual("Nicht steuerbar, Leistungsort Drittland", explained["summen"]["ust"][0]["befreiungsgrund"])

    def test_reverse_charge_needs_the_note_and_the_customer_uid(self):
        missing = self.read("ae.xml", cii_category("AE"))
        self.assertEqual([f"{NOTE} (Kategorie AE)"], missing["pruefungen"]["pflichtangaben_fehlend"])
        self.assertIn(f"Fehlende Angaben: {NOTE} (Kategorie AE)", missing["auffaelligkeiten"])
        code = "<ram:ExemptionReasonCode>VATEX-EU-AE</ram:ExemptionReasonCode>"
        self.assertTrue(self.read("ae2.xml", cii_category("AE", reason=code))["alles_ok"])
        no_uid = cii_category("AE", reason=code).replace(f'<ram:ID schemeID="VA">{SUPPLIER_UID}</ram:ID>'.encode(), b"")
        self.assertEqual([RC_UID], self.read("ae3.xml", no_uid)["pruefungen"]["pflichtangaben_fehlend"])

    def test_reverse_charge_with_vat_fails_the_sum_check(self):
        code = "<ram:ExemptionReasonCode>VATEX-EU-AE</ram:ExemptionReasonCode>"
        charged = cii_category("AE", reason=code, rate="<ram:RateApplicablePercent>19</ram:RateApplicablePercent>",
                               tax="95.00", grand="595.00")
        result = self.read("ae4.xml", charged)
        self.assertFalse(result["alles_ok"])
        self.assertTrue(any(problem.startswith("Summenprobe: Kategorie AE ohne USt")
                            for problem in result["auffaelligkeiten"]), result["auffaelligkeiten"])

    def test_reverse_charge_is_never_a_small_invoice(self):
        small = cii_category("AE", grand="120.00").replace(b"500.00", b"120.00").replace(b"400.00", b"20.00")
        missing, rules = erechnung._required_fields(erechnung.read_invoice(small, "k.xml"))
        self.assertEqual("§ 11 Abs. 1 UStG", rules)
        self.assertEqual([f"{NOTE} (Kategorie AE)"], missing)

    def test_ubl_exemption_reason_and_ebinterface_tax_exemption(self):
        exempt = ubl().replace(b"<cbc:ID>AA</cbc:ID><cbc:Percent>7</cbc:Percent>",
                               b"<cbc:ID>E</cbc:ID><cbc:Percent>7</cbc:Percent>")
        self.assertEqual([f"{NOTE} (Kategorie E)"], self.read("e.xml", exempt)["pruefungen"]["pflichtangaben_fehlend"])
        reason = exempt.replace(b"<cbc:Percent>7</cbc:Percent></cac:TaxCategory>",
                                b"<cbc:Percent>7</cbc:Percent><cbc:TaxExemptionReason>Steuerfrei nach \xc2\xa7 6"
                                b"</cbc:TaxExemptionReason></cac:TaxCategory>")
        self.assertEqual([], self.read("e2.xml", reason)["pruefungen"]["pflichtangaben_fehlend"])
        eb = ebinterface().replace(b'TaxCategoryCode="AA">10</TaxPercent><TaxAmount>0.30</TaxAmount>',
                                   b'TaxCategoryCode="G">10</TaxPercent><TaxAmount>0.30</TaxAmount>')
        self.assertEqual([f"{NOTE} (Kategorie G)"], self.read("g.xml", eb)["pruefungen"]["pflichtangaben_fehlend"])
        for note in (b"<TaxExemption>Ausfuhrlieferung</TaxExemption>", b'<TaxExemption TaxExemptionCode="VATEX-EU-G"/>',
                     b"<Comment>Steuerfreie Ausfuhr</Comment>"):
            with self.subTest(note=note):
                explained = eb.replace(b"<TaxAmount>0.30</TaxAmount>", b"<TaxAmount>0.30</TaxAmount>" + note)
                self.assertEqual([], self.read("g2.xml", explained)["pruefungen"]["pflichtangaben_fehlend"])

    def test_intra_community_supply_needs_customer_uid(self):
        eb = ebinterface(recipient_uid="").replace(b'TaxCategoryCode="AA">10</TaxPercent><TaxAmount>0.30</TaxAmount>',
                                                   b'TaxCategoryCode="K">10</TaxPercent><TaxAmount>0.30</TaxAmount>'
                                                   b"<TaxExemption>Innergemeinschaftliche Lieferung</TaxExemption>")
        self.assertEqual([RC_UID], self.read("k.xml", eb)["pruefungen"]["pflichtangaben_fehlend"])


def _fixture_script():
    script = Path(__file__).resolve().parents[1] / "scripts" / "fixture_erechnung.py"
    spec = importlib.util.spec_from_file_location("fixture_erechnung", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EvalFixtureTests(unittest.TestCase):
    """The committed e-invoices of the eval case are exactly what the script writes, on every OS."""

    def setUp(self):
        self.script = _fixture_script()

    def test_fixtures_are_regenerated_byte_for_byte(self):
        for name, data in self.script.fixtures().items():
            with self.subTest(name=name):
                self.assertEqual(data, (self.script.CASE / name).read_bytes())
                self.assertNotIn(b"\r", data)
                self.assertEqual(data, self.script.fixtures()[name])

    def test_line_endings_cannot_change_the_files(self):
        fixtures = self.script.fixtures()
        self.assertNotIn(b"\n", fixtures[self.script.XML_NAME])
        self.assertIn(b"\x00", fixtures[self.script.PDF_NAME][:16])  # git treats the PDF as binary

    def test_tools_read_the_fixtures_as_the_case_expects(self):
        clean = erechnung.lesen({"datei": str(self.script.CASE / self.script.XML_NAME)})
        self.assertTrue(clean["alles_ok"], clean["auffaelligkeiten"])
        self.assertEqual(("HP-2026-1187", "5520.00"), (clean["rechnungsnummer"], clean["summen"]["brutto"]))
        reverse = erechnung.lesen({"datei": str(self.script.CASE / self.script.PDF_NAME)})
        self.assertEqual("ds-4471.pdf, Anhang factur-x.xml", reverse["quelle"])
        self.assertEqual([f"Fehlende Angaben: {NOTE} (Kategorie AE)"], reverse["auffaelligkeiten"])
        self.assertTrue(reverse["pruefungen"]["uid_lieferant"]["gueltig"])
        self.assertTrue(reverse["pruefungen"]["iban"]["gueltig"])

    def test_pdf_text_layer_points_to_erechnung_lesen(self):
        from agentkit import dokumente
        result = dokumente.call("dokument_lesen", {"datei": str(self.script.CASE / self.script.PDF_NAME)})
        self.assertIn("Rechnung DS-4471", result["inhalt"])
        self.assertIn("erechnung_lesen", result["hinweise"][0])
        self.assertNotIn("Steuerschuld", result["inhalt"])


if __name__ == "__main__":
    unittest.main()
