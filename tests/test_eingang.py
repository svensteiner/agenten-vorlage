"""Synthetic domestic invoices. No model, directory query or payment provider."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from agentkit import erechnung
from agentkit.risiko import eingang

FIXTURES = Path(__file__).parent / "fixtures" / "risiko"


class EingangTests(unittest.TestCase):
    def setUp(self):
        self.invoice = erechnung.lesen({"datei": str((FIXTURES / "eingang.xml").resolve())})
        self.master = json.loads((FIXTURES / "lieferant.json").read_text(encoding="utf-8"))

    def check(self, history=()):
        return eingang.pruefen(self.invoice, self.master, history)

    def test_domestic_xml_is_for_human_review_only(self):
        self.assertTrue(self.invoice["alles_ok"])
        self.assertEqual(len(self.invoice["positionen"]), 2)
        self.master.update(firmenbuchnummer="Nur Stammdaten")
        self.master["iban"] = "AT88 0000 0000 0000 0001"
        self.master["name"] = " TESTLIEFERANT   Büromöbel GmbH "
        before = deepcopy((self.invoice, self.master))
        result = self.check()
        self.assertEqual(result["status"], "zur_pruefung", result)
        self.assertFalse(result["offen"] or result["sperren"])
        self.assertEqual(before, (self.invoice, self.master))
        self.assertEqual(result, self.check())

    def test_identity_and_bank_changes_do_not_disclose_values(self):
        self.invoice["lieferant"].update(iban="AT610000000000000002", name="Fremdfirma", uid="ATU00000024")
        self.invoice["kunde"]["name"] = "Falscher Mandant"
        result = self.check()
        self.assertTrue({"iban_abweichend", "name_abweichend", "uid_abweichend",
                         "kunde_name_abweichend"}.issubset(result["sperren"]))
        for text in ("ATU000", "Fremdfirma", "AT61", "AT88", "Falscher Mandant", "TEST-2026-0042"):
            self.assertNotIn(text, json.dumps(result))

    def test_checksums_and_incomplete_master(self):
        self.invoice["lieferant"].update(iban="AT890000000000000001", uid="ATU00000007")
        self.assertIn("iban_ungueltig", self.check()["sperren"])
        self.assertIn("uid_ungueltig", self.check()["sperren"])
        self.master = None
        self.assertIn("stamm_fehlt", self.check()["offen"])

    def test_duplicate_lookup_uses_tenant_supplier_and_number(self):
        old = deepcopy(self.invoice)
        old["rechnungsnummer"] = " test-2026-0042 "
        self.assertIn("dublette", self.check([old])["sperren"])
        old["summen"]["brutto"] = "701"
        self.assertIn("nummer_wiederverwendet", self.check([old])["sperren"])
        old["kunde"]["uid"] = "ATU00000024"
        self.assertNotIn("nummer_wiederverwendet", self.check([old])["sperren"])
        old = deepcopy(self.invoice)
        old["rechnungsnummer"] = "ANDERE"
        self.assertIn("dublette_moeglich", self.check([old])["offen"])
        self.assertIn("bestand_unbekannt", self.check(None)["offen"])

    def test_amount_mismatches_are_detected_without_trusting_cached_reader_flags(self):
        for field in ("positionen", "netto", "brutto", "zahlbetrag", "ust_gesamt"):
            with self.subTest(field=field):
                before = self.invoice["summen"][field]
                self.invoice["summen"][field] = "333.00"
                self.assertEqual("gesperrt", self.check()["status"])
                self.invoice["summen"][field] = before
        for bad in ("NaN", "1e9999", "1.023", False, 2.4, []):
            self.invoice["positionen"][1]["netto"] = bad
            self.assertEqual("gesperrt", self.check()["status"])

    def test_amounts_by_vat_rate_need_to_match_the_actual_lines(self):
        second = self.invoice["positionen"][1]
        second["ust_satz"] = "10"
        totals = self.invoice["summen"]
        totals["ust"] = [dict(satz="20", basis="300.00", betrag="60.00", kategorie="S"),
                         dict(satz="10", basis="200.00", betrag="20.00", kategorie="S")]
        totals.update(brutto="580.00", zahlbetrag="580.00")
        self.assertFalse(self.check()["sperren"])
        self.assertIn("ermaessigung", self.check()["offen"])
        second["ust_satz"] = "20"
        self.assertIn("steuerbasis", self.check()["sperren"])

    def test_recipient_uid_threshold_and_small_invoice(self):
        self.invoice["kunde"]["uid"] = None
        for gross, base, vat in (("10000", "8333.33", "1666.67"), ("10000.01", "8333.34", "1666.67"),
                                 ("400", "333.33", "66.67")):
            totals = self.invoice["summen"]
            self.invoice["positionen"] = [dict(self.invoice["positionen"][0], netto=base)]
            totals.update(positionen=base, netto=base, brutto=gross, zahlbetrag=gross)
            totals["ust"][0].update(basis=base, betrag=vat)
            result = self.check()
            self.assertEqual("kunde_uid_fehlt" in result["sperren"], gross == "10000.01")
            self.assertEqual("kleinbetrag" in result["offen"], gross == "400")

    def test_no_silent_fallback_for_exceptions_or_incomplete_data(self):
        for key, value in (("rechnungsart", "Gutschrift"), ("waehrung", "CHF"), ("datum", "31.02.2026"),
                           ("leistungsdatum", None), ("rechnungsnummer", ""), ("positionen", [])):
            with self.subTest(field=key):
                altered = {**self.invoice, key: value}
                self.assertNotEqual("zur_pruefung", eingang.pruefen(altered, self.master)["status"])
        self.invoice["summen"]["ust"][0]["kategorie"] = "AE"
        self.assertIn("steuerfall", self.check()["offen"])
        self.assertNotEqual("zur_pruefung", eingang.pruefen({})["status"])

    def test_food_rate_depends_on_service_date_and_always_needs_classification(self):
        for line in self.invoice["positionen"]:
            line["ust_satz"] = "4.90"
        sums = self.invoice["summen"]
        sums.update(brutto="524.50", zahlbetrag="524.50")
        sums["ust"][0].update(satz="4.9", betrag="24.50")
        for day in ("30.06.2026", "01.07.2026"):
            self.invoice["leistungsdatum"] = day
            result = self.check()
            self.assertEqual("offen", result["status"])
            self.assertIn("ermaessigung", result["offen"])
            self.assertEqual("steuersatz_datum" in result["offen"], day == "30.06.2026")

    def test_vat_rounding_is_distinct_from_a_large_arithmetic_error(self):
        sums = self.invoice["summen"]
        for tax, total, status in (("100.01", "600.01", "offen"), ("101.00", "601.00", "gesperrt")):
            sums["ust"][0]["betrag"] = tax
            sums.update(brutto=total, zahlbetrag=total)
            self.assertEqual(status, self.check()["status"])

    def test_manual_review_of_special_cases(self):
        for key in ("zuschlaege", "abschlaege", "vorauszahlung", "rundung", "nach_steuer"):
            self.invoice["summen"][key] = "1.00"
            self.assertIn("anpassung", self.check()["offen"])
            self.invoice["summen"][key] = None
        self.invoice["leistungsdatum"] = "14.10.2026 bis 01.10.2026"
        self.assertIn("datum", self.check()["offen"])
        self.invoice["leistungsdatum"] = "01.10.2026 bis 14.10.2026"
        self.invoice["faelligkeit"] = "01.10.2026"
        self.assertIn("zeitfolge", self.check()["offen"])
        self.invoice["lieferant"]["iban"] = None
        self.assertIn("iban_fehlt", self.check()["offen"])
        self.invoice["kunde"]["uid"] = "DE123456789"
        self.assertIn("kunde_ausland", self.check()["offen"])
        self.invoice["lieferant"]["anschrift"] = "AT"
        self.assertIn("inland", self.check()["offen"])

    def test_external_checks_and_incomplete_data_are_not_passes(self):
        self.invoice["alles_ok"] = False
        self.assertIn("lesepruefung", self.check()["offen"])
        self.invoice["positionen"][0]["menge"] = "0"
        self.assertIn("position", self.check()["offen"])
        self.master.pop("uid")
        self.assertIn("stamm_luecke", self.check()["offen"])
        self.assertIn("datenformat", self.check({})["sperren"])
        other = deepcopy(self.invoice)
        other["rechnungsnummer"] = ""
        self.assertIn("bestand_luecke", self.check([other])["offen"])
