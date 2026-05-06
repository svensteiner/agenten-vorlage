"""Tests für governance.py — Cooldowns und Tageslimits."""
import json
import time
import pytest
from pathlib import Path
from unittest.mock import patch
from governance import Governor


@pytest.fixture
def gov(tmp_path):
    """Governor mit temporärem State-Verzeichnis."""
    with patch("governance.STATE_DIR", tmp_path), \
         patch("governance._HISTORY_FILE", tmp_path / "governance.json"):
        g = Governor()
        yield g


class TestGovernorRegister:
    def test_register_with_minutes(self, gov):
        gov.register("send_email", cooldown_minutes=30)
        ok, _ = gov.can_act("send_email")
        assert ok is True

    def test_register_with_hours(self, gov):
        gov.register("daily_report", cooldown_hours=24)
        ok, _ = gov.can_act("daily_report")
        assert ok is True

    def test_register_with_max_per_day(self, gov):
        gov.register("notify", cooldown_minutes=1, max_per_day=3)
        ok, _ = gov.can_act("notify")
        assert ok is True

    def test_unregistered_action_always_allowed(self, gov):
        ok, reason = gov.can_act("unknown_action")
        assert ok is True
        assert reason == ""


class TestGovernorCooldown:
    def test_cooldown_blocks_after_execution(self, gov):
        gov.register("my_action", cooldown_minutes=60)
        gov.record("my_action", result="success")
        ok, reason = gov.can_act("my_action")
        assert ok is False
        assert "Cooldown" in reason or "warten" in reason

    def test_no_cooldown_allows_repeat(self, gov):
        gov.register("my_action", cooldown_minutes=0)
        gov.record("my_action", result="success")
        ok, _ = gov.can_act("my_action")
        assert ok is True

    def test_cooldown_reason_includes_remaining_time(self, gov):
        gov.register("my_action", cooldown_minutes=120)
        gov.record("my_action")
        _, reason = gov.can_act("my_action")
        assert "warten" in reason or "m" in reason


class TestGovernorMaxPerDay:
    def test_max_per_day_blocks_after_limit(self, gov):
        gov.register("notify", cooldown_minutes=0, max_per_day=2)
        gov.record("notify")
        gov.record("notify")
        ok, reason = gov.can_act("notify")
        assert ok is False
        assert "Tageslimit" in reason or "2" in reason

    def test_max_per_day_allows_before_limit(self, gov):
        gov.register("notify", cooldown_minutes=0, max_per_day=5)
        gov.record("notify")
        gov.record("notify")
        ok, _ = gov.can_act("notify")
        assert ok is True

    def test_max_per_day_none_means_unlimited(self, gov):
        gov.register("notify", cooldown_minutes=0, max_per_day=None)
        for _ in range(100):
            gov.record("notify")
        ok, _ = gov.can_act("notify")
        assert ok is True


class TestGovernorRecord:
    def test_record_stores_entry(self, gov):
        gov.record("my_action", result="success", details="test")
        assert len(gov._history) == 1
        assert gov._history[0]["action"] == "my_action"
        assert gov._history[0]["result"] == "success"

    def test_record_trims_to_500(self, gov):
        for i in range(510):
            gov._history.append({"action": f"a{i}", "timestamp": "2024-01-01T00:00:00", "date": "2024-01-01"})
        gov.record("trigger_trim")
        assert len(gov._history) <= 500

    def test_record_persists_to_file(self, tmp_path):
        history_file = tmp_path / "governance.json"
        with patch("governance.STATE_DIR", tmp_path), \
             patch("governance._HISTORY_FILE", history_file):
            g = Governor()
            g.record("test_action")
        assert history_file.exists()
        data = json.loads(history_file.read_text())
        assert any(e["action"] == "test_action" for e in data)


class TestGovernorStatus:
    def test_status_returns_all_registered(self, gov):
        gov.register("action_a", cooldown_minutes=30)
        gov.register("action_b", cooldown_hours=1)
        s = gov.status()
        assert "action_a" in s
        assert "action_b" in s

    def test_status_can_act_field(self, gov):
        gov.register("my_action", cooldown_minutes=60)
        s = gov.status()
        assert s["my_action"]["can_act"] is True
        gov.record("my_action")
        s = gov.status()
        assert s["my_action"]["can_act"] is False

    def test_summary_text_not_empty_after_register(self, gov):
        gov.register("my_action", cooldown_minutes=30, description="Test")
        text = gov.summary_text()
        assert "my_action" in text

    def test_summary_text_empty_when_no_actions(self, gov):
        text = gov.summary_text()
        assert "(keine" in text


class TestGovernorPersistence:
    def test_history_survives_restart(self, tmp_path):
        history_file = tmp_path / "governance.json"
        with patch("governance.STATE_DIR", tmp_path), \
             patch("governance._HISTORY_FILE", history_file):
            g1 = Governor()
            g1.register("my_action", cooldown_minutes=60)
            g1.record("my_action")

            g2 = Governor()
            g2.register("my_action", cooldown_minutes=60)
            ok, _ = g2.can_act("my_action")
            assert ok is False

    def test_corrupted_history_starts_fresh(self, tmp_path):
        history_file = tmp_path / "governance.json"
        history_file.write_text("KEIN VALIDES JSON", encoding="utf-8")
        with patch("governance.STATE_DIR", tmp_path), \
             patch("governance._HISTORY_FILE", history_file):
            g = Governor()
            assert g._history == []
