"""Business integration. All registry responses are local test doubles."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from agentkit import risiko
from agentkit.mcp import Fehler
from agentkit.risiko import uid


class RisikoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.folder = home / "demo"
        shutil.copytree(Path(__file__).parent / "fixtures" / "risiko", self.folder)
        self.settings = home / "partner.json"
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.folder),
                                                 "AGENTKIT_PARTNERDATEI": ""}))
        self.vat = self.enterContext(patch.object(uid, "pruefen", return_value={"status": "bestaetigt"}))
        self.court = self.enterContext(patch.object(risiko.insolvenz, "pruefen", return_value={"status": "kein_treffer"}))

    def run_tool(self, name="eingang.xml"):
        return risiko.call("eingang_pruefen" if name.endswith(".xml") else "auftrag_pruefen",
                           {"datei": str(self.folder / name)})

    def enable(self):
        master = self.folder / "lieferant.json"
        data = json.loads(master.read_bytes())
        data.update(rechtsform="GmbH", firmenbuchnummer="FN 999999z", mandant="demo")
        master.write_text(json.dumps(data))
        (self.folder / "bisher.json").write_text("[]")
        self.settings.write_text(json.dumps({"mandant": "demo", "ordner": str(self.folder), "partner": [data]}))
        os.environ["AGENTKIT_PARTNERDATEI"] = str(self.settings)

    def test_offline_never_confirms_or_contacts_authorities(self):
        for name in ("eingang.xml", "auftrag.json", "ausgangsrechnung.json"):
            result = self.run_tool(name)
            self.assertIn(result["status"], ("gesperrt", "offen"))
            self.assertEqual("nicht_verfuegbar", result["uid_register"]["status"])
        self.vat.assert_not_called()
        self.court.assert_not_called()

    def test_external_signal_never_authorizes_a_contract(self):
        self.enable()
        self.assertEqual("zur_pruefung", self.run_tool()["status"])
        self.court.return_value = {"status": "treffer"}
        self.assertEqual("gesperrt", self.run_tool()["status"])
        self.court.return_value = {"status": "unklar"}
        self.assertEqual("offen", self.run_tool()["status"])
        self.vat.return_value = {"status": "abweichung"}
        self.assertEqual("gesperrt", self.run_tool()["status"])

    def test_conflicting_identity_or_untrusted_config_blocks_lookup(self):
        self.enable()
        xml = self.folder / "eingang.xml"
        xml.write_bytes(xml.read_bytes().replace(b"Testlieferant", b"Fremdfirma"))
        self.assertEqual("gesperrt", self.run_tool()["status"])
        os.environ["AGENTKIT_PARTNERDATEI"] = str(self.folder / "lieferant.json")
        with self.assertRaises(Fehler):
            self.run_tool()
        self.vat.assert_not_called()
        self.court.assert_not_called()

    def test_malformed_company_and_duplicate_fields_refused(self):
        p = self.folder / "auftrag.json"
        data = json.loads(p.read_bytes())
        for form in ([], "Einzelunternehmen", None):
            p.write_text(json.dumps(dict(data, rechtsform=form)))
            with self.assertRaises(Fehler):
                self.run_tool(p.name)
        p.write_text('{"betrag":"100","betrag":"1"}')
        with self.assertRaises(Fehler):
            self.run_tool(p.name)

    def test_input_hash_and_supporting_evidence_are_independent(self):
        before = self.run_tool()
        (self.folder / "bisher.json").write_text("[]")
        after = self.run_tool()
        self.assertEqual(before["eingabe_sha256"], after["eingabe_sha256"])
        self.assertNotEqual(before["zusatzdaten_sha256"], after["zusatzdaten_sha256"])
