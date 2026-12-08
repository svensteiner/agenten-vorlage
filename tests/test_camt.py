"""CAMT bank statements: own camt.053.001.02 and .08 fixtures, balances, unsafe XML."""

import unittest
from decimal import Decimal
from pathlib import Path

from agentkit import camt

ROOT = Path(__file__).resolve().parents[1]

# camt.053.001.02 as Austrian banks (George Business, ELBA) deliver it: Sts as text, Nm without Pty,
# PRCD instead of OPBD, a batch with two details and one pending entry.
CAMT_02 = b"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
 <BkToCstmrStmt>
  <GrpHdr><MsgId>M1</MsgId></GrpHdr>
  <Stmt>
   <Id>2026-10</Id>
   <FrToDt><FrDt>2026-10-01</FrDt><ToDt>2026-10-31</ToDt></FrToDt>
   <Acct><Id><IBAN>AT23 3400 0000 0123 4567</IBAN></Id><Ccy>EUR</Ccy></Acct>
   <Bal><Tp><CdOrPrtry><Cd>PRCD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">100.00</Amt><CdtDbtInd>DBIT</CdtDbtInd></Bal>
   <Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">200.00</Amt><CdtDbtInd>CRDT</CdtDbtInd></Bal>
   <Ntry>
    <Amt Ccy="EUR">350.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>BOOK</Sts>
    <BookgDt><Dt>2026-10-05</Dt></BookgDt><ValDt><Dt>2026-10-06</Dt></ValDt>
    <NtryDtls><Btch><NbOfTxs>2</NbOfTxs></Btch>
     <TxDtls><Amt Ccy="EUR">150.00</Amt>
      <RltdPties><Dbtr><Nm>Mayr</Nm></Dbtr><DbtrAcct><Id><IBAN>AT871200052066543301</IBAN></Id></DbtrAcct></RltdPties>
      <RmtInf><Strd><CdtrRefInf><Ref>RF18AR5</Ref></CdtrRefInf></Strd></RmtInf></TxDtls>
     <TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">200.00</Amt></TxAmt></AmtDtls>
      <RltdPties><Dbtr><Nm>Gruber</Nm></Dbtr><DbtrAcct><Id><IBAN>AT871200052066543302</IBAN></Id></DbtrAcct></RltdPties>
      <RmtInf><Ustrd>AR-6</Ustrd></RmtInf></TxDtls>
    </NtryDtls>
   </Ntry>
   <Ntry>
    <Amt Ccy="EUR">50.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts><RvslInd>false</RvslInd>
    <ValDt><Dt>2026-10-31</Dt></ValDt><AddtlNtryInf>Spesen</AddtlNtryInf>
   </Ntry>
   <Ntry>
    <Amt Ccy="EUR">999.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>PDNG</Sts>
   </Ntry>
  </Stmt>
 </BkToCstmrStmt>
</Document>"""

EVAL_08 = ROOT / "agentkit/spezialisten/bmd-buchungsvorschlag/evals/kontoauszug-camt/kontoauszug-2026-11.xml"


def _minimal(namespace: str, container: str, item: str, entries: str = "", balances: str = "") -> bytes:
    return (f'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:{namespace}"><{container}><{item}>'
            f"<Id>1</Id><Acct><Id><IBAN>AT233400000001234567</IBAN></Id><Ccy>EUR</Ccy></Acct>"
            f"{balances}{entries}</{item}></{container}></Document>").encode()


class CamtParseTests(unittest.TestCase):
    def test_version_02_with_batch_previous_closing_and_pending_entry(self):
        [statement] = camt.parse_camt_xml(CAMT_02)
        self.assertEqual("camt.053.001.02", statement.schema_version)
        self.assertEqual("AT233400000001234567", statement.account_iban)
        self.assertEqual(("2026-10-01", "2026-10-31"), (statement.from_date, statement.to_date))
        self.assertEqual(Decimal("-100.00"), statement.opening_balance)
        self.assertEqual(Decimal("300.00"), statement.booked_movement)  # pending 999 is not counted
        self.assertTrue(statement.balance_ok)
        batch, fees, pending = statement.entries
        self.assertEqual(["Mayr", "Gruber"], [d.debtor_name for d in batch.details])
        self.assertEqual("RF18AR5", batch.details[0].creditor_reference)
        self.assertEqual(Decimal("200.00"), batch.details[1].amount)
        self.assertEqual(Decimal("-50.00"), fees.signed_amount)
        self.assertEqual(("PDNG", None), (pending.status, pending.booking_date))
        self.assertEqual(["1 Buchung(en) noch nicht gebucht (vorgemerkt); nicht in den Bewegungen enthalten"],
                         statement.warnings)

    def test_version_08_eval_statement_balances(self):
        [statement] = camt.parse_camt_xml(EVAL_08.read_bytes())
        self.assertEqual("camt.053.001.08", statement.schema_version)
        self.assertTrue(statement.balance_ok)
        self.assertEqual("Papierhaus Linz GmbH", statement.entries[1].details[0].creditor_name)
        self.assertEqual(Decimal("120.00"), statement.entries[1].details[0].amount)  # taken from the entry
        self.assertIsNone(statement.entries[0].details[0].end_to_end_id)  # NOTPROVIDED is no reference
        self.assertEqual([], statement.warnings)

    def test_balance_mismatch_is_reported(self):
        [statement] = camt.parse_camt_xml(CAMT_02.replace(b">200.00</Amt><CdtDbtInd>CRDT", b">210.00</Amt><CdtDbtInd>CRDT"))
        self.assertFalse(statement.balance_ok)
        self.assertIn("Anfangssaldo plus gebuchte Bewegungen ergibt nicht den Endsaldo", statement.warnings)

    def test_batch_inconsistencies_are_warnings(self):
        text = CAMT_02.replace(b"<NbOfTxs>2</NbOfTxs>", b"<NbOfTxs>3</NbOfTxs>").replace(b">350.00<", b">360.00<")
        warnings = camt.parse_camt_xml(text)[0].warnings
        self.assertIn("Buchung 1 meldet 3 Teilbuchungen, enthält aber 2", warnings)
        self.assertIn("Buchung 1: Summe der Teilbuchungen ist nicht der Buchungsbetrag", warnings)

    def test_report_and_notification_without_balances(self):
        entry = ("<Ntry><Amt Ccy='EUR'>5.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts><Cd>BOOK</Cd></Sts>"
                 "<NtryDtls><TxDtls><Amt Ccy='EUR'>2.00</Amt></TxDtls><TxDtls><Amt Ccy='EUR'>3.00</Amt>"
                 "</TxDtls></NtryDtls></Ntry><Ntry><Amt Ccy='EUR'>1.00</Amt><CdtDbtInd>DBIT</CdtDbtInd>"
                 "<Sts><Cd>BOOK</Cd></Sts></Ntry>")
        for namespace, container, item in [("camt.052.001.08", "BkToCstmrAcctRpt", "Rpt"),
                                           ("camt.054.001.04", "BkToCstmrDbtCdtNtfctn", "Ntfctn")]:
            with self.subTest(namespace):
                [statement] = camt.parse_camt_xml(_minimal(namespace, container, item, entry))
                self.assertIsNone(statement.balance_ok)
                self.assertEqual(Decimal("-6.00"), statement.booked_movement)
                self.assertIn("Buchung 2 hat weder Buchungs- noch Valutadatum", statement.warnings)

    def test_unsafe_or_invalid_documents_are_refused(self):
        xxe = (b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///c:/windows/win.ini">]>'
               b'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08">&x;</Document>')
        cases = {
            "DOCTYPE": xxe,
            "ENTITY": b"<a><!ENTITY x 'y'></a>",
            "leer": b"",
            "UTF-8": "<a/>".encode("utf-16"),
            "XML": b"<Document><unclosed></Document>",
            "unterstütztes": b'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"/>',
            "keinen Kontoauszug": b'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"/>',
            "Konto-IBAN": _minimal("camt.053.001.02", "BkToCstmrStmt", "Stmt").replace(b"<IBAN>AT233400000001234567</IBAN>", b""),
            "keine Zahl": CAMT_02.replace(b">350.00<", b">3x0<"),
            "weder CRDT": CAMT_02.replace(b"<CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK", b"<CdtDbtInd>X</CdtDbtInd><Sts>BOOK"),
            "Betrag fehlt": CAMT_02.replace(b'<Amt Ccy="EUR">50.00</Amt>', b""),
            "negativ": CAMT_02.replace(b">50.00<", b">-50.00<"),
            "Sammelbuchung": CAMT_02.replace(b"<NbOfTxs>2<", b"<NbOfTxs>zwei<"),
            "ohne Betrag": CAMT_02.replace(b"<Amt Ccy=\"EUR\">150.00</Amt>", b""),
        }
        for message, data in cases.items():
            with self.subTest(message), self.assertRaisesRegex(camt.CamtError, message):
                camt.parse_camt_xml(data)

    def test_size_limit(self):
        with self.assertRaisesRegex(camt.CamtError, "größer"):
            camt.parse_camt_xml(b" " * (camt.MAX_XML_BYTES + 1))

    def test_mask_iban(self):
        self.assertEqual("AT23 … 4567", camt.mask_iban("AT233400000001234567"))
        self.assertEqual("AT23", camt.mask_iban("AT23"))


if __name__ == "__main__":
    unittest.main()
