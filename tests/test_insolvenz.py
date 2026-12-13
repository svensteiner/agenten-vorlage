"""Synthetic IWG responses only. Every network connection is replaced."""
from datetime import date, timedelta
import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from agentkit.risiko import insolvenz


FN = "FN 999999z"
UID = "AB12" * 8
ENTRY = {"@unid": UID, "@form": "Edikt", "@href": "https://example.invalid/ignore"}
DOC = {"@unid": UID, "Schuldner_Akt_FBNr": "999999 Z", "Schuldner_Akt_Name": "Testfirma"}


def response(data, span=None, *, status=200, mime="application/json; charset=utf-8"):
    reply = Mock(status=status)
    reply.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    reply.getheader.side_effect = {"Content-Type": mime, "Content-Range": span}.get
    return reply


class InsolvenzTests(unittest.TestCase):
    def setUp(self):
        self.today = date.today()
        self.http = self.enterContext(patch.object(insolvenz, "HTTPSConnection"))
        self.conn = self.http.return_value
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_IWG_AKTIV": "1", "AGENTKIT_IWG_USER": "testuser",
                                                  "AGENTKIT_IWG_PASSWORD": "fake-secret"}, clear=True))

    def test_requires_explicit_activation_and_both_credentials(self):
        for name in ("AGENTKIT_IWG_USER", "AGENTKIT_IWG_PASSWORD", "AGENTKIT_IWG_AKTIV"):
            with patch.dict(os.environ, {name: ""}):
                result = insolvenz.pruefen(FN, self.today)
                self.assertEqual("nicht_verfuegbar", result["status"])
                self.assertIsNone(result["stand"])
                self.assertIsNone(result["abgerufen_am"])
        self.http.assert_not_called()

    def test_unknown_company_and_inapplicable_dates_stay_offline(self):
        for number in ("", None, "Firma GmbH", "999999", "1234567z", "FN 0z", "999999z OR X", "123ß"):
            self.assertEqual("unklar", insolvenz.pruefen(number, self.today)["status"])
        for day in ("2026-02-31", None, self.today + timedelta(days=1), self.today - timedelta(days=1)):
            self.assertEqual("unklar", insolvenz.pruefen(FN, day)["status"])
        self.http.assert_not_called()

    def test_uses_fixed_endpoint_and_only_returns_findings(self):
        self.conn.getresponse.side_effect = [response([ENTRY], "items 0-0/1"), response(DOC)]
        result = insolvenz.pruefen(FN, self.today.isoformat())
        self.assertEqual("treffer", result["status"])
        self.assertEqual(self.today.isoformat(), result["stand"])
        self.assertTrue(result["abgerufen_am"].endswith("+00:00"))
        for private in (UID, "999999", "Testfirma", "testuser", "fake-secret"):
            self.assertNotIn(private, json.dumps(result))
        self.assertEqual(2, self.http.call_count)
        for call in self.http.call_args_list:
            self.assertEqual(("iwg.justiz.gv.at",), call.args)
            self.assertEqual(5, call.kwargs["timeout"])
        first, second = self.conn.request.call_args_list
        self.assertEqual("GET", first.args[0])
        url = urlsplit(first.args[1])
        self.assertTrue(url.path.endswith("/collections/name/All"))
        self.assertIn('[Schuldner_Akt_FBNr]="999999z"', parse_qs(url.query)["search"][0])
        self.assertNotIn("fake-secret", url.query)
        self.assertTrue(second.args[1].endswith("/documents/unid/" + UID))
        self.assertEqual(2, self.conn.close.call_count)

    def test_only_complete_empty_list_means_no_hit(self):
        self.conn.getresponse.return_value = response([], "items */0")
        self.assertEqual("kein_treffer", insolvenz.pruefen(FN, self.today)["status"])

    def test_incomplete_or_ambiguous_never_means_clear(self):
        for reply in [response([]), response([], "items 0-0/1"), response([ENTRY], "items 0-0/3"),
                      response([], "items */0", mime="text/html"), response({}, "items */0"),
                      response(b"["), response(b"x" * (insolvenz._LIMIT + 1)),
                      response([{"@unid": "bad"}], "items 0-0/1"),
                      response(b'[{"@unid":"a","@unid":"b"}]', "items 0-0/1")]:
            self.conn.getresponse.return_value = reply
            self.assertEqual("unklar", insolvenz.pruefen(FN, self.today)["status"])
        for other in ({"Schuldner_Akt_Name": "Testfirma"}, {**DOC, "@unid": "0"*32},
                      {**DOC, "Schuldner_Akt_FBNr": "999999y"}, {**DOC, "Schuldner_Akt_FBNr": None}):
            self.conn.getresponse.side_effect = [response([ENTRY], "items 0-0/1"), response(other)]
            self.assertEqual("unklar", insolvenz.pruefen(FN, self.today)["status"])

    def test_auth_failure_redirect_or_timeout_never_leak_details(self):
        self.conn.getresponse.side_effect = [response([], status=code) for code in (301, 401, 403, 429, 500)]
        for _ in range(5):
            self.assertEqual("nicht_verfuegbar", insolvenz.pruefen(FN, self.today)["status"])
        self.assertEqual(5, self.http.call_count)
        self.conn.getresponse.side_effect = TimeoutError("fake-secret")
        result = insolvenz.pruefen(FN, self.today)
        self.assertEqual("nicht_verfuegbar", result["status"])
        self.assertNotIn("fake-secret", json.dumps(result))
