"""Token usage and cost per run, counted from the provider's usage fields."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from agentkit import usage
from agentkit.anthropic_backend import AnthropicBackend
from agentkit.backends import DeepSeekBackend


def fake(name, model):
    return SimpleNamespace(name=name, model=model)


class UsageTests(unittest.TestCase):
    def test_anthropic_transport_counts_tokens_and_cost(self):
        envelope = {"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}],
                    "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000,
                              "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(envelope).encode()
        backend = AnthropicBackend("claude-sonnet-5-5", api_key="fixture-key")
        with patch("agentkit.anthropic_backend.urllib.request.build_opener", return_value=opener):
            backend._chat([{"role": "user", "content": "x"}], 5)
            backend._chat([{"role": "user", "content": "x"}], 5)
        totals = usage.snapshot(backend)
        self.assertEqual((2, 2_000_000, 200_000), (totals["requests"], totals["input_tokens"], totals["output_tokens"]))
        self.assertEqual(6.0, totals["cost_usd"])  # 2 x (2 USD in + 1 USD out)
        self.assertIn("ca. 6,0000 USD", usage.describe(totals))
        self.assertIn("2.000.000 Eingabe-", usage.describe(totals))
        usage.reset(backend)
        self.assertIsNone(usage.snapshot(backend))

    def test_chat_completions_transport_counts_cached_prompt_separately(self):
        envelope = {"choices": [{"message": {"role": "assistant", "content": "{}"}}],
                    "usage": {"prompt_tokens": 900, "completion_tokens": 50, "prompt_cache_hit_tokens": 600}}
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(envelope).encode()
        backend = DeepSeekBackend(api_key="fixture-key")
        with patch("agentkit.backends.urllib.request.build_opener", return_value=opener):
            backend._chat([{"role": "user", "content": "x"}], 5)
        totals = usage.snapshot(backend)
        self.assertEqual((300, 600, 50), (totals["input_tokens"], totals["cache_read_tokens"], totals["output_tokens"]))
        self.assertIsNone(totals["cost_usd"])  # no verified DeepSeek price: no guess
        self.assertIn("Kosten unbekannt (kein Preis hinterlegt)", usage.describe(totals))

    def test_price_rows_match_the_exact_family(self):
        counts = {"input_tokens": 1_000_000, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
        self.assertEqual(4.0, usage._request_cost("anthropic", "claude-opus-5-5", counts))
        self.assertEqual(5.0, usage._request_cost("anthropic", "claude-opus-5", counts))
        self.assertEqual(4.0, usage._request_cost("anthropic", "claude-opus-5-5-20261001", counts))
        self.assertIsNone(usage._request_cost("anthropic", "claude-opus-5-5-preview", counts))
        self.assertEqual(0.5, usage._request_cost("anthropic", "claude-haiku-5-5", counts))  # long prompt tier
        short = {**counts, "input_tokens": 100_000}
        self.assertAlmostEqual(0.01, usage._request_cost("anthropic", "claude-haiku-5-5", short))
        self.assertEqual(0.0, usage._request_cost("ollama", "qwen3", counts))

    def test_missing_or_invalid_usage_makes_the_cost_unknown(self):
        backend = fake("anthropic", "claude-sonnet-5-5")
        usage.record(backend, {"input_tokens": 10, "output_tokens": 5})
        usage.record(backend, None)
        usage.record(backend, {"input_tokens": -3, "output_tokens": True})
        totals = usage.snapshot(backend)
        self.assertEqual((3, 1, 10, 5), (totals["requests"], totals["without_usage"],
                                         totals["input_tokens"], totals["output_tokens"]))
        self.assertIsNone(totals["cost_usd"])
        self.assertIn("nicht alle Antworten nannten Tokens", usage.describe(totals))

    def test_local_and_unmetered_runs_are_described(self):
        local = fake("ollama:abc", "qwen3")
        usage.record(local, {"prompt_tokens": 10, "completion_tokens": 2})
        self.assertIn("lokal ohne API-Kosten", usage.describe(usage.snapshot(local)))
        self.assertIsNone(usage.snapshot(None))
        usage.reset(None)
        self.assertIn("nicht gemessen", usage.describe(None))


if __name__ == "__main__":
    unittest.main()
