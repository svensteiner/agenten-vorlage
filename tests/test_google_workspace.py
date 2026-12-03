
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from agentkit.cli import main
from agentkit.contracts import ContractError
from agentkit.google_workspace import AUTH, CALENDAR, GMAIL, PERMISSIONS, TOKEN, Google, connect


def response(payload=None, *, status=200, kind="application/json", chunks=None):
    reply = Mock(status_code=status, headers={"Content-Type": kind})
    if chunks is None:
        chunks = [json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
            "structuredContent": payload or {}
        }}).encode()]
    reply.iter_content.return_value = iter(chunks)
    reply.__enter__ = Mock(return_value=reply)
    reply.__exit__ = Mock(return_value=False)
    return reply


class GoogleConnectorTests(unittest.TestCase):
    def client(self, permissions, *replies):
        session = Mock()
        session.request.side_effect = replies
        return Google(session, [PERMISSIONS[p] for p in permissions]), session.request

    def test_inbox_uses_first_party_mcp_summary_and_minimizes_result(self):
        client, request = self.client(["gmail"], response({
            "threads": [
                {"id": "thread1", "messages": [{"id": "m1", "labelIds": ["INBOX"], "sender": "owner",
                                             "subject": "Agenda", "snippet": "Text", "plaintextBody": "discard me"}]},
                {"id": "thread2", "messages": [{"id": "m2", "labelIds": ["SENT"]}]},
            ],
            "nextPageToken": "next", "omittedContent": {"omittedReasonCounts": {"DLP": 1}},
        }))
        result = client.inbox(5, "from:test@example.com")
        self.assertEqual(["m1"], [msg["message_id"] for msg in result["messages"]])
        self.assertNotIn("discard me", str(result))
        self.assertTrue(result["restricted_content_omitted"])
        self.assertTrue(result["more"])
        request.assert_called_once()
        self.assertEqual(("POST", GMAIL), request.call_args.args)
        self.assertEqual({
            "name": "search_threads",
            "arguments": {"query": "in:inbox (from:test@example.com)", "pageSize": 5,
                          "view": "THREAD_VIEW_SUMMARY", "includeTrash": False},
        }, request.call_args.kwargs["json"]["params"])
        self.assertFalse(request.call_args.kwargs["allow_redirects"])

    def test_primary_calendar_uses_server_default_timezone_and_retains_all_day(self):
        client, request = self.client(["calendar"], response({
            "events": [{"id": "a", "start": {"date": "2026-12-03"}, "end": {"date": "2026-12-04"},
                        "attendees": [{"email": "private address"}]}],
            "timeZone": "Europe/Vienna", "nextPageToken": "page2",
        }))
        data = client.calendar(7, 5)
        self.assertEqual("2026-12-03", data["events"][0]["start"]["date"])
        self.assertEqual("2026-12-04", data["events"][0]["end"]["date"])
        self.assertTrue(data["more"])
        self.assertNotIn("private address", str(data))
        self.assertEqual(("POST", CALENDAR), request.call_args.args)
        self.assertEqual({"pageSize": 5, "orderBy": "startTime"}, request.call_args.kwargs["json"]["params"]["arguments"])

    def test_nondefault_window_needs_a_timezone_and_preserves_local_wall_times(self):
        client, request = self.client(["calendar"], response())
        with self.assertRaises(ContractError):
            client.calendar(3, 5)
        request.assert_not_called()
        # Anchor in UTC, then check local time window across Vienna's DST boundary.
        client.calendar(3, 5, zone="Europe/Vienna", now=datetime(2026, 10, 24, 11, tzinfo=timezone.utc))
        self.assertEqual({"pageSize": 5, "orderBy": "startTime", "timeZone": "Europe/Vienna",
                          "startTime": "2026-10-24T13:00:00", "endTime": "2026-10-27T13:00:00"},
                         request.call_args.kwargs["json"]["params"]["arguments"])

    def test_sse_text_only_mcp_payload_matches_id_and_handles_split_lines(self):
        raw = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
            "content": [{"type": "text", "text": "{\"events\": []}"}]
        }}).encode()
        client, request = self.client(["calendar"], response(
            kind="text/event-stream; charset=utf-8",
            chunks=[b": heartbeat\r", b"\n\r\nevent: message\r\ndata: " + raw, b"\r\n\r\n"],
        ))
        self.assertEqual([], client.calendar(7, 5)["events"])
        request.assert_called_once()

    def test_elicitation_denial_id_mismatch_and_http_errors_are_not_retried(self):
        candidates = [
            {"jsonrpc": "2.0", "id": "server-1", "method": "elicitation/create", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": {}}},
            {"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "content": []}},
            {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "account secret"}},
        ]
        for reply in [response(chunks=[json.dumps(p).encode()]) for p in candidates] + [
            response(status=403), response(status=302), response(chunks=[b"x" * 2_000_001]),
        ]:
            with self.subTest(reply=reply):
                client, request = self.client(["gmail"], reply)
                with self.assertRaises(ContractError) as err:
                    client.inbox(5)
                self.assertNotIn("account secret", str(err.exception))
                self.assertEqual(1, request.call_count)
                self.assertEqual(GMAIL, request.call_args.args[1])

    def test_rejects_all_unregistered_tools_and_wrong_scope_before_network(self):
        client, request = self.client(["gmail"])
        for tool in ("create_event", "label_message", "delete_event", "get_message"):
            with self.subTest(tool=tool), self.assertRaises(ContractError):
                client._call(tool, {})
        with self.assertRaises(ContractError):
            client.calendar(7, 5)
        request.assert_not_called()

    def test_cli_prints_locally_without_initializing_an_engine(self):
        with patch("agentkit.cli._engine") as engine, \
                patch("agentkit.google_workspace.Google.from_profile") as profile, \
                redirect_stdout(io.StringIO()) as out:
            profile.return_value.inbox.return_value = {"messages": [{"excerpt": "Example"}]}
            self.assertEqual(0, main(["google", "inbox", "--limit", "3"]))
            self.assertIn("Example", out.getvalue())
            profile.return_value.close.assert_called_once()
            engine.assert_not_called()

    def test_write_commands_and_persistent_model_input_options_are_absent(self):
        for command in [
            ["google", "archive"], ["google", "hold"],
            ["run", "--agent", "a", "--task", "Inbox", "--backend", "api", "--google-inbox", "3"],
        ]:
            with self.subTest(command=command), redirect_stderr(io.StringIO()), \
                    patch("agentkit.google_workspace.Google.from_profile") as profile, \
                    self.assertRaises(SystemExit):
                main(command)
            profile.assert_not_called()

    def test_connection_stores_only_exact_read_grant_and_uses_pkce_loopback(self):
        vault, flow_class = Mock(), Mock()
        runner = flow_class.from_client_config.return_value.run_local_server
        runner.return_value.refresh_token = "test-token"
        runner.return_value.granted_scopes = [PERMISSIONS["gmail"]]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "client.json"
            path.write_text(json.dumps({"installed": {
                "client_id": "test.apps.googleusercontent.com", "client_secret": "cs",
                "token_uri": TOKEN, "auth_uri": AUTH,
            }}))
            with patch("agentkit.google_workspace._vault", return_value=vault), \
                    patch("agentkit.google_workspace._credentials_imports", return_value=(None, None, flow_class)):
                self.assertEqual({"profile": "personal", "connected": ["gmail"]}, connect("personal", path, ["gmail"]))
                self.assertTrue(flow_class.from_client_config.call_args.kwargs["autogenerate_code_verifier"])
                self.assertEqual("127.0.0.1", runner.call_args.kwargs["host"])
                self.assertEqual("agentkit.google-workspace-mcp", vault.set_password.call_args.args[0])
                self.assertEqual("test-token", json.loads(vault.set_password.call_args.args[2])["refresh_token"])
                vault.reset_mock()
                runner.return_value.granted_scopes.append("https://www.googleapis.com/auth/gmail.modify")
                with self.assertRaises(ContractError):
                    connect("personal", path, ["gmail"])
                vault.set_password.assert_not_called()

