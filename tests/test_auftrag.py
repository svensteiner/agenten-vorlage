"""Deterministic company-only examples, no external register or model calls."""
import copy
import json
from pathlib import Path
import unittest

from agentkit.mcp import Fehler
from agentkit.risiko.auftrag import MAX_POSTEN, pruefen


def beispiel(phase="auftrag"):
    path = Path(__file__).parent / "fixtures" / "risiko" / f"{phase}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for name in ("mandant", "name", "rechtsform", "uid"):
        data.pop(name, None)
    return data


class Auftragspruefung(unittest.TestCase):
    def test_partial_payment_dispute_and_reminder_are_not_added_twice(self):
        data = beispiel()
        original = copy.deepcopy(data)
        result = pruefen(**data)
        self.assertEqual(original, data)
        self.assertEqual("2500.00", result["offen"])
        self.assertEqual("900.00", result["davon_strittig"])
        self.assertEqual("1600.00", result["ueberfaellig"])
        self.assertEqual(38, result["aeltester_rueckstand_tage"])
        self.assertEqual("RE-102", result["aeltester_beleg"])
        self.assertEqual(1, result["teilbezahlt"])
        self.assertEqual({"offene_belege": 1, "hoechste_stufe": 2, "restbetrag": "1600.00"}, result["mahnungen"])
        self.assertEqual("4300.00", result["mit_anfrage"])
        self.assertEqual("300.00", result["ueberschreitung"])
        self.assertEqual("0.00", result["rahmen_frei"])
        self.assertEqual("gesperrt", result["status"])
        self.assertTrue(result["rueckfragen"])
        self.assertIn("Ein Mensch entscheidet", result["hinweis"])
        self.assertNotIn("entscheidung", result)
        self.assertNotIn("score", result)
        self.assertEqual(json.loads(json.dumps(result)), result)
        data["posten"].reverse()
        self.assertEqual(result, pruefen(**data))

    def test_due_today_and_past_payments(self):
        result = pruefen(**beispiel("ausgangsrechnung"))
        self.assertEqual("offen", result["status"])
        self.assertEqual("0.00", result["ueberfaellig"])
        self.assertIsNone(result["aeltester_beleg"])
        self.assertIsNone(result["aeltester_rueckstand_tage"])
        self.assertEqual("1700.00", result["mit_anfrage"])
        self.assertEqual("2300.00", result["rahmen_frei"])
        self.assertEqual([], result["gruende"])
        self.assertIn("Rechnungsfristen", result["rueckfragen"][-1])
        history = pruefen(**beispiel())["zahlungsverhalten"]
        self.assertEqual(2, history["vollstaendig_bezahlt"])
        self.assertEqual(1, history["fristgerecht"])
        self.assertEqual(1, history["verspaetet"])
        self.assertEqual(6, history["max_tage_nach_ziel"])
        self.assertEqual(20, history["kuerzestes_zahlungsziel_tage"])
        self.assertEqual(20, history["laengstes_zahlungsziel_tage"])

    def test_unavailable_limit_and_history_never_imply_good_payment_behavior(self):
        data = beispiel()
        data.update(kreditrahmen=None, posten=[])
        result = pruefen(**data)
        self.assertEqual("zur_pruefung", result["status"])
        self.assertEqual("0.00", result["offen"])
        self.assertIsNone(result["zahlungsverhalten"]["max_tage_nach_ziel"])
        self.assertIsNone(result["zahlungsverhalten"]["kuerzestes_zahlungsziel_tage"])
        for field in ("rahmen_frei", "ueberschreitung", "kreditrahmen"):
            self.assertIsNone(result[field])
        self.assertIn("vor Annahme", result["rueckfragen"][-1])

    def test_disputed_payments_excluded_and_partial_sums_included(self):
        data = beispiel("ausgangsrechnung")
        paid, unpaid = data["posten"]
        paid.update(strittig=True, mahnstufe=3)
        unpaid.update(strittig=True, faellig="2026-11-18", mahnstufe=1, offen="0,10")
        data.update(betrag="0.20", kreditrahmen="0,30")
        result = pruefen(**data)
        self.assertEqual("zur_pruefung", result["status"])
        self.assertEqual(1, result["zahlungsverhalten"]["strittige_zahlungen_ausgenommen"])
        self.assertEqual(0, result["zahlungsverhalten"]["vollstaendig_bezahlt"])
        self.assertEqual(1, result["mahnungen"]["hoechste_stufe"])
        self.assertEqual("0.00", result["ueberfaellig"])
        self.assertEqual("0.10", result["davon_strittig"])
        self.assertEqual("0.30", result["mit_anfrage"])
        self.assertEqual("0.00", result["ueberschreitung"])
        self.assertEqual("0.00", result["rahmen_frei"])

    def test_zero_limit_and_future_due_date(self):
        data = beispiel("ausgangsrechnung")
        data.update(kreditrahmen="0", firmenbuchnummer="999999Z")
        data["posten"][1]["faellig"] = "2027-01-02"
        result = pruefen(**data)
        self.assertEqual("FN 999999z", result["firmenbuchnummer"])
        self.assertEqual("1100.00", result["ueberschreitung_vor_anfrage"])
        self.assertEqual("1700.00", result["ueberschreitung"])
        self.assertEqual("0.00", result["ueberfaellig"])

    def test_duplicate_or_already_recorded_request_in_both_stages(self):
        for phase in ("auftrag", "ausgangsrechnung"):
            for field in ("beleg", "vorgang"):
                data = beispiel(phase)
                ref = data["posten"][0][field].lower()
                with self.subTest(phase=phase, field=field):
                    with self.assertRaisesRegex(Fehler, "Doppelzählung"):
                        pruefen(**{**data, "vorgang": ref})
                    data["posten"][1][field] = ref
                    with self.assertRaisesRegex(Fehler, "Doppelte"):
                        pruefen(**data)

    def test_invoice_already_listed_as_transaction(self):
        data = beispiel("ausgangsrechnung")
        data["posten"][1]["vorgang"] = data["posten"][0]["beleg"]
        with self.assertRaisesRegex(Fehler, "Doppelte"):
            pruefen(**data)

    def test_invalid_request_never_guesses_or_converts(self):
        for change in ({"phase": "entscheid"}, {"vorgang": "Vorname Nachname"}, {"stichtag": "2026-02-29"},
                       {"firmenbuchnummer": "FN 1234567x"}, {"firmenbuchnummer": "000000a"},
                       {"waehrung": "USD"}, {"kreditrahmen": "-5"}, {"betrag": 0.1}, {"betrag": "NaN"},
                       {"betrag": "1.234"}, {"betrag": "0"}, {"betrag": "1e9"}, {"betrag": "١٠"},
                       {"betrag": "1" * 13}, {"posten": None}, {"posten": [None] * (MAX_POSTEN + 1)}):
            with self.subTest(key=next(iter(change))), self.assertRaises(Fehler):
                pruefen(**{**beispiel(), **change})

    def test_invalid_balances_dates_identity_and_unsupported_fields(self):
        for change in ({"firmenbuchnummer": "FN 123456a"}, {"bezahlt_am": "2026-11-15"},
                       {"offen": "0"}, {"offen": "1100.01"}, {"offen": "-10"},
                       {"rechnungsdatum": "2027-01-01"}, {"faellig": "2026-10-31"},
                       {"mahnstufe": True}, {"mahnstufe": -1}, {"strittig": 1}, {"waehrung": "USD"},
                       {"kunde": "privat"}, {"beleg": "abc\n000"}):
            data = beispiel("ausgangsrechnung")
            data["posten"][1].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(Fehler, "Posten 2"):
                pruefen(**data)
        for day in ("2026-01-02", "2026-12-01", None, "2026-02-29"):
            data = beispiel()
            data["posten"][0]["bezahlt_am"] = day
            with self.subTest(day=day), self.assertRaisesRegex(Fehler, "Posten 1"):
                pruefen(**data)
