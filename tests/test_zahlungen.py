"""Payment proposal: selection, cash discount, IBAN checks, credit notes, pain.001 file."""

import os
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import mock

from agentkit import mcp, zahlungen
from agentkit.mcp import Fehler
from agentkit.tabellen import parse_date

CASE = Path(zahlungen.__file__).parent / "spezialisten" / "bmd-buchungsvorschlag" / "evals" / "zahlungsvorschlag"
NS = {"p": zahlungen.NS}
AUFTRAGGEBER = {"auftraggeber_iban": "AT79 2011 1000 1234 5678", "auftraggeber_name": "Tischlerei Huber e.U."}
JETZT = datetime(2026, 11, 24, 9, 0)
# The eval case runs in 2030 so that no execution date ever lies in the past.
EVAL_JETZT = datetime(2030, 11, 22, 9, 0)
HEADER = "belegnr;partner;iban;betrag;faellig;skonto_prozent;skonto_bis\n"
STEINER = "AT28 3200 0000 7788 9900"
BERGER = "AT47 1490 0000 1122 3344"


def lauf(stichtag="30.11.2026", ausfuehrung="25.11.2026", skonto=True) -> zahlungen.Lauf:
    return zahlungen.Lauf(parse_date(stichtag), parse_date(ausfuehrung), skonto)


def posten(rows: str) -> list[zahlungen.Posten]:
    items, problems = zahlungen.offene_posten("offene_posten.csv", HEADER + rows)
    assert not problems, problems
    return items


class Folder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)

    def write(self, name: str, content: str) -> str:
        (self.folder / name).write_text(content, encoding="utf-8")
        return str(self.folder / name)

    def run_tool(self, rows: str, stamm: str | None = None, **extra) -> dict:
        arguments = {"offene_posten": self.write("offene_posten.csv", HEADER + rows), "stichtag": "30.11.2026",
                     "ausfuehrung": "25.11.2026", **AUFTRAGGEBER, **extra}
        if stamm is not None:
            arguments["lieferantenstamm"] = self.write("lieferantenstamm.csv", "partner;iban;bic\n" + stamm)
        return zahlungen.tool(arguments, jetzt=JETZT)


class AuswahlTests(unittest.TestCase):
    def test_due_and_discount_deadline_by_cut_off_are_paid_later_ones_wait(self):
        items = posten(f"ER-1;Steiner;{STEINER};-100,00;30.11.2026;;\n"   # due on the cut-off date
                       f"ER-2;Steiner;{STEINER};-200,00;15.12.2026;2;29.11.2026\n"  # discount ends before
                       f"ER-3;Steiner;{STEINER};-300,00;15.12.2026;2;10.12.2026\n"  # discount runs on
                       f"ER-4;Steiner;{STEINER};-400,00;01.12.2026;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.assertEqual(["ER-1", "ER-2"], sorted(z.posten.belegnr for z in result.zahlungen))
        self.assertEqual(["ER-3", "ER-4"], [p.belegnr for p in result.spaeter])

    def test_missing_due_date_is_never_guessed(self):
        result = zahlungen.auswaehlen(posten(f"ER-1;Steiner;{STEINER};-100,00;;;\n"), lauf(), None)
        self.assertEqual([], result.zahlungen)
        self.assertIn("Fälligkeit fehlt", result.nicht_aufgenommen[0]["grund"])

    def test_receivables_are_counted_not_paid(self):
        result = zahlungen.auswaehlen(posten(f"AR-1;Kunde;{STEINER};500,00;01.11.2026;;\n"), lauf(), None)
        self.assertEqual(([], 1), (result.zahlungen, result.forderungen))

    def test_duplicate_document_number_is_paid_once(self):
        items = posten(f"ER-1;Steiner;{STEINER};-100,00;01.11.2026;;\ner-1;Steiner;{STEINER};-100,00;01.11.2026;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.assertEqual(1, len(result.zahlungen))
        self.assertIn("doppelt", result.nicht_aufgenommen[0]["grund"])

    def test_unreadable_rows_are_named_with_file_and_line(self):
        items, problems = zahlungen.offene_posten("op.csv", HEADER + "ER-1;A;;abc;01.11.2026;;\n"
                                                  "ER-2;A;;-5,00;01.11.2026;15;01.11.2026\nER-3;A;;0;01.11.2026;;\n")
        self.assertEqual([], items)
        self.assertEqual(3, len(problems))
        self.assertTrue(problems[0].startswith("op.csv Zeile 2"))
        self.assertIn("Skonto", problems[1])

    def test_header_with_umlaut_and_missing_column(self):
        items, _ = zahlungen.offene_posten("op.csv", "Belegnr;Partner;IBAN;Betrag;Fällig\nER-1;A;;-5,00;01.11.2026\n")
        self.assertEqual(date(2026, 11, 1), items[0].faellig)
        with self.assertRaisesRegex(Fehler, "Spalte fehlt: faellig"):
            zahlungen.offene_posten("op.csv", "belegnr;partner;iban;betrag\n")
        with mock.patch.object(zahlungen, "MAX_ROWS", 1), self.assertRaisesRegex(Fehler, "mehr als 1 Zeilen"):
            zahlungen.offene_posten("op.csv", HEADER + "A;;;-1;;;\nB;;;-1;;;\n")

    def test_unsuitable_reference_or_missing_name_stays_out(self):
        items = posten(f"ER/1/;Steiner;{STEINER};-1,00;01.11.2026;;\nER-ä;Steiner;{STEINER};-1,00;01.11.2026;;\n"
                       f"ER-3;;{STEINER};-1,00;01.11.2026;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.assertEqual([], result.zahlungen)
        reasons = [n["grund"] for n in result.nicht_aufgenommen]
        self.assertTrue(all("SEPA-Referenz" in r for r in reasons[:2]), reasons)
        self.assertIn("Empfänger (partner) fehlt", result.nicht_aufgenommen[2]["grund"])


class SkontoTests(unittest.TestCase):
    def test_discount_is_rounded_half_up_and_reduces_the_amount(self):
        result = zahlungen.auswaehlen(posten(f"ER-1;Berger;{BERGER};-842,50;15.12.2026;3;29.11.2026\n"), lauf(), None)
        zahlung = result.zahlungen[0]
        self.assertEqual((Decimal("25.28"), Decimal("817.22")), (zahlung.skonto, zahlung.betrag))
        self.assertEqual("ER-1 abzgl. 3 % Skonto 25,28", zahlungen.verwendungszweck(zahlung))

    def test_expired_discount_pays_the_full_amount_with_a_note(self):
        result = zahlungen.auswaehlen(posten(f"ER-1;Berger;{BERGER};-100,00;20.11.2026;2;18.11.2026\n"), lauf(), None)
        zahlung = result.zahlungen[0]
        self.assertEqual(Decimal("100.00"), zahlung.betrag)
        self.assertIn("Skontofrist am 18.11.2026 abgelaufen", zahlung.hinweis)
        self.assertIn("überfällig seit 20.11.2026", zahlung.hinweis)

    def test_discount_can_be_switched_off(self):
        items = posten(f"ER-1;Berger;{BERGER};-100,00;20.11.2026;2;28.11.2026\n"
                       f"ER-2;Berger;{BERGER};-100,00;15.12.2026;2;28.11.2026\n")
        result = zahlungen.auswaehlen(items, lauf(skonto=False), None)
        self.assertEqual(["ER-1"], [z.posten.belegnr for z in result.zahlungen])
        self.assertEqual(Decimal("100.00"), result.zahlungen[0].betrag)
        self.assertIn("nicht genutzt", result.zahlungen[0].hinweis)
        self.assertEqual(["ER-2"], [p.belegnr for p in result.spaeter])

    def test_discount_without_deadline_is_not_taken(self):
        result = zahlungen.auswaehlen(posten(f"ER-1;Berger;{BERGER};-100,00;20.11.2026;2;\n"), lauf(), None)
        self.assertEqual(Decimal("100.00"), result.zahlungen[0].betrag)
        self.assertIn("ohne Frist", result.zahlungen[0].hinweis)


class BankarbeitstagTests(Folder):
    def test_easter_sunday_is_computed(self):
        for year, day in ((2024, date(2024, 3, 31)), (2026, date(2026, 4, 5)), (2030, date(2030, 4, 21)),
                          (2038, date(2038, 4, 25)), (2285, date(2285, 3, 22))):
            self.assertEqual(day, zahlungen.ostersonntag(year))

    def test_weekends_and_target2_holidays_move_to_the_next_business_day(self):
        cases = {date(2026, 11, 28): date(2026, 11, 30),  # Saturday
                 date(2026, 11, 29): date(2026, 11, 30),  # Sunday
                 date(2026, 4, 3): date(2026, 4, 7),  # Good Friday, then Easter Monday
                 date(2026, 4, 6): date(2026, 4, 7),  # Easter Monday
                 date(2026, 12, 25): date(2026, 12, 28),  # Christmas Day, Boxing Day on Saturday
                 date(2025, 12, 26): date(2025, 12, 29),  # Boxing Day on a Friday
                 date(2026, 12, 31): date(2026, 12, 31),  # New Year's Eve is a TARGET2 business day
                 date(2027, 1, 1): date(2027, 1, 4),
                 date(2026, 5, 1): date(2026, 5, 4)}
        for wanted, expected in cases.items():
            with self.subTest(wanted=wanted):
                self.assertEqual(expected, zahlungen.bankarbeitstag(wanted))

    def test_national_holidays_are_business_days(self):
        # Austria: 8 December, 15 August and 26 October are no TARGET2 holidays.
        for day in (date(2026, 12, 8), date(2025, 8, 15), date(2026, 10, 26), date(2026, 11, 25)):
            self.assertEqual(day, zahlungen.bankarbeitstag(day))

    def test_saturday_execution_is_requested_for_monday_and_named(self):
        result = self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n", ausfuehrung="28.11.2026")
        self.assertEqual(("30.11.2026", "28.11.2026"), (result["ausfuehrung"], result["ausfuehrung_gewuenscht"]))
        root = ET.parse(self.folder / "zahlungsvorschlag.xml").getroot()  # nosec B314 - generated here
        self.assertEqual("2026-11-30", root.findtext(".//p:ReqdExctnDt/p:Dt", namespaces=NS))
        report = (self.folder / "zahlungsvorschlag.md").read_text(encoding="utf-8")
        self.assertIn("Der 28.11.2026 ist kein Bankarbeitstag (TARGET2); die Bank führt am 30.11.2026 aus.", report)

    def test_business_day_execution_is_unchanged(self):
        result = self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")
        self.assertEqual(("25.11.2026", None), (result["ausfuehrung"], result["ausfuehrung_gewuenscht"]))
        self.assertNotIn("Bankarbeitstag", (self.folder / "zahlungsvorschlag.md").read_text(encoding="utf-8"))

    def test_discount_deadline_on_saturday_is_lost_and_reported(self):
        # Due anyway: paid in full with the reason. Not yet due: a question, never a silent wait.
        items = posten(f"ER-1;Berger;{BERGER};-100,00;27.11.2026;2;28.11.2026\n"
                       f"ER-2;Berger;{BERGER};-200,00;15.12.2026;2;28.11.2026\n"
                       f"ER-3;Berger;{BERGER};-300,00;15.12.2026;2;30.11.2026\n")
        result = zahlungen.auswaehlen(items, lauf(ausfuehrung="28.11.2026"), None)
        paid = {z.posten.belegnr: z for z in result.zahlungen}
        self.assertEqual(["ER-1", "ER-3"], sorted(paid))
        self.assertEqual((Decimal(0), Decimal("100.00")), (paid["ER-1"].skonto, paid["ER-1"].betrag))
        self.assertIn("Skontofrist endet vor dem nächsten Bankarbeitstag", paid["ER-1"].hinweis)
        self.assertNotIn("abgelaufen", paid["ER-1"].hinweis)
        self.assertEqual(Decimal("6.00"), paid["ER-3"].skonto)
        self.assertEqual(["ER-2"], [n["belegnr"] for n in result.nicht_aufgenommen])
        self.assertIn("Skontofrist endet vor dem nächsten Bankarbeitstag", result.nicht_aufgenommen[0]["grund"])
        self.assertEqual([], result.spaeter)

    def test_discount_lost_by_the_shift_is_not_reported_when_discount_is_off(self):
        items = posten(f"ER-2;Berger;{BERGER};-200,00;15.12.2026;2;28.11.2026\n")
        result = zahlungen.auswaehlen(items, lauf(ausfuehrung="28.11.2026", skonto=False), None)
        self.assertEqual(([], ["ER-2"]), (result.nicht_aufgenommen, [p.belegnr for p in result.spaeter]))

    def test_lost_discount_without_due_date_names_both_reasons(self):
        items = posten(f"ER-2;Berger;{BERGER};-200,00;;2;28.11.2026\n")
        result = zahlungen.auswaehlen(items, lauf(ausfuehrung="28.11.2026"), None)
        grund = result.nicht_aufgenommen[0]["grund"]
        self.assertIn("Skontofrist endet vor dem nächsten Bankarbeitstag", grund)
        self.assertIn("Fälligkeit fehlt", grund)

    def test_discount_on_good_friday_with_execution_on_holy_thursday_is_kept(self):
        items = posten(f"ER-1;Berger;{BERGER};-100,00;15.04.2026;2;03.04.2026\n")
        result = zahlungen.auswaehlen(items, lauf(stichtag="03.04.2026", ausfuehrung="02.04.2026"), None)
        self.assertEqual(Decimal("2.00"), result.zahlungen[0].skonto)


class IbanTests(unittest.TestCase):
    STAMM = {"steiner": {zahlungen.kennungen.normalize(STEINER): "BKAUATWW"}}

    def test_different_iban_becomes_a_question(self):
        result = zahlungen.auswaehlen(posten(f"ER-1;Steiner;{BERGER};-100,00;20.11.2026;;\n"), lauf(), self.STAMM)
        self.assertEqual([], result.zahlungen)
        self.assertIn("IBAN weicht vom Lieferantenstamm ab", result.nicht_aufgenommen[0]["grund"])
        self.assertIn("bekannte Telefonnummer", result.nicht_aufgenommen[0]["grund"])

    def test_known_iban_and_bic_come_from_the_master_file(self):
        result = zahlungen.auswaehlen(posten("ER-1;  STEINER ;;-100,00;20.11.2026;;\n"), lauf(), self.STAMM)
        self.assertEqual(("AT283200000077889900", "BKAUATWW"), (result.zahlungen[0].iban, result.zahlungen[0].bic))

    def test_unknown_supplier_or_ambiguous_master_entry_is_a_question(self):
        stamm = {"steiner": {"AT283200000077889900": None, "AT471490000011223344": None}}
        result = zahlungen.auswaehlen(posten("ER-1;Steiner;;-1,00;20.11.2026;;\nER-2;Neu;;-1,00;20.11.2026;;\n"),
                                      lauf(), stamm)
        self.assertEqual([], result.zahlungen)
        self.assertIn("mehrere", result.nicht_aufgenommen[0]["grund"])
        self.assertIn("nicht im Lieferantenstamm", result.nicht_aufgenommen[1]["grund"])

    def test_invalid_or_missing_iban_without_master_file(self):
        result = zahlungen.auswaehlen(posten("ER-1;A;AT28 3200 0000 7788 9901;-1,00;20.11.2026;;\n"
                                             "ER-2;A;;-1,00;20.11.2026;;\n"), lauf(), None)
        self.assertEqual([], result.zahlungen)
        self.assertIn("ungültig", result.nicht_aufgenommen[0]["grund"])
        self.assertIn("IBAN fehlt", result.nicht_aufgenommen[1]["grund"])

    def test_master_file_skips_invalid_iban_and_bic(self):
        stamm, problems = zahlungen.lieferantenstamm("stamm.csv", "partner;iban;bic\nA;AT00 1234;\n"
                                                     f"B;{STEINER};xx\nC;{BERGER};bkauatww\n")
        self.assertEqual({"b": {"AT283200000077889900": None}, "c": {"AT471490000011223344": "BKAUATWW"}}, stamm)
        self.assertEqual(2, len(problems))


class GutschriftTests(unittest.TestCase):
    def test_credit_note_is_offset_against_the_oldest_invoice(self):
        items = posten(f"ER-1;Wagner;{STEINER};-300,00;26.11.2026;;\nER-2;Wagner;{STEINER};-1.250,00;20.11.2026;;\n"
                       "GS-3;wagner;;120,00;;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        amounts = {z.posten.belegnr: z.betrag for z in result.zahlungen}
        self.assertEqual({"ER-2": Decimal("1130.00"), "ER-1": Decimal("300.00")}, amounts)
        self.assertEqual("verrechnet", result.gutschriften[0]["status"])
        self.assertEqual("ER-2 abzgl. Gutschrift GS-3 120,00", zahlungen.verwendungszweck(result.zahlungen[0]))

    def test_discount_is_taken_only_on_the_amount_paid_after_the_credit(self):
        items = posten(f"ER-1;Wagner;{STEINER};-1.000,00;15.12.2026;2;28.11.2026\nGS-2;Wagner;;100,00;;;\n")
        zahlung = zahlungen.auswaehlen(items, lauf(), None).zahlungen[0]
        self.assertEqual((Decimal("18.00"), Decimal("100.00"), Decimal("882.00")),
                         (zahlung.skonto, zahlung.gutschrift, zahlung.betrag))

    def test_each_invoice_names_only_the_credit_notes_used_on_it(self):
        items = posten(f"ER-1;Wagner;{STEINER};-50,00;01.11.2026;;\nER-2;Wagner;{STEINER};-80,00;02.11.2026;;\n"
                       "GS-3;Wagner;;50,00;;;\nGS-4;Wagner;;40,00;;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.assertEqual([("ER-2", ("GS-4",), Decimal("40.00"))],
                         [(z.posten.belegnr, z.gutschriften, z.betrag) for z in result.zahlungen])
        self.assertIn("GS-3", result.nicht_aufgenommen[0]["grund"])
        self.assertEqual(("90,00", "0,00"), (result.gutschriften[0]["verrechnet"], result.gutschriften[0]["rest"]))

    def test_credit_larger_than_invoices_is_reported_with_rest(self):
        items = posten(f"ER-1;Wagner;{STEINER};-100,00;20.11.2026;;\nGS-2;Wagner;;150,00;;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.assertEqual([], result.zahlungen)
        self.assertIn("vollständig verrechnet", result.nicht_aufgenommen[0]["grund"])
        self.assertEqual("50,00", result.gutschriften[0]["rest"])
        self.assertIn("teilweise verrechnet", result.gutschriften[0]["status"])

    def test_credit_without_due_invoice_is_reported_not_used(self):
        items = posten(f"ER-1;Wagner;{STEINER};-100,00;20.12.2026;;\nGS-2;Wagner;;50,00;;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.assertEqual("0,00", result.gutschriften[0]["verrechnet"])
        self.assertIn("nicht verrechnet", result.gutschriften[0]["status"])


class Pain001Tests(Folder):
    def test_eval_case_file_has_the_control_sums_and_skips_the_question(self):
        for name in ("offene_posten.csv", "lieferantenstamm.csv"):
            shutil.copyfile(CASE / name, self.folder / name)
        result = zahlungen.tool({"offene_posten": str(self.folder / "offene_posten.csv"),
                                 "lieferantenstamm": str(self.folder / "lieferantenstamm.csv"),
                                 "stichtag": "30.11.2030", "ausfuehrung": "25.11.2030", **AUFTRAGGEBER},
                                jetzt=EVAL_JETZT)
        data = (self.folder / "zahlungsvorschlag.xml").read_bytes()
        self.assertEqual([], zahlungen.struktur_pruefen(data))
        root = ET.fromstring(data)  # nosec B314 - generated by the module under test
        self.assertEqual("4", root.findtext("p:CstmrCdtTrfInitn/p:GrpHdr/p:NbOfTxs", namespaces=NS))
        self.assertEqual("5363.62", root.findtext("p:CstmrCdtTrfInitn/p:GrpHdr/p:CtrlSum", namespaces=NS))
        amounts = [Decimal(e.text) for e in root.iterfind(".//p:InstdAmt", NS)]
        self.assertEqual(Decimal("5363.62"), sum(amounts))
        ids = [e.text for e in root.iterfind(".//p:EndToEndId", NS)]
        self.assertEqual(["ER-62", "ER-66", "ER-61", "ER-63"], ids)
        self.assertEqual(("88,88", "120,00", 1, 1), (result["summen"]["skonto"], result["summen"]["verrechnet"],
                                                    result["summen"]["nicht_aufgenommen"],
                                                    result["summen"]["forderungen_ignoriert"]))
        expected = (CASE / "beispiel_gut" / "zahlungsvorschlag.xml").read_bytes()
        self.assertEqual(expected.replace(bytes([13, 10]), bytes([10])), data)
        self.assertEqual((CASE / "beispiel_gut" / "zahlungsvorschlag.md").read_text(encoding="utf-8"),
                         (self.folder / "zahlungsvorschlag.md").read_text(encoding="utf-8"))

    def test_user_text_is_escaped_by_the_xml_writer(self):
        self.run_tool(f"ER-1;Müller & Söhne <GmbH> \"x\";{STEINER};-10,00;20.11.2026;;\n",
                      auftraggeber_name="Huber & Co <e.U.>")
        raw = (self.folder / "zahlungsvorschlag.xml").read_text(encoding="utf-8")
        self.assertIn("Müller &amp; Söhne &lt;GmbH&gt;", raw)
        self.assertIn("<Nm>Huber &amp; Co &lt;e.U.&gt;</Nm>", raw)
        root = ET.fromstring(raw.encode())  # nosec B314 - generated by the module under test
        self.assertEqual('Müller & Söhne <GmbH> "x"', root.findtext(".//p:Cdtr/p:Nm", namespaces=NS))

    def test_bics_and_long_names(self):
        self.run_tool(f"ER-1;{'Lang' * 30};{STEINER};-10,00;20.11.2026;;\n", stamm=f"{'Lang' * 30};{STEINER};BKAUATWW\n",
                      auftraggeber_bic="rlnwatwwxxx")
        root = ET.parse(self.folder / "zahlungsvorschlag.xml").getroot()  # nosec B314 - generated here
        self.assertEqual(70, len(root.findtext(".//p:Cdtr/p:Nm", namespaces=NS)))
        self.assertEqual("RLNWATWWXXX", root.findtext(".//p:DbtrAgt/p:FinInstnId/p:BICFI", namespaces=NS))
        self.assertEqual("BKAUATWW", root.findtext(".//p:CdtrAgt/p:FinInstnId/p:BICFI", namespaces=NS))

    def test_same_proposal_same_message_id(self):
        self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")
        first = (self.folder / "zahlungsvorschlag.xml").read_bytes()
        self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")
        self.assertEqual(first, (self.folder / "zahlungsvorschlag.xml").read_bytes())

    def test_older_file_is_removed_when_nothing_is_due(self):
        self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")
        result = self.run_tool(f"ER-1;A;{STEINER};-10,00;20.12.2026;;\n")
        self.assertFalse((self.folder / "zahlungsvorschlag.xml").exists())
        self.assertIn("Ältere zahlungsvorschlag.xml", result["warnungen"][-1])

    def test_nothing_due_writes_no_xml(self):
        result = self.run_tool(f"ER-1;A;{STEINER};-10,00;20.12.2026;;\n")
        self.assertIsNone(result["zahlungsvorschlag_xml"])
        self.assertFalse((self.folder / "zahlungsvorschlag.xml").exists())
        self.assertIn("nicht geschrieben", result["warnungen"][-1])
        self.assertIn("Kein Lieferantenstamm", result["warnungen"][0])
        self.assertIn("Nichts ist bezahlt", (self.folder / "zahlungsvorschlag.md").read_text(encoding="utf-8"))


class StrukturTests(unittest.TestCase):
    def setUp(self):
        items = posten(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\nER-2;B;{BERGER};-5,50;20.11.2026;;\n")
        result = zahlungen.auswaehlen(items, lauf(), None)
        self.xml = zahlungen.pain001(result.zahlungen, {"name": "Huber", "iban": "AT792011100012345678"}, lauf(),
                                     JETZT).decode()

    def test_generated_file_passes(self):
        self.assertEqual([], zahlungen.struktur_pruefen(self.xml.encode()))

    def test_wrong_control_sum_count_and_missing_fields_are_found(self):
        broken = (self.xml.replace("<CtrlSum>15.50</CtrlSum>", "<CtrlSum>15.00</CtrlSum>", 1)
                  .replace("<NbOfTxs>2</NbOfTxs>", "<NbOfTxs>3</NbOfTxs>")
                  .replace("<Cd>SEPA</Cd>", "<Cd>URGP</Cd>")
                  .replace("<EndToEndId>ER-2</EndToEndId>", "<EndToEndId>ER-1</EndToEndId>")
                  .replace('Ccy="EUR">5.50', 'Ccy="USD">5.50')
                  .replace("AT283200000077889900", "AT283200000077889901")
                  .replace("<Nm>Huber</Nm>", "<Nm></Nm>", 1))
        problems = zahlungen.struktur_pruefen(broken.encode())
        joined = " | ".join(problems)
        for expected in ("GrpHdr/CtrlSum 15.00", "GrpHdr/NbOfTxs 3", "PmtInf/NbOfTxs 3", "muss SEPA sein",
                         "EndToEndId ER-1 kommt doppelt", "positiv in EUR", "IBAN des Empfängers",
                         "Pflichtfeld GrpHdr/InitgPty/Nm"):
            self.assertIn(expected, joined)

    def test_hostile_or_foreign_documents(self):
        self.assertIn("DOCTYPE", zahlungen.struktur_pruefen(b'<!DOCTYPE x [<!ENTITY a "b">]><x/>')[0])
        self.assertIn("kein gültiges XML", zahlungen.struktur_pruefen(b"<x>")[0])
        self.assertIn("kein pain.001", zahlungen.struktur_pruefen(b"<x/>")[0])
        empty = f'<Document xmlns="{zahlungen.NS}"><CstmrCdtTrfInitn><PmtInf/></CstmrCdtTrfInitn></Document>'
        problems = zahlungen.struktur_pruefen(empty.encode())
        self.assertIn("PmtInf enthält keine Überweisung", problems)
        self.assertIn("Pflichtfeld PmtInf/DbtrAcct/Id/IBAN fehlt", problems)
        no_batch = f'<Document xmlns="{zahlungen.NS}"><CstmrCdtTrfInitn/></Document>'
        self.assertIn("Pflichtfeld PmtInf fehlt", zahlungen.struktur_pruefen(no_batch.encode()))
        bad_debtor = self.xml.replace("AT792011100012345678", "AT792011100012345679")
        self.assertIn("IBAN des Auftraggebers ist ungültig", zahlungen.struktur_pruefen(bad_debtor.encode()))


class ToolTests(Folder):
    def test_inputs_are_validated(self):
        rows = f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n"
        cases = {"stichtag": ({"stichtag": "31.02.2026"}, "stichtag"),
                 "iban": ({"auftraggeber_iban": "AT00"}, "auftraggeber_iban ist ungültig"),
                 "bic": ({"auftraggeber_bic": "BANK"}, "auftraggeber_bic"),
                 "bic_type": ({"auftraggeber_bic": 12345678}, "auftraggeber_bic"),
                 "skonto": ({"skonto_nutzen": "ja"}, "skonto_nutzen"),
                 "name": ({"auftraggeber_name": " "}, "auftraggeber_name")}
        for label, (extra, message) in cases.items():
            with self.subTest(label), self.assertRaisesRegex(Fehler, message):
                self.run_tool(rows, **extra)

    def test_execution_date_defaults_to_the_cut_off_date(self):
        arguments = {"offene_posten": self.write("offene_posten.csv", HEADER + f"ER-1;A;{STEINER};-1,00;30.11.2026;;\n"),
                     "stichtag": "30.11.2026", **AUFTRAGGEBER}
        self.assertEqual("30.11.2026", zahlungen.tool(arguments, jetzt=JETZT)["ausfuehrung"])

    def test_link_as_target_is_refused(self):
        with mock.patch.object(Path, "is_symlink", lambda path: not path.is_dir()), self.assertRaisesRegex(Fehler, "ist ein Link"):
            self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")

    def test_master_file_must_be_csv(self):
        with self.assertRaisesRegex(Fehler, "Keine CSV-Datei"):
            self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n", lieferantenstamm=str(self.folder / "fehlt.csv"))

    def test_structure_failure_is_never_written(self):
        with mock.patch.object(zahlungen, "struktur_pruefen", return_value=["kaputt"]), \
                self.assertRaisesRegex(Fehler, "Strukturprüfung"):
            self.run_tool(f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")
        self.assertFalse((self.folder / "zahlungsvorschlag.xml").exists())

    def test_tool_is_served_by_the_bmd_server_and_stays_in_the_root(self):
        self.enterContext(mock.patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder)}))
        path = self.write("offene_posten.csv", HEADER + f"ER-1;A;{STEINER};-10,00;20.11.2026;;\n")
        arguments = {"offene_posten": path, "stichtag": "30.11.2026", **AUFTRAGGEBER}
        result = mcp.call_tool(mcp.server("bmd"), "zahlungsvorschlag", arguments)
        self.assertFalse(result["isError"], result)
        self.assertEqual("10,00", result["structuredContent"]["summen"]["summe"])
        with mock.patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder / "anderswo")}):
            result = mcp.call_tool(mcp.server("bmd"), "zahlungsvorschlag", arguments)
        self.assertTrue(result["isError"])
        self.assertIn("außerhalb", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
