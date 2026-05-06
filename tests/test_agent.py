"""Tests für agent.py — Integration (LLM und Governor gemockt)."""
import json
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock, call


# ── Fixtures ──────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def reset_brain_stats():
    import brain
    brain.reset_usage_stats()
    yield
    brain.reset_usage_stats()


def _make_think_response(**kwargs) -> dict:
    base = {
        "understood": "Aufgabe verstanden",
        "plan": ["Schritt 1"],
        "tool": None,
        "tool_input": "test",
        "needs_human": False,
        "reasoning": "Einfache Aufgabe",
    }
    base.update(kwargs)
    return base


def _make_act_response(**kwargs) -> dict:
    base = {
        "success": True,
        "next_action": "done",
        "summary": "Erledigt",
        "output": "Ergebnis",
    }
    base.update(kwargs)
    return base


# ── Tests: _match_skill() ─────────────────────────────────────────────────

class TestMatchSkill:
    def test_no_skills_returns_empty(self):
        import agent
        original = agent.SKILLS[:]
        agent.SKILLS.clear()
        try:
            result = agent._match_skill("Analysiere Daten")
            assert result == ""
        finally:
            agent.SKILLS.extend(original)

    def test_keyword_match_returns_content(self):
        import agent
        original = agent.SKILLS[:]
        agent.SKILLS.clear()
        agent.SKILLS.append({
            "name": "test_skill",
            "triggers": ["analysiere"],
            "content": "# Skill Content",
            "file": "test.md",
        })
        try:
            result = agent._match_skill("Bitte analysiere die Daten")
            assert result == "# Skill Content"
        finally:
            agent.SKILLS.clear()
            agent.SKILLS.extend(original)

    def test_no_keyword_match_returns_empty(self):
        import agent
        original = agent.SKILLS[:]
        agent.SKILLS.clear()
        agent.SKILLS.append({
            "name": "test_skill",
            "triggers": ["spezifisch"],
            "content": "# Skill Content",
            "file": "test.md",
        })
        try:
            result = agent._match_skill("Etwas ganz anderes")
            assert result == ""
        finally:
            agent.SKILLS.clear()
            agent.SKILLS.extend(original)


# ── Tests: _load_worker_prompt() ──────────────────────────────────────────

class TestLoadWorkerPrompt:
    def test_returns_content_if_file_exists(self, tmp_path):
        agents_dir = tmp_path / "agents"
        agents_dir.mkdir()
        (agents_dir / "reader.md").write_text("# Reader Prompt", encoding="utf-8")
        with patch("agent.ROOT", tmp_path):
            import agent
            result = agent._load_worker_prompt("reader")
        assert "Reader Prompt" in result

    def test_returns_fallback_if_file_missing(self, tmp_path):
        with patch("agent.ROOT", tmp_path):
            import agent
            result = agent._load_worker_prompt("nonexistent")
        assert "nonexistent" in result


# ── Tests: run_task() ─────────────────────────────────────────────────────

class TestRunTask:
    def _make_mem(self):
        mem = MagicMock()
        mem.load.return_value = []
        mem.summary.return_value = {}
        return mem

    def _make_bus(self):
        bus = MagicMock()
        bus.unread_count.return_value = 0
        return bus

    def test_basic_task_succeeds(self):
        import agent
        think_resp = _make_think_response()
        act_resp = _make_act_response()
        reflect_resp = {"worked": True, "insight": "Gut", "improve_next_time": None}
        evaluate_resp = {"score": 8, "passes": True, "feedback": [], "improved_version": None}

        with patch("brain.think", return_value=think_resp), \
             patch("brain.act", return_value=act_resp), \
             patch("brain.reflect", return_value=reflect_resp), \
             patch("brain.evaluate", return_value=evaluate_resp):
            result = agent.run_task(
                {"id": "t1", "task": "Testaufgabe", "source": "queue"},
                self._make_mem(),
                self._make_bus(),
            )
        assert result["success"] is True

    def test_needs_human_escalates(self):
        import agent
        think_resp = _make_think_response(needs_human=True, reasoning="Zu komplex")

        with patch("brain.think", return_value=think_resp):
            result = agent.run_task(
                {"id": "t1", "task": "Sehr komplexe Aufgabe"},
                self._make_mem(),
                self._make_bus(),
            )
        assert result["success"] is False
        assert "Eskalation" in result["result"]

    def test_tool_is_called_when_in_tools(self, mock_tool):
        import agent
        think_resp = _make_think_response(tool="mock_tool", tool_input="test_input")
        act_resp = _make_act_response()
        reflect_resp = {"worked": True, "insight": "", "improve_next_time": None}
        evaluate_resp = {"score": 8, "passes": True, "feedback": [], "improved_version": None}

        with patch("brain.think", return_value=think_resp), \
             patch("brain.act", return_value=act_resp), \
             patch("brain.reflect", return_value=reflect_resp), \
             patch("brain.evaluate", return_value=evaluate_resp):
            result = agent.run_task(
                {"id": "t1", "task": "Aufgabe"},
                self._make_mem(),
                self._make_bus(),
                _tools={"mock_tool": mock_tool},
            )
        assert result["success"] is True

    def test_governance_blocks_cooldown(self):
        import agent
        from governance import Governor
        from unittest.mock import patch as mpatch

        think_resp = _make_think_response(tool="notify")
        gov = MagicMock()
        gov.can_act.return_value = (False, "Cooldown aktiv — noch 25m warten")

        with patch("brain.think", return_value=think_resp):
            result = agent.run_task(
                {"id": "t1", "task": "Sende Benachrichtigung"},
                self._make_mem(),
                self._make_bus(),
                gov=gov,
            )
        assert result["success"] is False
        assert "Blockiert" in result["result"]

    def test_worker_permission_blocks_wrong_tool(self):
        import agent
        from workers import WorkerRegistry

        think_resp = _make_think_response(tool="notify", tool_input="Hallo")
        manifest = {
            "workers": {
                "reader": {"tools": ["file_read", "web_search"], "trust_level": "low"}
            }
        }
        registry = WorkerRegistry(manifest)

        with patch("brain.think", return_value=think_resp), \
             patch("agent.REGISTRY", registry):
            result = agent.run_task(
                {"id": "t1", "task": "Benachrichtigung senden", "worker": "reader"},
                self._make_mem(),
                self._make_bus(),
            )
        assert result["success"] is False
        assert "Permission" in result["result"]

    def test_handoff_from_plan_executes(self):
        import agent
        think_resp = _make_think_response(
            handoff={"target": "reader", "task": "Lese Daten"}
        )
        with patch("brain.think", return_value=think_resp), \
             patch("brain.complete", return_value="Reader hat gelesen"), \
             patch("agent.ROUTER") as mock_router:
            from handoff import HandoffRequest
            mock_req = HandoffRequest(target="reader", task="Lese Daten")
            mock_router.extract_from_plan.return_value = mock_req
            mock_router.validate.return_value = (True, "")

            result = agent.run_task(
                {"id": "t1", "task": "Analysiere Daten"},
                self._make_mem(),
                self._make_bus(),
            )
        assert result["success"] is True

    def test_dry_run_skips_execution(self):
        import agent
        think_resp = _make_think_response(tool="file", tool_input="write:test.txt|content")

        with patch("brain.think", return_value=think_resp):
            result = agent.run_task(
                {"id": "t1", "task": "Schreibe Datei"},
                self._make_mem(),
                self._make_bus(),
                dry_run=True,
            )
        assert result["result"] == "dry-run"

    def test_retry_on_failure(self):
        import agent
        think_resp = _make_think_response(tool="mock_tool")
        act_fail = _make_act_response(success=False, next_action="retry")
        act_ok = _make_act_response(success=True, next_action="done")
        reflect_resp = {"worked": True, "insight": "", "improve_next_time": None}
        evaluate_resp = {"score": 8, "passes": True, "feedback": [], "improved_version": None}
        call_count = [0]

        def act_side_effect(*args, **kwargs):
            call_count[0] += 1
            return act_fail if call_count[0] < 2 else act_ok

        mock_tool = MagicMock()
        mock_tool.name = "mock_tool"
        mock_tool.safe_run.return_value = "result"

        with patch("brain.think", return_value=think_resp), \
             patch("brain.act", side_effect=act_side_effect), \
             patch("brain.reflect", return_value=reflect_resp), \
             patch("brain.evaluate", return_value=evaluate_resp):
            result = agent.run_task(
                {"id": "t1", "task": "Aufgabe", "source": "queue"},
                self._make_mem(),
                self._make_bus(),
                _tools={"mock_tool": mock_tool},
            )
        assert call_count[0] >= 2


# ── Tests: _execute_handoff() ─────────────────────────────────────────────

class TestExecuteHandoff:
    def test_execute_handoff_calls_brain_complete(self):
        import agent
        from handoff import HandoffRequest
        mem = MagicMock()
        mem.load.return_value = []
        bus = MagicMock()
        bus.unread_count.return_value = 0

        req = HandoffRequest(target="reader", task="Lese Datei", context={"file": "data.csv"})

        with patch("brain.complete", return_value="Reader-Ergebnis") as mock_complete:
            result = agent._execute_handoff(req, mem, bus, None, False)

        assert result["success"] is True
        mock_complete.assert_called_once()

    def test_execute_handoff_dry_run(self):
        import agent
        from handoff import HandoffRequest
        req = HandoffRequest(target="reader", task="Task")
        result = agent._execute_handoff(req, MagicMock(), MagicMock(), None, dry_run=True)
        assert result["success"] is True
        assert "dry-run" in result["result"]


# ── Tests: _load_manifest() ───────────────────────────────────────────────

class TestLoadManifest:
    def test_returns_empty_if_no_file(self, tmp_path):
        with patch("agent.MANIFEST_PATH", tmp_path / "nonexistent.yaml"):
            import agent
            result = agent._load_manifest()
        assert result == {}

    def test_loads_valid_yaml(self, tmp_path):
        manifest_file = tmp_path / "manifest.yaml"
        manifest_file.write_text("name: Test\nversion: '1.0'\n", encoding="utf-8")
        with patch("agent.MANIFEST_PATH", manifest_file):
            import agent
            result = agent._load_manifest()
        assert result.get("name") == "Test"


# ── Tests: _parse_skill_frontmatter() ────────────────────────────────────

class TestParseSkillFrontmatter:
    def test_parses_valid_frontmatter(self):
        import agent
        content = "---\nname: my_skill\ntriggers:\n  - analysiere\n---\n# Content"
        result = agent._parse_skill_frontmatter(content)
        assert result.get("name") == "my_skill"
        assert "analysiere" in result.get("triggers", [])

    def test_returns_empty_dict_if_no_frontmatter(self):
        import agent
        result = agent._parse_skill_frontmatter("# Just Markdown")
        assert result == {}
