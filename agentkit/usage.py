"""Token usage and cost of one run, counted from the provider's own usage fields.

Every chat request adds the provider's reported token counts to the backend's meter. The
cost is estimated from the price table below. A model without a row gets no cost, never a
guess; token counts are always kept. Local models (Ollama) cost nothing per token.
"""
from __future__ import annotations

import re

# USD per million tokens: input, output, cache read, 5-minute cache write.
# Source: https://platform.claude.com/docs/en/about-claude/pricing (checked 2026-12-06).
# Re-check against the vendor page before relying on a figure and update the date.
PRICES = {
    "anthropic:claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "anthropic:claude-opus-5": (5.00, 25.00, 0.50, 6.25),
    "anthropic:claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "anthropic:claude-sonnet-5": (2.00, 10.00, 0.20, 2.50),
    "anthropic:claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "anthropic:claude-haiku-4-5": (1.00, 5.00, 0.10, 1.25),
    "anthropic:claude-fable-5-2": (8.00, 40.00, 0.20, 10.00),
}
# Haiku 5.5 is priced higher for a request whose prompt exceeds 100k tokens.
LONG_PROMPT_TOKENS = 100_000
LONG_PROMPT_PRICES = {"anthropic:claude-haiku-5-5": (0.50, 2.50, 0.05, 0.625)}
FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
_DATED = re.compile(r"-\d{8}$")


def _provider(backend_name: str) -> str:
    return str(backend_name).split(":", 1)[0]


def _price_key(provider: str, model: str) -> str:
    """Price row for a model id; a dated snapshot (…-20261001) uses its family's row."""
    return f"{provider}:{_DATED.sub('', model)}"


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def normalize(raw: object) -> dict[str, int] | None:
    """Anthropic (input/output/cache_*) or Chat Completions (prompt/completion) usage."""
    if not isinstance(raw, dict):
        return None
    if "input_tokens" in raw or "output_tokens" in raw:
        return {"input_tokens": _count(raw.get("input_tokens")),
                "output_tokens": _count(raw.get("output_tokens")),
                "cache_read_tokens": _count(raw.get("cache_read_input_tokens")),
                "cache_write_tokens": _count(raw.get("cache_creation_input_tokens"))}
    if "prompt_tokens" in raw or "completion_tokens" in raw:
        details = raw.get("prompt_tokens_details")
        cached = _count(details.get("cached_tokens")) if isinstance(details, dict) else 0
        cached = cached or _count(raw.get("prompt_cache_hit_tokens"))  # DeepSeek
        prompt = _count(raw.get("prompt_tokens"))
        return {"input_tokens": max(prompt - cached, 0), "output_tokens": _count(raw.get("completion_tokens")),
                "cache_read_tokens": min(cached, prompt), "cache_write_tokens": 0}
    return None


def _request_cost(provider: str, model: str, counts: dict[str, int]) -> float | None:
    if provider == "ollama":
        return 0.0
    key = _price_key(provider, model)
    prompt = counts["input_tokens"] + counts["cache_read_tokens"] + counts["cache_write_tokens"]
    row = LONG_PROMPT_PRICES.get(key) if prompt > LONG_PROMPT_TOKENS else None
    row = row or PRICES.get(key)
    if row is None:
        return None
    return sum(counts[field] * price for field, price in zip(FIELDS, row)) / 1_000_000


def record(backend, raw: object) -> None:
    """Add one response's usage to the backend's meter. Missing usage is counted as such."""
    meter = backend.__dict__.setdefault("usage", {**dict.fromkeys(FIELDS, 0), "requests": 0,
                                                  "without_usage": 0, "cost_usd": 0.0})
    meter["requests"] += 1
    counts = normalize(raw)
    if counts is None:
        meter["without_usage"] += 1
        meter["cost_usd"] = None
        return
    for field in FIELDS:
        meter[field] += counts[field]
    cost = _request_cost(_provider(getattr(backend, "name", "")), str(getattr(backend, "model", "")), counts)
    meter["cost_usd"] = None if cost is None or meter["cost_usd"] is None else meter["cost_usd"] + cost


def reset(backend) -> None:
    """Start a new run's count; a backend object may serve several runs."""
    if hasattr(backend, "__dict__"):
        backend.__dict__.pop("usage", None)


def snapshot(backend) -> dict | None:
    """The run's totals, or None when the backend made no metered request (e.g. Codex CLI)."""
    meter = getattr(backend, "__dict__", {}).get("usage")
    if not meter:
        return None
    cost = meter["cost_usd"]
    return {**meter, "model": str(getattr(backend, "model", "")),
            "cost_usd": None if cost is None else round(cost, 6)}


def _thousands(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def describe(totals: dict | None) -> str:
    """One German line for a summary."""
    if not totals:
        return "Verbrauch: nicht gemessen (Backend meldet keine Token-Zahlen)."
    tokens = totals["input_tokens"] + totals["cache_read_tokens"] + totals["cache_write_tokens"]
    line = (f"Verbrauch: {totals['requests']} Anfragen, {_thousands(tokens)} Eingabe- und "
            f"{_thousands(totals['output_tokens'])} Ausgabe-Tokens ({totals['model']})")
    if totals["cost_usd"] is None:
        reason = "nicht alle Antworten nannten Tokens" if totals["without_usage"] else "kein Preis hinterlegt"
        return f"{line}, Kosten unbekannt ({reason})."
    if totals["cost_usd"] == 0:
        return f"{line}, lokal ohne API-Kosten."
    cost = f"{totals['cost_usd']:.4f}".replace(".", ",")
    return f"{line}, ca. {cost} USD."
