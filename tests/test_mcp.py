"""The MCP servers: JSON-RPC over stdio, tool errors as results, one process per server."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import mcp

from tests.test_kennzahlen import MUSTER

ROOT = Path(__file__).resolve().parents[1]


def exchange(server, *messages, raw=""):
    out = io.StringIO()
    mcp.serve(server, io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n" + raw), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


class McpTests(unittest.TestCase):
    def test_stdio_preserves_actionable_input_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "liquiditaet_berechnen",
                "arguments": {"ordner": str(root.parent), "unternehmen": "Muster"}}}
            done = subprocess.run([sys.executable, "-m", "agentkit.mcp", "finanzanalyse"],
                                  input=json.dumps(req) + "\n", cwd=ROOT, capture_output=True, text=True,
                                  encoding="utf-8", timeout=60, check=True,
                                  env={**os.environ, "AGENTKIT_ROOT": str(root), "PYTHONUTF8": "1"})
            result = json.loads(done.stdout)["result"]
            self.assertTrue(result["isError"])
            self.assertNotIn("Interner Fehler", result["content"][0]["text"])
            self.assertNotIn("Traceback", done.stderr)

    def test_handshake_list_and_protocol_errors(self):
        replies = exchange(
            "finanzanalyse",
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nix", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
            {"id": 6, "method": "ping"},
            raw="kaputt\n\n")
        self.assertEqual([1, 2, 3, 4, 5, None, None], [r["id"] for r in replies])
        self.assertEqual("2025-03-26", replies[0]["result"]["protocolVersion"])
        self.assertEqual("agentkit-finanzanalyse", replies[0]["result"]["serverInfo"]["name"])
        self.assertEqual(["kennzahlen_berechnen", "memo_schreiben", "liquiditaet_berechnen", "vorschau_schreiben"],
                         [t["name"] for t in replies[1]["result"]["tools"]])
        self.assertEqual(-32601, replies[2]["error"]["code"])
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertEqual({}, replies[4]["result"])
        self.assertEqual(-32600, replies[5]["error"]["code"])
        self.assertEqual(-32700, replies[6]["error"]["code"])

    def test_every_server_lists_its_tools(self):
        self.assertEqual({"finanzanalyse", "bmd", "dokumente", "abschluss", "risiko"}, set(mcp.SERVERS))
        reply = exchange("abschluss", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(["abgrenzungen_berechnen", "abschluss_schreiben"],
                         [t["name"] for t in reply[0]["result"]["tools"]])

    def test_bmd_server_lists_its_tools(self):
        replies = exchange("bmd", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(["bmd_import_pruefen", "kontoauszug_lesen", "iban_pruefen", "bank_abgleichen", "uva_berechnen",
                          "zahlungsvorschlag", "mahnvorschlag", "reisekosten_berechnen"],
                         [t["name"] for t in replies[0]["result"]["tools"]])

    def test_unknown_protocol_version_gets_the_newest(self):
        reply = exchange("bmd", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1"}})
        self.assertEqual(mcp.PROTOCOL_VERSIONS[0], reply[0]["result"]["protocolVersion"])

    def test_tool_errors_are_results_the_model_can_read(self):
        for arguments in ([], {"datei": "relativ.csv"}):
            result = mcp.call_tool(mcp.server("bmd"), "bmd_import_pruefen", arguments)
            with self.subTest(arguments=arguments):
                self.assertTrue(result["isError"])
                self.assertTrue(result["content"][0]["text"].startswith("Fehler: "))

    def test_unknown_server_and_bad_arguments(self):
        with self.assertRaises(mcp.Fehler):
            mcp.server("nix")
        self.assertEqual(2, mcp.main([]))
        self.assertEqual(2, mcp.main(["nix"]))
        with self.assertRaises(mcp.Fehler):
            mcp.text("x" * 2000, "name")

    def test_dokumente_server_lists_its_tools(self):
        replies = exchange("dokumente", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(["dokument_lesen", "erechnung_lesen"], [t["name"] for t in replies[0]["result"]["tools"]])

    def test_server_runs_as_a_process_with_umlauts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / "Müller"
            folder.mkdir()
            (folder / "zahlen.csv").write_text(MUSTER, encoding="utf-8")
            request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "kennzahlen_berechnen",
                "arguments": {"ordner": str(folder), "unternehmen": "Müller & Söhne", "jahr": "2026"}}}
            done = subprocess.run([sys.executable, "-m", "agentkit.mcp", "finanzanalyse"],
                                  input=json.dumps(request) + "\n", cwd=ROOT, capture_output=True, text=True,
                                  encoding="utf-8", timeout=60, check=True,
                                  env={**os.environ, "AGENTKIT_ROOT": str(folder.resolve()), "PYTHONUTF8": "1"})
        result = json.loads(done.stdout)["result"]
        self.assertFalse(result["isError"], result)
        self.assertIn("Müller & Söhne", result["structuredContent"]["kennzahlen_md"])

    def test_no_scope_and_wrong_parameters_are_refused(self):
        module = mcp.server("bmd")
        with patch.dict(os.environ, {"AGENTKIT_ROOT": ""}):
            result = mcp.call_tool(module, "bmd_import_pruefen", {"datei": "x"})
            self.assertIn("Kein Mandantenordner", result["content"][0]["text"])
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"AGENTKIT_ROOT": tmp}):
            with patch.object(module, "call") as call:
                for args in ({"datei": 7}, {"datei": "x", "tenant": "y"}, {}):
                    self.assertTrue(mcp.call_tool(module, "bmd_import_pruefen", args)["isError"])
                call.assert_not_called()

    def test_traversal_and_invalid_json_do_not_break_later_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(mcp.Fehler):
                mcp.inside(root, root / ".." / "datei.csv")
        replies = exchange("bmd", raw="[" * 2000 + "\n" + json.dumps(
            {"jsonrpc": "2.0", "id": 8, "method": "ping"}))
        self.assertEqual(-32700, replies[0]["error"]["code"])
        self.assertEqual({}, replies[1]["result"])

    def test_derived_finance_path_cannot_read_other_tenants_hardlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp).resolve()
            tenant = parent / "A"
            tenant.mkdir()
            other = parent / "B.csv"
            other.write_text(MUSTER, encoding="utf-8")
            os.link(other, tenant / "zahlen.csv")
            params = {"ordner": str(tenant), "unternehmen": "Muster", "jahr": "2026"}
            with patch.dict(os.environ, {"AGENTKIT_ROOT": str(tenant)}):
                result = mcp.call_tool(mcp.server("finanzanalyse"), "kennzahlen_berechnen", params)
            self.assertTrue(result["isError"])
            self.assertFalse((tenant / "Analyse").exists())


if __name__ == "__main__":
    unittest.main()
