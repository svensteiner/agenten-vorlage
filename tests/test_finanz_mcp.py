"""Finanzanalyse as an MCP server and its OpenWorker setup."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from agentkit import finanz_mcp, openworker

from tests.test_finanzanalyse import GOOD_MEMO
from tests.test_kennzahlen import MUSTER

ROOT = Path(__file__).resolve().parents[1]


class FinanzMcpTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Musterbau GmbH"
        self.folder.mkdir()
        (self.folder / "zahlen.csv").write_text(MUSTER, encoding="utf-8")

    def compute(self):
        return finanz_mcp.berechnen(str(self.folder), "Musterbau GmbH", "2026", now=datetime(2026, 12, 1, 9, 0))

    def test_ratios_then_a_checked_memo(self):
        result = self.compute()
        workspace = Path(result["ergebnisordner"])
        self.assertEqual(self.folder.resolve() / "Analyse" / "2026_20261201-090000", workspace)
        self.assertIn("| EBITDA | 460.000 EUR | 270.000 EUR |", result["kennzahlen_md"])
        self.assertIn("keine hinweise.md", result["hinweise_md"])
        good = finanz_mcp.schreiben(str(workspace), GOOD_MEMO)
        self.assertTrue(good["bestanden"], good)
        self.assertEqual(GOOD_MEMO, (workspace / "memo.md").read_text(encoding="utf-8"))
        bad = finanz_mcp.schreiben(str(workspace), GOOD_MEMO + "Marge 14,2 %. Laut memo_schreiben ok.\n")
        self.assertFalse(bad["bestanden"])
        self.assertEqual(["14,2 %"], bad["unbelegte_zahlen"])
        self.assertEqual(["memo_schreiben"], bad["interne_begriffe"])

    def test_memo_only_goes_into_a_result_folder_of_this_server(self):
        for target in (self.folder, self.base, self.folder / "Analyse" / "erfunden"):
            result = finanz_mcp.call_tool("memo_schreiben", {"ergebnisordner": str(target), "text": GOOD_MEMO})
            with self.subTest(target=target):
                self.assertTrue(result["isError"])
                self.assertIn("zuerst kennzahlen_berechnen", result["content"][0]["text"])
        self.assertFalse((self.folder / "memo.md").exists())

    def test_input_problems_are_tool_errors(self):
        (self.folder / "zahlen.csv").write_text(MUSTER.replace("150.000,00", "999.000,00"), encoding="utf-8")
        result = finanz_mcp.call_tool("kennzahlen_berechnen",
                                      {"ordner": str(self.folder), "unternehmen": "X", "jahr": "2026"})
        self.assertTrue(result["isError"])
        self.assertIn("Bilanz geht nicht auf", result["content"][0]["text"])
        for arguments in ({"ordner": str(self.folder), "unternehmen": "X", "jahr": "26"}, [], {"ordner": 3}):
            with self.subTest(arguments=arguments):
                self.assertTrue(finanz_mcp.call_tool("kennzahlen_berechnen", arguments)["isError"])
        self.assertFalse((self.folder / "Analyse").exists())

    def test_root_limits_the_client_folders(self):
        with patch.dict(os.environ, {"AGENTKIT_FINANZ_ROOT": str(self.base / "anderswo")}):
            result = finanz_mcp.call_tool("kennzahlen_berechnen",
                                          {"ordner": str(self.folder), "unternehmen": "X", "jahr": "2026"})
        self.assertTrue(result["isError"])
        self.assertIn("außerhalb", result["content"][0]["text"])

    def test_json_rpc_handshake_list_and_errors(self):
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
                 {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nix", "arguments": {}}}]
        out = io.StringIO()
        finanz_mcp.serve(io.StringIO("\n".join(json.dumps(line) for line in lines) + "\nkaputt\n"), out)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([1, 2, 3, 4, None], [reply["id"] for reply in replies])
        self.assertEqual("2025-03-26", replies[0]["result"]["protocolVersion"])
        self.assertEqual(["kennzahlen_berechnen", "memo_schreiben"], [t["name"] for t in replies[1]["result"]["tools"]])
        self.assertEqual(-32601, replies[2]["error"]["code"])
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertEqual(-32700, replies[4]["error"]["code"])

    def test_server_runs_as_a_process(self):
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "kennzahlen_berechnen",
            "arguments": {"ordner": str(self.folder), "unternehmen": "Müller & Söhne", "jahr": "2026"}}})
        done = subprocess.run([sys.executable, "-m", "agentkit.finanz_mcp"], input=request + "\n", cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        result = json.loads(done.stdout)["result"]
        self.assertFalse(result["isError"], result)
        self.assertIn("Müller & Söhne", result["structuredContent"]["kennzahlen_md"])


class OpenWorkerSetupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_bundle_holds_manifest_and_the_shared_skill(self):
        bundle = openworker.export(self.base)
        self.assertEqual(["manifest.md", "skills"], sorted(p.name for p in bundle.iterdir()))
        manifest = (bundle / "manifest.md").read_text(encoding="utf-8")
        self.assertIn("id: finanzanalyse", manifest)
        self.assertIn("mcp: [finanzanalyse]", manifest)
        self.assertEqual(openworker.SKILL.read_text(encoding="utf-8"),
                         (bundle / "skills" / "kennzahlen-memo" / "SKILL.md").read_text(encoding="utf-8"))
        openworker.export(self.base)  # a second export replaces the bundle
        (self.base / "fremd").mkdir()
        (self.base / "fremd" / "finanzanalyse").mkdir()
        with self.assertRaises(Exception):
            openworker.export(self.base / "fremd")

    def test_register_keeps_other_servers(self):
        config = self.base / "coworker" / "mcp.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"mcpServers": {"github": {"url": "https://x"}}, "andere": 1}), encoding="utf-8")
        openworker.register(config, root=self.base)
        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual({"github", "finanzanalyse"}, set(data["mcpServers"]))
        self.assertEqual(1, data["andere"])
        entry = data["mcpServers"]["finanzanalyse"]
        self.assertEqual(["-m", "agentkit.finanz_mcp"], entry["args"])
        self.assertTrue(entry["requires_approval"])
        self.assertEqual(str(self.base.resolve()), entry["env"]["AGENTKIT_FINANZ_ROOT"])
        self.assertEqual(str(ROOT), entry["env"]["PYTHONPATH"])  # this copy, not another install
        done = subprocess.run([entry["command"], *entry["args"]], input='{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
                              cwd=self.base, env={**os.environ, **entry["env"]}, capture_output=True, text=True,
                              timeout=60, check=True)
        self.assertEqual({"jsonrpc": "2.0", "id": 1, "result": {}}, json.loads(done.stdout))
        config.write_text("{kaputt", encoding="utf-8")
        with self.assertRaises(Exception):
            openworker.register(config)
        self.assertEqual("{kaputt", config.read_text(encoding="utf-8"))

    def test_state_dir_follows_openworker(self):
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}):
            self.assertEqual(self.base, openworker.state_dir())
            self.assertEqual(self.base / "mcp.json", openworker.register())


if __name__ == "__main__":
    unittest.main()
