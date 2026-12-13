"""SOAP wire checks against synthetic FinanzOnline replies only."""
import json
import os
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from agentkit.risiko import uid

ENV = {"AGENTKIT_FON_AKTIV": "1", "AGENTKIT_FON_TID": "DUMMY0001",
       "AGENTKIT_FON_BENID": "USER1234", "AGENTKIT_FON_PIN": "X<&123",
       "AGENTKIT_FON_HERSTELLERID": "TESTCODE0001", "AGENTKIT_FON_UID": "ATU00000006"}
NUMBER = "ATU00000015"
NAME = "Test & Übung GmbH"
SESSION = "Session00001"


def reply(method, rc="0", extra="", status=200):
    ns = "uidAbfrage" if method == "uidAbfrageService" else "session"
    xml = (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
           f'<{method}Response xmlns="https://finanzonline.bmf.gv.at/fon/ws/{ns}">'
           f'<rc>{rc}</rc>{extra}</{method}Response></s:Body></s:Envelope>')
    result = Mock(status=status)
    result.read.return_value = xml.encode()
    return result


def login():
    return reply("login", extra=f"<id>{SESSION}</id>")


class UIDTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.https = self.enterContext(patch.object(uid, "HTTPSConnection"))
        self.conn = self.https.return_value

    def check(self, expected, uid_code=NUMBER, name=NAME):
        result = uid.pruefen(uid_code, name)
        self.assertEqual(expected, result["status"])
        self.assertEqual({"quelle", "grund", "status", "abgerufen_am"}, set(result))
        for value in (NUMBER, "Test", "Privat", SESSION, *list(ENV.values())[1:]):
            self.assertNotIn(value, json.dumps(result, ensure_ascii=False))
        return result

    def test_requires_consent_configuration_and_valid_domestic_uid(self):
        for key in ENV:
            with patch.dict(os.environ, {key: ""}):
                self.check("nicht_verfuegbar")
        for number in ("DE123456789", "ATU00000016", None, "ATU0000001", "ATU00000015\n"):
            self.check("unklar", number)
        self.check("unklar", name="  ")
        self.https.assert_not_called()

    def test_qualified_request_login_and_logout_without_sending_name(self):
        self.conn.getresponse.side_effect = [
            login(), reply("uidAbfrageService", extra="<name> TEST &amp; Übung   GmbH </name>"
                           "<adrz1>Privat</adrz1>"), reply("logout")]
        self.assertTrue(self.check("bestaetigt")["abgerufen_am"].endswith("+00:00"))
        self.assertEqual(3, self.conn.close.call_count)
        for call in self.https.call_args_list:
            self.assertEqual(("finanzonline.bmf.gv.at",), call.args)
            self.assertEqual(8, call.kwargs["timeout"])
        expected = [("login", ["tid", "benid", "pin", "herstellerid"]),
                    ("uidAbfrage", ["tid", "benid", "id", "uid_tn", "uid", "stufe"]),
                    ("logout", ["tid", "benid", "id"])]
        for request, (action, keys) in zip(self.conn.request.call_args_list, expected, strict=True):
            query = action == "uidAbfrage"
            path = "/fonuid/ws/uidAbfrage/" if query else "/fonws/ws/session"
            self.assertEqual(("POST", path), request.args)
            self.assertEqual(f'"{action}"', request.kwargs["headers"]["SOAPAction"])
            xml = request.kwargs["body"]
            self.assertNotIn(b"GmbH", xml)
            envelope = ET.fromstring(xml)
            payload = envelope.find("{http://schemas.xmlsoap.org/soap/envelope/}Body")[0]
            prefix = "{https://finanzonline.bmf.gv.at/fon/ws/" + ("uidAbfrage" if query else "session") + "}"
            self.assertEqual(prefix + ("uidAbfrageService" if query else action) + "Request", payload.tag)
            self.assertEqual([prefix + key for key in keys], [node.tag for node in payload])
            if action == "login":
                self.assertEqual(ENV["AGENTKIT_FON_PIN"], payload[2].text)
            else:
                self.assertEqual(SESSION, payload[2].text)
            if query:
                self.assertEqual([ENV["AGENTKIT_FON_UID"], NUMBER, "2"], [item.text for item in payload[3:]])

    def test_only_one_specific_code_means_invalid(self):
        for rc, extra, status in [("1", "", "ungueltig"), ("0", "<name>Privat AG</name>", "abweichung"),
                                  ("0", "", "unklar"), ("4", "", "unklar"), ("103", "", "unklar"),
                                  ("1513", "<msg>Privat</msg>", "unklar"), ("-1", "", "unklar")]:
            with self.subTest(rc=rc):
                self.conn.getresponse.side_effect = [login(), reply("uidAbfrageService", rc, extra), reply("logout")]
                self.check(status)

    def test_fault_duplicate_and_bad_xml_still_logout(self):
        for raw in (b"<", b"<!DOCTYPE x><x/>", b"\x00", b"a"*65537):
            bad = Mock(status=200)
            bad.read.return_value = raw
            self.conn.getresponse.side_effect = [login(), bad, reply("logout")]
            self.check("unklar")
            self.assertEqual('"logout"', self.conn.request.call_args.kwargs["headers"]["SOAPAction"])
        for bad in (reply("login"), reply("uidAbfrageService", extra="<rc>1</rc>")):
            self.conn.getresponse.side_effect = [login(), bad, reply("logout")]
            self.check("unklar")

    def test_no_retry_or_redirect_and_no_credentials_in_errors(self):
        for bad in (reply("login", "1"), reply("login"), reply("login", status=302), TimeoutError(SESSION)):
            self.conn.reset_mock()
            self.conn.getresponse.side_effect = [bad]
            self.check("nicht_verfuegbar")
            self.conn.request.assert_called_once()
        self.conn.getresponse.side_effect = [login(), TimeoutError(SESSION), reply("logout")]
        self.check("nicht_verfuegbar")
        self.assertEqual('"logout"', self.conn.request.call_args.kwargs["headers"]["SOAPAction"])
        self.conn.getresponse.side_effect = [login(), reply("uidAbfrageService", "1"), reply("logout", "-1")]
        self.check("nicht_verfuegbar")
