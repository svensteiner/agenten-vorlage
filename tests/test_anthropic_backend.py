import json
import unittest
from unittest.mock import MagicMock, patch

from agentkit.anthropic_backend import AnthropicBackend
from agentkit.contracts import ContractError


class AnthropicBackendTests(unittest.TestCase):
    def backend(self):
        return AnthropicBackend("fixture-model", api_key="fixture-key")

    def test_output_limit_fits_a_long_review_and_hitting_it_says_so(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"stop_reason": "max_tokens", "content": []}).encode()
        backend = self.backend()
        with (patch("agentkit.anthropic_backend.urllib.request.build_opener", return_value=opener),
              self.assertRaisesRegex(ContractError, "^Anthropic response reached its token limit")):
            backend._chat([{"role": "user", "content": "x"}], 5)
        sent = json.loads(opener.open.call_args.args[0].data)
        self.assertGreaterEqual(sent["max_tokens"], 16_000)

    def test_malformed_final_report_after_tool_work_gets_one_repair(self):
        report = {"status": "success", "summary": "Memo geschrieben", "artifacts": [],
                  "evidence": ["write_file memo.md"], "next_actions": []}
        replies = iter([
            {"tool_calls": [{"id": "w", "type": "function", "function": {
                "name": "read_file", "arguments": json.dumps({"path": "memo.md"})}}]},
            {"content": "Fertig, das Memo steht."},
            {"content": json.dumps(report)},
        ])
        backend = self.backend()
        backend.allowed_tools = AnthropicBackend.supported_tools
        backend._run_tool = MagicMock(return_value="memo text")
        backend._chat = MagicMock(side_effect=lambda *args, **kwargs: next(replies))
        context = {"workspace": ".", "sandbox": "read-only", "completed_actions": [], "require_approvals": False}
        self.assertEqual(report, backend._call("write memo", "report", context, 30.0))
        self.assertEqual(3, backend._chat.call_count)

    def test_native_tool_round_trip_and_headers(self):
        messages = [{"role": "system", "content": "fixture system"},
                    {"role": "user", "content": "read files"},
                    {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "one", "function": {"name": "read_file", "arguments": '{"path":"a"}'}},
                        {"id": "two", "function": {"name": "read_file", "arguments": '{"path":"b"}'}},
                    ]},
                    {"role": "tool", "tool_call_id": "one", "content": "a content"},
                    {"role": "tool", "tool_call_id": "two", "content": "b content"}]
        envelope = {"stop_reason": "tool_use", "content": [
            {"type": "text", "text": "inspect"},
            {"type": "tool_use", "id": "three", "name": "read_file", "input": {"path": "c"}},
        ]}
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(envelope).encode()
        backend = self.backend()
        with patch("agentkit.anthropic_backend.urllib.request.build_opener", return_value=opener):
            result = backend._chat(messages, 5, tools=backend.available_tool_specs("read-only"))
        request = opener.open.call_args.args[0]
        self.assertEqual("https://api.anthropic.com/v1/messages", request.full_url)
        self.assertEqual("fixture-key", request.get_header("X-api-key"))
        self.assertIsNone(request.get_header("Authorization"))
        payload = json.loads(request.data)
        self.assertEqual("fixture system", payload["system"])
        self.assertEqual(2, len(payload["messages"][-1]["content"]))
        self.assertEqual("tool_result", payload["messages"][-1]["content"][0]["type"])
        self.assertIn("input_schema", payload["tools"][0])
        self.assertEqual("read_file", result["tool_calls"][0]["function"]["name"])
        self.assertEqual({"path": "c"}, json.loads(result["tool_calls"][0]["function"]["arguments"]))

    def test_thinking_blocks_are_kept_and_returned_unchanged(self):
        # Real run 2026-11-29: claude-sonnet-5-5 sends a signed thinking block before
        # tool_use; the API requires it back verbatim in the next request.
        thinking = {"type": "thinking", "thinking": "plan", "signature": "sig"}
        redacted = {"type": "redacted_thinking", "data": "opaque"}
        envelope = {"stop_reason": "tool_use", "content": [
            thinking, redacted,
            {"type": "tool_use", "id": "one", "name": "read_file", "input": {"path": "a"}},
        ]}
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(envelope).encode()
        backend = self.backend()
        with patch("agentkit.anthropic_backend.urllib.request.build_opener", return_value=opener):
            message = backend._chat([{"role": "user", "content": "read"}], 5,
                                    tools=backend.available_tool_specs("read-only"))
        self.assertEqual("", message["content"])
        self.assertEqual("read_file", message["tool_calls"][0]["function"]["name"])
        _, converted = AnthropicBackend._messages([
            {"role": "user", "content": "read"}, message,
            {"role": "tool", "tool_call_id": "one", "content": "a content"},
        ])
        self.assertEqual([thinking, redacted], converted[1]["content"][:2])
        self.assertEqual("tool_use", converted[1]["content"][2]["type"])

    def test_truncated_or_unknown_blocks_cannot_produce_actions(self):
        for envelope in ({"stop_reason": "max_tokens", "content": []},
                         {"stop_reason": "tool_use", "content": [{"type": "text", "text": "mismatch"}]},
                         {"stop_reason": "end_turn", "content": [{"type": "tool_use", "id": "x", "name": "read_file", "input": {}}]},
                         {"content": [{"type": "unknown"}]},
                         {"content": [{"type": "tool_use", "id": "x", "name": "write_file", "input": []}]}):
            opener = MagicMock()
            opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(envelope).encode()
            with self.subTest(envelope=envelope), \
                 patch("agentkit.anthropic_backend.urllib.request.build_opener", return_value=opener), \
                 self.assertRaises(ContractError):
                self.backend()._chat([{"role": "user", "content": "fixture"}], 5)
