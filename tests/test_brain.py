"""Tests für brain.py — LLM-Calls (gemockt, kein echter API-Aufruf)."""
import json
import pytest
from unittest.mock import patch, MagicMock


# ── Hilfsfunktionen ───────────────────────────────────────────────────────

def _mock_llm(return_value: str):
    """Ersetzt _call_llm mit einem festen Rückgabewert."""
    return patch("brain._call_llm", return_value=return_value)


def _json_response(**kwargs) -> str:
    return json.dumps(kwargs, ensure_ascii=False)


# ── Tests: think() ────────────────────────────────────────────────────────

class TestThink:
    def test_think_returns_parsed_json(self):
        response = _json_response(
            understood="Bericht erstellen",
            plan=["Daten sammeln", "Bericht schreiben"],
            tool="file",
            tool_input="read:data.csv",
            needs_human=False,
            reasoning="Standardprozess",
        )
        with _mock_llm(response):
            import brain
            result = brain.think("Erstelle Bericht", "Kontext")
        assert result["understood"] == "Bericht erstellen"
        assert result["needs_human"] is False
        assert "file" == result["tool"]

    def test_think_fallback_on_empty_response(self):
        with _mock_llm(""):
            import brain
            result = brain.think("Aufgabe")
        assert "understood" in result
        assert result["needs_human"] is False

    def test_think_fallback_on_invalid_json(self):
        with _mock_llm("KEIN JSON"):
            import brain
            result = brain.think("Aufgabe")
        assert result["tool"] is None

    def test_think_sets_needs_human_for_complex_tasks(self):
        response = _json_response(
            understood="Sehr komplexe Aufgabe",
            plan=[],
            tool=None,
            tool_input=None,
            needs_human=True,
            reasoning="Zu komplex für automatische Ausführung",
        )
        with _mock_llm(response):
            import brain
            result = brain.think("Sehr komplexe Aufgabe")
        assert result["needs_human"] is True


# ── Tests: challenge() ────────────────────────────────────────────────────

class TestChallenge:
    def test_challenge_returns_low_risk(self):
        response = _json_response(
            approved=True,
            concerns=[],
            risk_level="low",
            suggestion=None,
        )
        with _mock_llm(response):
            import brain
            result = brain.challenge({"plan": ["Schritt 1"]})
        assert result["approved"] is True
        assert result["risk_level"] == "low"

    def test_challenge_returns_high_risk(self):
        response = _json_response(
            approved=False,
            concerns=["Könnte Daten löschen"],
            risk_level="high",
            suggestion="Backup erstellen",
        )
        with _mock_llm(response):
            import brain
            result = brain.challenge({"plan": ["Alles löschen"]})
        assert result["risk_level"] == "high"
        assert result["approved"] is False

    def test_challenge_fallback_on_no_llm(self):
        with _mock_llm(""):
            import brain
            result = brain.challenge({"plan": []})
        assert result["approved"] is True
        assert result["risk_level"] == "low"


# ── Tests: act() ─────────────────────────────────────────────────────────

class TestAct:
    def test_act_success_path(self):
        response = _json_response(
            success=True,
            next_action="done",
            summary="Erfolgreich ausgeführt",
            output="Ergebnis",
        )
        with _mock_llm(response):
            import brain
            result = brain.act({"plan": []}, "Tool-Ergebnis")
        assert result["success"] is True
        assert result["next_action"] == "done"

    def test_act_failure_path(self):
        response = _json_response(
            success=False,
            next_action="retry",
            summary="Fehlgeschlagen",
            output=None,
        )
        with _mock_llm(response):
            import brain
            result = brain.act({"plan": []}, "ERROR: etwas schiefgelaufen")
        assert result["success"] is False

    def test_act_fallback_detects_error_in_output(self):
        with _mock_llm(""):
            import brain
            result = brain.act({}, "FEHLER: Datei nicht gefunden")
        assert result["success"] is False

    def test_act_fallback_detects_success_in_output(self):
        with _mock_llm(""):
            import brain
            result = brain.act({}, "Datei erfolgreich geschrieben")
        assert result["success"] is True


# ── Tests: reflect() ─────────────────────────────────────────────────────

class TestReflect:
    def test_reflect_returns_learning(self):
        response = _json_response(
            worked=True,
            insight="Klare Aufgaben führen zu schnelleren Ergebnissen",
            improve_next_time=None,
        )
        with _mock_llm(response):
            import brain
            result = brain.reflect("Aktion", "Ergebnis")
        assert result["worked"] is True
        assert "insight" in result

    def test_reflect_fallback_on_no_llm(self):
        with _mock_llm(""):
            import brain
            result = brain.reflect("Aktion", "Ergebnis")
        assert "insight" in result
        assert result["worked"] is True


# ── Tests: evaluate() ────────────────────────────────────────────────────

class TestEvaluate:
    def test_evaluate_passes_high_score(self):
        response = _json_response(
            score=9,
            passes_quality=True,
            feedback=["Sehr gut"],
            improved_version=None,
        )
        with _mock_llm(response):
            import brain
            result = brain.evaluate("Sehr guter Content", "text")
        assert result["passes"] is True
        assert result["score"] == 9

    def test_evaluate_fails_low_score(self):
        response = _json_response(
            score=4,
            passes_quality=False,
            feedback=["Zu kurz", "Kein Kontext"],
            improved_version="Verbesserter Content hier",
        )
        with _mock_llm(response):
            import brain
            result = brain.evaluate("Kurz", "text")
        assert result["passes"] is False
        assert result["improved_version"] is not None

    def test_evaluate_fallback_returns_5(self):
        with _mock_llm(""):
            import brain
            result = brain.evaluate("Content")
        assert result["score"] == 5
        assert result["passes"] is False


# ── Tests: complete() ────────────────────────────────────────────────────

class TestComplete:
    def test_complete_returns_text(self):
        with _mock_llm("Worker-Ergebnis"):
            import brain
            result = brain.complete("System-Prompt", "User-Nachricht")
        assert result == "Worker-Ergebnis"

    def test_complete_empty_on_no_llm(self):
        with _mock_llm(""):
            import brain
            result = brain.complete("System", "User")
        assert result == ""


# ── Tests: usage_stats ────────────────────────────────────────────────────

class TestUsageStats:
    def test_usage_stats_structure(self):
        import brain
        brain.reset_usage_stats()
        stats = brain.get_usage_stats()
        assert "calls" in stats
        assert "billed_tokens" in stats
        assert "cache_savings_pct" in stats

    def test_reset_clears_stats(self):
        import brain
        brain._session_usage["calls"] = 42
        brain.reset_usage_stats()
        assert brain.get_usage_stats()["calls"] == 0

    def test_billed_tokens_excludes_cache(self):
        import brain
        brain.reset_usage_stats()
        brain._session_usage.update({
            "input_tokens": 1000,
            "output_tokens": 200,
            "cache_read_tokens": 800,
        })
        stats = brain.get_usage_stats()
        assert stats["billed_tokens"] == 1000 - 800 + 200  # 400
