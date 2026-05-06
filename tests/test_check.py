"""Tests für check.py — Manifest-Validierung."""
import json
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

import check


class TestCheckResult:
    def test_ok_when_no_errors(self):
        r = check.CheckResult()
        assert r.ok is True

    def test_not_ok_when_errors(self):
        r = check.CheckResult()
        r.error("etwas kaputt")
        assert r.ok is False

    def test_warnings_do_not_fail(self):
        r = check.CheckResult()
        r.warn("nur eine Warnung")
        assert r.ok is True

    def test_to_dict_structure(self):
        r = check.CheckResult()
        r.error("Fehler 1")
        r.warn("Warnung 1")
        r.info("Info 1")
        d = r.to_dict()
        assert d["ok"] is False
        assert "Fehler 1" in d["errors"]
        assert "Warnung 1" in d["warnings"]
        assert "Info 1" in d["infos"]

    def test_strict_mode_moves_warnings_to_errors(self):
        r = check.CheckResult()
        r.warn("Warnung wird Fehler")
        # Strict-Mode Simulation
        r.errors.extend(r.warnings)
        r.warnings.clear()
        assert r.ok is False


class TestCheckWorkers:
    def test_valid_workers_pass(self):
        r = check.CheckResult()
        manifest = {
            "workers": {
                "reader": {"tools": ["file_read"], "trust_level": "low"},
                "writer": {"tools": ["file_write"], "trust_level": "high"},
            }
        }
        check._check_workers(manifest, r)
        assert r.ok is True

    def test_invalid_trust_level_errors(self):
        r = check.CheckResult()
        manifest = {
            "workers": {
                "broken": {"tools": [], "trust_level": "superuser"},
            }
        }
        check._check_workers(manifest, r)
        assert not r.ok

    def test_unknown_tool_warns(self):
        r = check.CheckResult()
        manifest = {
            "workers": {
                "reader": {"tools": ["unknown_tool_xyz"], "trust_level": "low"},
            }
        }
        check._check_workers(manifest, r)
        assert len(r.warnings) > 0

    def test_multiple_write_workers_warns(self):
        r = check.CheckResult()
        manifest = {
            "workers": {
                "w1": {"tools": ["file_write"], "trust_level": "high"},
                "w2": {"tools": ["file_write", "notify"], "trust_level": "high"},
            }
        }
        check._check_workers(manifest, r)
        assert any("Mehrere" in w or "Write" in w for w in r.warnings)

    def test_no_workers_warns(self):
        r = check.CheckResult()
        check._check_workers({}, r)
        assert len(r.warnings) > 0


class TestCheckHandoffs:
    def test_valid_handoffs_pass(self):
        r = check.CheckResult()
        manifest = {
            "handoffs": {
                "allowlist": ["reader", "writer"],
                "max_payload_chars": 2000,
            }
        }
        check._check_handoffs(manifest, r)
        assert r.ok is True

    def test_empty_allowlist_warns(self):
        r = check.CheckResult()
        manifest = {"handoffs": {"allowlist": [], "max_payload_chars": 2000}}
        check._check_handoffs(manifest, r)
        assert len(r.warnings) > 0

    def test_very_small_payload_warns(self):
        r = check.CheckResult()
        manifest = {"handoffs": {"allowlist": ["reader"], "max_payload_chars": 5}}
        check._check_handoffs(manifest, r)
        assert len(r.warnings) > 0

    def test_missing_handoffs_warns(self):
        r = check.CheckResult()
        check._check_handoffs({}, r)
        assert len(r.warnings) > 0


class TestCheckSkills:
    def test_existing_skill_file_passes(self, tmp_path):
        skill_file = tmp_path / "my_skill.md"
        skill_file.write_text("# Skill", encoding="utf-8")
        manifest = {"skills": [{"file": str(skill_file)}]}
        r = check.CheckResult()
        with patch("check.ROOT", tmp_path):
            check._check_skills(manifest, r)
        assert r.ok is True

    def test_missing_skill_file_errors(self, tmp_path):
        manifest = {"skills": [{"file": "skills/nonexistent.md"}]}
        r = check.CheckResult()
        with patch("check.ROOT", tmp_path):
            check._check_skills(manifest, r)
        assert not r.ok


class TestCheckGovernance:
    def test_valid_governance_passes(self):
        r = check.CheckResult()
        manifest = {
            "governance": {
                "cooldowns": {
                    "notify": {"minutes": 30, "max_per_day": 10},
                }
            }
        }
        check._check_governance(manifest, r)
        assert r.ok is True

    def test_placeholder_action_warns(self):
        r = check.CheckResult()
        manifest = {
            "governance": {
                "cooldowns": {"[EIGENE_AKTION]": {"minutes": 60}},
                "require_approval_for": ["[PLATZHALTER]"],
            }
        }
        check._check_governance(manifest, r)
        assert len(r.warnings) > 0

    def test_zero_cooldown_warns(self):
        r = check.CheckResult()
        manifest = {
            "governance": {
                "cooldowns": {"notify": {"minutes": 0, "hours": 0}},
            }
        }
        check._check_governance(manifest, r)
        assert len(r.warnings) > 0


class TestRunChecks:
    def test_run_checks_returns_result(self, tmp_path):
        with patch("check.ROOT", tmp_path):
            result = check.run_checks()
        assert isinstance(result, check.CheckResult)

    def test_strict_mode_converts_warnings(self, tmp_path):
        with patch("check.ROOT", tmp_path):
            result = check.run_checks(strict=True)
        assert len(result.warnings) == 0
