from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit.backends import (
    CodexBackend,
    DeepSeekBackend,
    DemoBackend,
    _NoProviderRedirect,
    _process_result,
    run_process,
)
from agentkit.approvals import action_digest, replay_action_digest
from agentkit.catalog import Catalog, skill_metadata
from agentkit.contracts import ContractError, LIBRARY, read_json
from agentkit.engine import Engine
from agentkit.integrations import issue_to_task, native_prompt, result_to_update
from agentkit.scaffold import add_skill, create, enable_skill, list_skills, remove_skill
from agentkit.storage import lock, save
from agentkit.write_policy import WritePolicy


def decision(action="delegate", role="developer", skills=None):
    return {
        "action": action,
        "role": role,
        "skills": skills or [],
        "task": "Bounded task",
        "reason": "Evidence gap",
    }


def report(status="success", evidence=None):
    return {
        "status": status,
        "summary": "Observation",
        "artifacts": [],
        "evidence": ["Inspected current acceptance criteria"]
        if evidence is None
        else evidence,
        "next_actions": [],
    }


class SequenceBackend:
    name = "test"

    def __init__(self, decisions, reports=()):
        self.decisions = iter(decisions)
        self.reports = iter(reports)
        self.calls = 0

    def decide(self, context, timeout):
        return next(self.decisions)

    def execute(self, choice, context, timeout):
        self.calls += 1
        value = next(self.reports)
        if isinstance(value, Exception):
            raise value
        return value


class AgentKitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.agent = create(self.root / "agent", "developer", "cto-dev", "AI_Studioxyz")
        self.workspace = self.agent / "workspace"

    def tearDown(self):
        self.temp.cleanup()

    def run_backend(self, backend):
        return Engine(self.agent, self.workspace, backend).run(
            "Build a verified deliverable"
        )

    def change_limits(self, **changes):
        cfg = read_json(self.agent / "agent.json")
        cfg["limits"].update(changes)
        save(self.agent / "agent.json", cfg)

    def test_all_profiles_generate_valid_portable_packs(self):
        for name in read_json(LIBRARY / "profiles.json"):
            with self.subTest(name=name):
                target = create(self.root / name, name, name, "Example Company")
                self.assertTrue(Catalog(target).roles)
                self.assertTrue((target / "STATUS.md").is_file())
                for skill in (target / ".agents/skills").glob("*/SKILL.md"):
                    skill_metadata(skill)

    def test_status_is_first_class_handoff_in_native_prompt(self):
        prompt = native_prompt(self.agent, "Inspect the current project")
        self.assertIn("Read STATUS.md first", prompt)

    def test_assistant_profile_ships_shared_behavior_and_bounded_follow_up(self):
        target = create(self.root / "assistant", "assistant", "business", "Example Company")
        catalog = Catalog(target)
        self.assertEqual(set(catalog.roles), {"assistant", "researcher", "reviewer"})
        self.assertEqual(catalog.roles["reviewer"]["sandbox"], "read-only")
        self.assertTrue(catalog.config["require_review"])
        core = catalog.core()
        self.assertIn("keine automatische Prüfung läuft", core)
        self.assertNotIn("AI_Studioxyz", core)
        role = catalog.selected("assistant", ["assistant-follow-up"])
        self.assertIn("Stoppbedingung", role)
        self.assertIn("keine aktive Überwachung", role)

    def test_existing_target_and_invalid_id_never_overwritten(self):
        before = (self.agent / "agent.json").read_bytes()
        with self.assertRaises(ContractError):
            create(self.agent, "developer", "other", "Company")
        with self.assertRaises(ContractError):
            create(self.root / "other", "developer", "../escape", "Company")
        self.assertEqual(before, (self.agent / "agent.json").read_bytes())

    def test_demo_replans_from_failed_review(self):
        state = self.run_backend(DemoBackend())
        self.assertEqual("completed", state["status"])
        self.assertEqual(
            ["developer", "reviewer", "developer", "reviewer", ""],
            [x["decision"]["role"] for x in state["history"]],
        )
        self.assertEqual("needs_revision", state["history"][1]["report"]["status"])
        self.assertIn("ACCEPTED", (self.workspace / "demo-result.md").read_text())
        self.assertEqual(1, state["failures"])

    def test_bmd_demo_uses_domain_roles(self):
        agent = create(
            self.root / "bmd-agent", "bmd-tax-advisor", "bmd-tax-advisor", "Example Company"
        )
        workspace = agent / "workspace"
        state = Engine(agent, workspace, DemoBackend()).run(
            "Prepare a controlled BMD workflow artifact"
        )
        self.assertEqual("completed", state["status"])
        self.assertEqual(
            ["bmd-operator", "tax-reviewer", "bmd-operator", "tax-reviewer", ""],
            [x["decision"]["role"] for x in state["history"]],
        )

    def test_research_can_finish_without_coding_pipeline(self):
        backend = SequenceBackend(
            [decision(role="researcher"), decision("finish", "")], [report()]
        )
        state = self.run_backend(backend)
        self.assertEqual("completed", state["status"])
        self.assertFalse(state["dirty"])

    def test_finish_without_evidence_or_work_is_rejected(self):
        for reports, decisions in [
            ([], [decision("finish", "")]),
            (
                [report(evidence=[])],
                [decision(role="researcher"), decision("finish", "")],
            ),
        ]:
            with self.subTest(reports=reports):
                state = self.run_backend(SequenceBackend(decisions, reports))
                self.assertEqual("blocked", state["status"])
                self.assertIn("evidence", state["history"][-1]["completion_rejected"])

    def test_writes_require_review(self):
        state = self.run_backend(
            SequenceBackend([decision(), decision("finish", "")], [report()])
        )
        self.assertEqual("blocked", state["status"])
        self.assertIn("subsequent review", state["history"][-1]["completion_rejected"])

    def test_unassigned_skill_replans_instead_of_aborting_the_run(self):
        backend = SequenceBackend(
            [decision(role="researcher", skills=["not-assigned"]), decision(role="researcher"),
             decision("finish", "")],
            [report()],
        )
        state = self.run_backend(backend)
        self.assertEqual("completed", state["status"])
        self.assertEqual(1, state["failures"])
        self.assertIn("not assigned", state["history"][0]["decision_rejected"])

    def test_premature_finish_replans_to_gather_evidence(self):
        backend = SequenceBackend(
            [decision("finish", ""), decision(role="researcher"), decision("finish", "")],
            [report()],
        )
        original_decide = backend.decide
        observations = []
        def observe(context, timeout):
            observations.append(json.loads(json.dumps(context)))
            return original_decide(context, timeout)
        backend.decide = observe
        state = self.run_backend(backend)
        self.assertEqual("completed", state["status"])
        self.assertEqual(1, state["failures"])
        self.assertEqual(1, backend.calls)
        self.assertIn("evidence", observations[1]["history"][-1]["completion_rejected"])
        self.assertEqual(observations[0]["task"], observations[1]["task"])
        self.assertEqual(observations[0]["feedback"], observations[1]["feedback"])
        self.assertIsNone(state["in_flight"])

    def test_execution_budget_snapshot_tracks_wall_steps_and_existing_caps(self):
        from agentkit.engine import time as engine_time

        clock = [100.0]
        observations = {"decisions": [], "workers": []}

        class BudgetBackend:
            name = "budget-fixture"

            def decide(self, context, timeout):
                observations["decisions"].append((context, timeout))
                if len(observations["decisions"]) == 1:
                    clock[0] += 4.0
                    return decision(role="researcher")
                return decision("finish", "")

            def execute(self, choice, context, timeout):
                observations["workers"].append((context, timeout))
                clock[0] += 2.0
                return report()

        self.change_limits(max_steps=4, max_seconds=20, call_timeout=5)
        with patch.object(engine_time, "monotonic", side_effect=lambda: clock[0]):
            state = self.run_backend(BudgetBackend())

        self.assertEqual("completed", state["status"])
        first_context, first_timeout = observations["decisions"][0]
        worker_context, worker_timeout = observations["workers"][0]
        final_context, final_timeout = observations["decisions"][1]
        first = first_context["execution_budget"]
        worker = worker_context["execution_budget"]
        final = final_context["execution_budget"]
        self.assertEqual(5.0, first["call_timeout_seconds"])
        self.assertEqual(5.0, worker["call_timeout_seconds"])
        self.assertEqual(5.0, final["call_timeout_seconds"])
        self.assertEqual(5.0, first_timeout)
        self.assertEqual(5.0, worker_timeout)
        self.assertEqual(5.0, final_timeout)
        self.assertEqual(20.0, first["wall_seconds_remaining"])
        self.assertEqual(16.0, worker["wall_seconds_remaining"])
        self.assertEqual(14.0, final["wall_seconds_remaining"])
        self.assertEqual([3, 3, 2], [
            first["steps_remaining"], worker["steps_remaining"], final["steps_remaining"]
        ])
        for budget in (first, worker, final):
            json.dumps(budget, allow_nan=False)

    def test_call_budget_is_capped_by_remaining_wall_time(self):
        from agentkit.engine import time as engine_time

        clock = [25.0]
        observed = []

        class CappedBackend:
            name = "capped-fixture"

            def decide(self, context, timeout):
                observed.append((context, timeout))
                return decision("blocked", "", skills=[])

            def execute(self, choice, context, timeout):
                self.fail("blocked planner must not dispatch a worker")

        self.change_limits(max_seconds=3, call_timeout=10)
        with patch.object(engine_time, "monotonic", side_effect=lambda: clock[0]):
            state = self.run_backend(CappedBackend())

        context, actual_timeout = observed[0]
        self.assertEqual("blocked", state["status"])
        self.assertEqual(3.0, context["execution_budget"]["wall_seconds_remaining"])
        self.assertEqual(3.0, context["execution_budget"]["call_timeout_seconds"])
        self.assertEqual(3.0, actual_timeout)

    def test_worker_timeout_keeps_unknown_inflight_and_resume_does_not_replay(self):
        class UnknownOutcomeBackend:
            name = "unknown-outcome-fixture"

            def __init__(self):
                self.worker_calls = 0
                self.decision_calls = 0

            def decide(self, context, timeout):
                self.decision_calls += 1
                if self.decision_calls == 1:
                    return decision(role="researcher")
                return decision("blocked", "", skills=[])

            def execute(self, choice, context, timeout):
                self.worker_calls += 1
                raise TimeoutError("fixture timeout after dispatch")

        backend = UnknownOutcomeBackend()
        engine = Engine(self.agent, self.workspace, backend)
        first = engine.run("Inspect a bounded deliverable")
        run_dir = self.agent / ".runs" / first["run_id"]

        self.assertEqual("blocked", first["status"])
        self.assertEqual("worker", first["in_flight"]["kind"])
        self.assertEqual(1, backend.worker_calls)

        resumed = engine.run(
            "", run_dir=run_dir, acknowledge_interruption=True,
            feedback="The timed-out call is unresolved; do not repeat it.",
        )

        self.assertEqual("blocked", resumed["status"])
        self.assertEqual(1, backend.worker_calls)

    def test_codex_observation_budget_recovery_retains_write_and_prevents_replay(self):
        with patch("agentkit.backends.codex_command", return_value=["codex-fixture"]), \
                patch("agentkit.backends._windows_sandbox_selection", return_value=None):
            backend = CodexBackend()
        backend.max_observation_calls = 1
        policy = WritePolicy(["draft.txt"])
        decisions = iter([
            decision(role="developer"), decision(role="developer"),
            decision(role="reviewer"), decision("finish", ""),
        ])
        prompts = []
        worker_call = 0

        def step(tool, *, path="", content=""):
            return {
                "kind": "proposal", "tool": tool,
                "arguments": {"path": path, "content": content, "old_text": "", "new_text": "",
                              "start_line": None, "max_lines": None},
                "rationale": "Use the bounded host action.",
                "report": {"status": "blocked", "summary": "Action requested.",
                           "artifacts": [], "evidence": [], "next_actions": []},
            }

        def final():
            return {
                "kind": "final", "tool": "none",
                "arguments": {"path": "", "content": "", "old_text": "", "new_text": "",
                              "start_line": None, "max_lines": None},
                "rationale": "The bounded assignment is complete.",
                "report": {"status": "success", "summary": "Verified.", "artifacts": [],
                           "evidence": ["Observed the saved draft."], "next_actions": []},
            }

        def fake_call(prompt, contract, context, timeout):
            nonlocal worker_call
            prompts.append((prompt, contract))
            if contract == "decision":
                return next(decisions)
            if contract == "report":
                return report(evidence=["Reviewed the saved draft."])
            worker_call += 1
            if worker_call == 1:
                return step("write_file", path="draft.txt", content="draft body")
            if worker_call == 2 or worker_call == 3:
                return step("read_file", path="draft.txt")
            if worker_call == 4:
                # This exact write was already completed. The host must reject its replay.
                return step("write_file", path="draft.txt", content="draft body")
            return final()

        with patch.object(backend, "_call", side_effect=fake_call):
            state = Engine(self.agent, self.workspace, backend, write_policy=policy).run(
                "Save and verify a draft without repeating completed writes."
            )

        self.assertEqual("completed", state["status"])
        self.assertEqual("draft body", (self.workspace / "draft.txt").read_text(encoding="utf-8"))
        completed_writes = [entry for entry in state["completed_actions"]
                            if entry.get("tool") == "write_file"]
        self.assertEqual(1, len(completed_writes))
        self.assertEqual("draft.txt", completed_writes[0]["arguments"]["path"])
        self.assertEqual(hashlib.sha256(b"draft body").hexdigest(),
                         completed_writes[0]["arguments"]["content_sha256"])
        self.assertEqual("needs_revision", state["history"][0]["report"]["status"])
        self.assertIn("inspection stopped before completion", state["history"][0]["report"]["summary"].lower())
        self.assertTrue(any("Exact action already completed" in prompt for prompt, _ in prompts))
        self.assertIsNone(state["in_flight"])

    def test_repeated_codex_observation_stops_use_existing_failure_and_step_caps(self):
        self.change_limits(max_failures=2)
        with patch("agentkit.backends.codex_command", return_value=["codex-fixture"]), \
                patch("agentkit.backends._windows_sandbox_selection", return_value=None):
            backend = CodexBackend()
        backend.max_observation_calls = 0
        decisions = iter([decision(role="developer")] * 3)

        def fake_call(prompt, contract, context, timeout):
            if contract == "decision":
                return next(decisions)
            return {
                "kind": "proposal", "tool": "read_file",
                "arguments": {"path": "draft.txt", "content": "", "old_text": "", "new_text": "",
                              "start_line": None, "max_lines": None},
                "rationale": "Inspect the draft.",
                "report": {"status": "blocked", "summary": "Read requested.",
                           "artifacts": [], "evidence": [], "next_actions": []},
            }

        with patch.object(backend, "_call", side_effect=fake_call):
            state = Engine(self.agent, self.workspace, backend,
                           write_policy=WritePolicy(["draft.txt"])).run("Inspect draft")
        self.assertEqual("blocked", state["status"])
        self.assertEqual(2, state["failures"])
        self.assertEqual(2, state["steps"])
        self.assertIsNone(state["in_flight"])
        self.assertEqual(2, sum(record.get("report", {}).get("status") == "needs_revision"
                                for record in state["history"]))

    def test_codex_observation_stops_also_respect_step_cap(self):
        self.change_limits(max_steps=1, max_failures=5)
        with patch("agentkit.backends.codex_command", return_value=["codex-fixture"]), \
                patch("agentkit.backends._windows_sandbox_selection", return_value=None):
            backend = CodexBackend()
        backend.max_observation_calls = 0

        def fake_call(prompt, contract, context, timeout):
            if contract == "decision":
                return decision(role="developer")
            return {
                "kind": "proposal", "tool": "read_file",
                "arguments": {"path": "draft.txt", "content": "", "old_text": "", "new_text": "",
                              "start_line": None, "max_lines": None},
                "rationale": "Inspect the draft.",
                "report": {"status": "blocked", "summary": "Read requested.",
                           "artifacts": [], "evidence": [], "next_actions": []},
            }

        with patch.object(backend, "_call", side_effect=fake_call):
            state = Engine(self.agent, self.workspace, backend,
                           write_policy=WritePolicy(["draft.txt"])).run("Inspect draft")
        self.assertEqual("blocked", state["status"])
        self.assertEqual(1, state["failures"])
        self.assertEqual(1, state["steps"])
        self.assertIn("Step budget", state["summary"])
        self.assertIsNone(state["in_flight"])

    def test_codex_observation_errors_remain_unknown_and_in_flight(self):
        cases = ("transport", "read", "mutation")
        for case in cases:
            with self.subTest(case=case):
                agent = create(self.root / f"agent-{case}", "developer", "cto-dev", "AI_Studioxyz")
                workspace = agent / "workspace"
                with patch("agentkit.backends.codex_command", return_value=["codex-fixture"]), \
                        patch("agentkit.backends._windows_sandbox_selection", return_value=None):
                    backend = CodexBackend()
                def fake_call(prompt, contract, context, timeout):
                    if contract == "decision":
                        return decision(role="developer")
                    if case == "transport":
                        raise TimeoutError("fixture transport timeout")
                    tool = "write_file" if case == "mutation" else "read_file"
                    return {
                        "kind": "proposal", "tool": tool,
                        "arguments": {"path": "draft.txt", "content": "draft" if tool == "write_file" else "",
                                      "old_text": "", "new_text": "", "start_line": None, "max_lines": None},
                        "rationale": "Bounded fixture action.",
                        "report": {"status": "blocked", "summary": "Action requested.",
                                   "artifacts": [], "evidence": [], "next_actions": []},
                    }
                with patch.object(backend, "_call", side_effect=fake_call), \
                        patch.object(backend, "_execute_observation",
                                     side_effect=RuntimeError("fixture read failed")), \
                        patch("agentkit.backends.DeepSeekBackend._run_tool",
                              side_effect=RuntimeError("fixture mutation failed")):
                    state = Engine(
                        agent, workspace, backend, write_policy=WritePolicy(["draft.txt"])
                    ).run("Exercise unknown host action outcomes")
                self.assertEqual("blocked", state["status"])
                self.assertEqual("worker", state["in_flight"]["kind"])

    def test_premature_finish_replans_to_independent_review(self):
        backend = SequenceBackend(
            [decision(), decision("finish", ""), decision(role="reviewer"), decision("finish", "")],
            [report(), report()],
        )
        state = self.run_backend(backend)
        self.assertEqual("completed", state["status"])
        self.assertEqual(2, backend.calls)
        self.assertTrue(state["reviewed"])
        self.assertEqual(1, state["failures"])
        self.assertIn("review", state["history"][1]["completion_rejected"])

    def test_repeated_premature_finish_exhausts_failure_budget_without_execution(self):
        self.change_limits(max_failures=2)
        backend = SequenceBackend([decision("finish", "")] * 5)
        state = self.run_backend(backend)
        self.assertEqual("blocked", state["status"])
        self.assertIn("Failure budget", state["summary"])
        self.assertEqual(2, state["failures"])
        self.assertEqual(2, state["steps"])
        self.assertEqual(0, backend.calls)
        self.assertIsNone(state["in_flight"])

    def test_edit_invalidates_previous_review(self):
        choices = [
            decision(),
            decision(role="reviewer"),
            decision(),
            decision("finish", ""),
        ]
        state = self.run_backend(
            SequenceBackend(choices, [report(), report(), report()])
        )
        self.assertEqual("blocked", state["status"])
        self.assertFalse(state["reviewed"])

    def test_failed_review_invalidates_successful_review(self):
        choices = [
            decision(),
            decision(role="reviewer"),
            decision(role="reviewer"),
            decision("finish", ""),
        ]
        state = self.run_backend(
            SequenceBackend(choices, [report(), report(), report("needs_revision")])
        )
        self.assertEqual("blocked", state["status"])
        self.assertFalse(state["reviewed"])

    def test_unassigned_skill_or_unknown_role_never_executes(self):
        for choice in [
            decision(skills=["customer-response"]),
            decision(role="../../other"),
        ]:
            backend = SequenceBackend([choice])
            state = self.run_backend(backend)
            self.assertEqual("blocked", state["status"])
            self.assertEqual(0, backend.calls)

    def test_invalid_model_json_fails_closed(self):
        choice = decision()
        choice["execute_shell"] = "arbitrary command"
        backend = SequenceBackend([choice])
        state = self.run_backend(backend)
        self.assertEqual("blocked", state["status"])
        self.assertEqual(0, backend.calls)

    def test_artifact_must_exist_and_stay_in_workspace(self):
        internal = self.workspace / ".git" / "config"
        internal.parent.mkdir()
        internal.write_text("secret", encoding="utf-8")
        for artifact in [
            "missing.txt",
            "../agent.json",
            str(self.agent / "agent.json"),
            ".git/config",
        ]:
            value = report()
            value["artifacts"] = [artifact]
            state = self.run_backend(SequenceBackend([decision()], [value]))
            self.assertEqual("blocked", state["status"])
            self.assertIsNotNone(state["in_flight"])

    def test_step_budget_is_enforced(self):
        self.change_limits(max_steps=1)
        state = self.run_backend(
            SequenceBackend([decision(role="researcher")], [report()])
        )
        self.assertEqual("blocked", state["status"])
        self.assertIn("Step budget", state["summary"])

    def test_failure_budget_is_enforced(self):
        self.change_limits(max_failures=1)
        state = self.run_backend(
            SequenceBackend([decision()], [report("needs_revision")])
        )
        self.assertIn("Failure budget", state["summary"])

    def test_manual_feedback_starts_new_failure_epoch_without_erasing_audit(self):
        self.change_limits(max_failures=1)
        state = self.run_backend(
            SequenceBackend([decision()], [report("needs_revision")])
        )
        self.assertEqual("blocked", state["status"])
        self.assertEqual(1, state["failures"])
        resumed = Engine(
            self.agent,
            self.workspace,
            SequenceBackend(
                [decision(role="reviewer"), decision("finish", "")],
                [report()],
            ),
        ).run(
            "",
            run_dir=self.agent / ".runs" / state["run_id"],
            feedback="The blocker was resolved; inspect the fresh evidence.",
        )
        self.assertEqual("completed", resumed["status"])
        self.assertEqual(1, resumed["failures"])
        self.assertTrue(resumed["reviewed"])

    def test_context_budget_blocks_before_worker(self):
        self.change_limits(max_context_chars=1000)
        backend = SequenceBackend([decision()])
        state = self.run_backend(backend)
        self.assertEqual(0, backend.calls)
        self.assertIn("Context budget", state["summary"])

    def test_interrupted_worker_is_not_automatically_replayed(self):
        state = self.run_backend(
            SequenceBackend([decision()], [RuntimeError("simulated crash")])
        )
        folder = self.agent / ".runs" / state["run_id"]
        backend = SequenceBackend([decision("blocked", "")])
        engine = Engine(self.agent, self.workspace, backend)
        with self.assertRaises(ContractError):
            engine.run("", run_dir=folder, feedback="Inspect first")
        resumed = engine.run(
            "",
            run_dir=folder,
            feedback="Inspected output; operation not repeated",
            acknowledge_interruption=True,
        )
        self.assertEqual(2, resumed["steps"])
        self.assertEqual(0, backend.calls)

    def test_completed_run_is_idempotent(self):
        state = self.run_backend(DemoBackend())
        resumed = Engine(self.agent, self.workspace, DemoBackend()).run(
            "", run_dir=self.agent / ".runs" / state["run_id"]
        )
        self.assertEqual(state, resumed)

    def test_missing_resume_path_does_not_start_empty_task(self):
        missing = self.agent / ".runs" / "typo"
        with self.assertRaises(ContractError):
            Engine(self.agent, self.workspace, DemoBackend()).run(
                "", run_dir=missing, feedback="Resume"
            )
        self.assertFalse(missing.exists())

    def test_resume_invalidates_review_before_pause(self):
        choices = [decision(), decision(role="reviewer"), decision("blocked", "")]
        state = self.run_backend(SequenceBackend(choices, [report(), report()]))
        self.assertTrue(state["reviewed"])
        resumed = Engine(
            self.agent, self.workspace, SequenceBackend([decision("finish", "")])
        ).run(
            "",
            run_dir=self.agent / ".runs" / state["run_id"],
            feedback="Workspace inspected after pause",
        )
        self.assertEqual("blocked", resumed["status"])
        self.assertIn("subsequent review", resumed["history"][-1]["completion_rejected"])

    def test_call_gets_remaining_wall_time_budget(self):
        self.change_limits(max_seconds=1, call_timeout=10)
        backend = SequenceBackend([decision("blocked", "")])
        with patch("agentkit.engine.time.monotonic", side_effect=[100.0] + [100.25] * 100), \
             patch.object(backend, "decide", wraps=backend.decide) as call:
            self.run_backend(backend)
            call.assert_called_once()
            self.assertAlmostEqual(call.call_args.args[1], 0.75)

    def test_elapsed_budget_survives_resume(self):
        state = self.run_backend(SequenceBackend([decision("blocked", "")]))
        folder = self.agent / ".runs" / state["run_id"]
        state["elapsed_seconds"] = 9999
        save(folder / "state.json", state)
        resumed = Engine(self.agent, self.workspace, SequenceBackend([])).run(
            "", run_dir=folder, feedback="Attempt resume without resetting time"
        )
        self.assertEqual("blocked", resumed["status"])
        self.assertIn("Wall-time budget", resumed["summary"])

    def test_resume_cannot_cross_company(self):
        state = self.run_backend(SequenceBackend([decision("blocked", "")]))
        cfg = read_json(self.agent / "agent.json")
        cfg["company"] = "Another company"
        save(self.agent / "agent.json", cfg)
        with self.assertRaises(ContractError):
            Engine(self.agent, self.workspace, SequenceBackend([])).run(
                "", run_dir=self.agent / ".runs" / state["run_id"], feedback="x"
            )

    def test_workspace_lock_blocks_second_owner(self):
        with lock(self.workspace / ".agentkit.lock"):
            with self.assertRaises(RuntimeError):
                self.run_backend(DemoBackend())

    def test_skill_bundle_can_be_added_without_python_import(self):
        source = self.root / "example-skill"
        source.mkdir()
        (source / "SKILL.md").write_text(
            "---\nname: example-skill\ndescription: Example task guidance.\n---\nDo the assigned example.\n"
        )
        (source / "skill.py").write_text("raise RuntimeError('must not execute')")
        add_skill(self.agent, source, "developer")
        self.assertIn("example-skill", Catalog(self.agent).roles["developer"]["skills"])

    def test_built_in_skills_can_be_plugged_into_existing_pack(self):
        agent = create(self.root / "assistant", "assistant", "business", "Example Company")
        name = "meeting-brief"
        self.assertIn(name, {entry["name"] for entry in list_skills()["available"]})
        before = Catalog(agent).config
        self.assertEqual((name, "assistant"), enable_skill(agent, None, name=name))
        self.assertEqual((name, "assistant"), enable_skill(agent, None, name=name))
        self.assertEqual(1, list_skills(agent)["assigned"]["assistant"].count(name))
        self.assertEqual((name, "researcher"), enable_skill(agent, "researcher", name=name))

        class CapturingWorker(SequenceBackend):
            def execute(worker, choice, context, timeout):
                self.assertIn("up to three talking points", context["instructions"])
                self.assertNotIn("Stoppbedingung", context["instructions"])
                return super().execute(choice, context, timeout)

        backend = CapturingWorker(
            [decision(role="researcher", skills=[name]), decision("finish", "")],
            [report()],
        )
        self.assertEqual(
            "completed", Engine(agent, agent / "workspace", backend).run("Prepare meeting")["status"]
        )
        with self.assertRaisesRegex(ContractError, "Specify --role"):
            remove_skill(agent, name)
        self.assertEqual(("assistant", False), remove_skill(agent, name, "assistant"))
        self.assertEqual(("researcher", True), remove_skill(agent, name, "researcher"))
        self.assertFalse((agent / ".agents/skills" / name).exists())
        self.assertEqual([name], list_skills(agent)["disabled"])
        self.assertNotIn(name, native_prompt(agent, "Prepare meeting"))
        with self.assertRaises(ContractError):
            Catalog(agent).selected("researcher", [name])
        self.assertEqual(before, Catalog(agent).config)
        self.assertEqual((name, "assistant"), enable_skill(agent, None, name=name))
        self.assertEqual([], list_skills(agent)["disabled"])

    def test_local_skill_survives_unplug_and_replug_without_source(self):
        source = self.root / "local-only"
        source.mkdir()
        (source / "SKILL.md").write_text(
            "---\nname: local-only\ndescription: Local task guidance.\n---\nCheck the output.\n"
        )
        (source / "reference.txt").write_text("Local source material")
        self.assertEqual("local-only", add_skill(self.agent, source, "developer"))
        remove_skill(self.agent, "local-only")
        (source / "reference.txt").write_text("New source, not automatically imported")
        enable_skill(self.agent, "developer", name="local-only")
        self.assertEqual(
            "Local source material",
            (self.agent / ".agents/skills/local-only/reference.txt").read_text(),
        )
        with self.assertRaises(ContractError):
            add_skill(self.agent, source, "developer")

    def test_failed_skill_storage_leaves_config_and_bundles_unchanged(self):
        before = Catalog(self.agent).config
        with patch("agentkit.scaffold.save", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                enable_skill(self.agent, "developer", name="inbox-triage")
            self.assertFalse((self.agent / ".agents/skills/inbox-triage").exists())
            with self.assertRaises(OSError):
                remove_skill(self.agent, "implement-feature")
            self.assertTrue((self.agent / ".agents/skills/implement-feature/SKILL.md").is_file())
        self.assertEqual(before, Catalog(self.agent).config)

    def test_unknown_ambiguous_and_core_skill_changes_are_rejected(self):
        target = create(self.root / "mixed", "developer", "mixed", "Example Company",
                        roles=["developer", "marketing", "reviewer"])
        with self.assertRaisesRegex(ContractError, "Specify --role"):
            enable_skill(target, None, name="meeting-brief")
        with self.assertRaisesRegex(ContractError, "Unknown skill"):
            enable_skill(self.agent, "developer", name="not-a-skill")
        with self.assertRaisesRegex(ContractError, "part of the agent core"):
            remove_skill(self.agent, "dynamic-workflow")
        with self.assertRaises(ContractError):
            enable_skill(self.agent, "developer", name="../escape")

    def test_malformed_frontmatter_and_yaml_objects_are_rejected(self):
        path = self.root / "bad-skill" / "SKILL.md"
        path.parent.mkdir()
        for text in [
            "missing",
            "---\nname: bad-skill\n---\nBody",
            "---\n!!python/object:os.PathLike {}\n---\nBody",
        ]:
            path.write_text(text)
            with self.assertRaises(ContractError):
                skill_metadata(path)

    def test_vendor_skill_matches_pinned_hash_and_includes_license(self):
        folder = LIBRARY / "skills/verification-before-completion"
        source = read_json(folder / "UPSTREAM.json")
        self.assertEqual(
            source["sha256"],
            hashlib.sha256((folder / "SKILL.md").read_bytes()).hexdigest(),
        )
        self.assertIn("MIT License", (folder / "LICENSE").read_text())

    def test_paperclip_company_and_owner_boundaries(self):
        issue = {
            "id": "i1",
            "title": "Fix",
            "companyId": "c1",
            "assigneeAgentId": "a1",
            "status": "todo",
        }
        self.assertIn("Fix", issue_to_task(issue, company_id="c1", agent_id="a1"))
        for company, agent in [("c2", "a1"), ("c1", "a2")]:
            with self.assertRaises(ContractError):
                issue_to_task(issue, company_id=company, agent_id=agent)
        self.assertEqual(
            "blocked",
            result_to_update({"status": "blocked", "run_id": "r", "summary": "x"})[
                "status"
            ],
        )

    def test_native_prompt_uses_explicit_portable_skill_paths(self):
        text = native_prompt(self.agent, "Research the current repository")
        self.assertIn("dynamic-workflow/SKILL.md", text.replace("\\", "/"))
        self.assertIn("Python engine is not running", text)

    def test_deepseek_backend_requires_local_api_key(self):
        with self.assertRaises(ContractError):
            DeepSeekBackend(api_key="")._call("{}", "decision", {}, 5)

    def test_deepseek_prompts_do_not_disclose_the_host_workspace_path(self):
        backend = DeepSeekBackend(api_key="test-only-key")
        context = {
            "workspace": str(self.workspace),
            "history": [{"artifact": str(self.workspace / "private.txt")}],
            "request_approval": lambda *_: None,
        }
        with patch.object(backend, "_call", return_value=decision()) as call:
            backend.decide(context, 5)
        planner_prompt = call.call_args.args[0]
        self.assertNotIn(str(self.workspace), planner_prompt)
        self.assertIn("<assigned-workspace>", planner_prompt)
        self.assertNotIn("request_approval", planner_prompt)

        with patch.object(backend, "_call", return_value=report()) as call:
            backend.execute(decision(), context, 5)
        worker_prompt = call.call_args.args[0]
        self.assertNotIn(str(self.workspace), worker_prompt)
        self.assertIn("<assigned-workspace>", worker_prompt)

    def test_deepseek_backend_rejects_unsafe_provider_urls(self):
        for base_url in (
            "http://api.deepseek.com",
            "file:///tmp/provider",
            "https://user:secret@api.deepseek.com",
            "https://api.deepseek.com?redirect=https://evil.example",
            "https://api.deepseek.com?",
            "https://api.deepseek.com/#fragment",
            "https://api.deepseek.com#",
            "https://[::1",
        ):
            with self.subTest(base_url=base_url), self.assertRaises(ContractError):
                DeepSeekBackend(api_key="test-only-key", base_url=base_url)

        backend = DeepSeekBackend(
            api_key="test-only-key", base_url="https://provider.example/v1/"
        )
        self.assertEqual("https://provider.example/v1", backend.base_url)

    def test_deepseek_backend_rejects_redirects_before_forwarding_credentials(self):
        class Response:
            closed = False

            def close(self):
                self.closed = True

        response = Response()
        with self.assertRaisesRegex(ContractError, "redirects are not allowed"):
            _NoProviderRedirect().redirect_request(
                None, response, 302, "Found", {}, "https://evil.example/collect"
            )
        self.assertTrue(response.closed)

    def test_deepseek_backend_parses_structured_response_without_persisting_key(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "action": "blocked",
                                            "role": "",
                                            "skills": [],
                                            "task": "Missing evidence",
                                            "reason": "The test fixture is intentionally blocked.",
                                        }
                                    )
                                }
                            }
                        ]
                    }
                ).encode("utf-8")

        class Opener:
            def open(self, request, timeout):
                self.request = request
                self.timeout = timeout
                return Response()

        opener = Opener()
        with patch(
            "agentkit.backends.urllib.request.build_opener", return_value=opener
        ) as build_opener:
            result = DeepSeekBackend(api_key="test-only-key")._call(
                "Return a blocked decision as JSON.", "decision", {}, 5
            )

        self.assertEqual("blocked", result["action"])
        request = opener.request
        self.assertIsInstance(build_opener.call_args.args[0], _NoProviderRedirect)
        self.assertEqual("Bearer test-only-key", request.get_header("Authorization"))
        self.assertIn("response_format", request.data.decode("utf-8"))

    def test_deepseek_backend_accepts_json_markdown_wrapper(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "content": "```json\n"
                                    + json.dumps(
                                        {
                                            "action": "blocked",
                                            "role": "",
                                            "skills": [],
                                            "task": "Wrapped response",
                                            "reason": "The wrapper is tolerated.",
                                        }
                                    )
                                    + "\n```"
                                }
                            }
                        ]
                    }
                ).encode("utf-8")

        class Opener:
            def open(self, request, timeout):
                return Response()

        with patch("agentkit.backends.urllib.request.build_opener", return_value=Opener()):
            result = DeepSeekBackend(api_key="test-only-key")._call(
                "Return a blocked decision as JSON.", "decision", {}, 5
            )

        self.assertEqual("blocked", result["action"])

    def test_deepseek_backend_parses_wrapped_tool_arguments(self):
        self.assertEqual(
            {"path": "README.md"},
            DeepSeekBackend._parse_structured_content('```json\n{"path": "README.md"}\n```'),
        )

    def test_deepseek_backend_accepts_python_literal_tool_arguments(self):
        self.assertEqual(
            {"path": "README.md"},
            DeepSeekBackend._parse_tool_arguments("{'path': 'README.md'}"),
        )

    def test_deepseek_workspace_reader_falls_back_to_cp1252(self):
        path = self.workspace / "legacy.txt"
        path.write_bytes("Prüfung: Maßnahme".encode("cp1252"))
        result = DeepSeekBackend(api_key="test-only-key")._run_tool(
            "read_file", {"path": "legacy.txt"}, {"workspace": str(self.workspace)}, 5
        )
        self.assertEqual("Prüfung: Maßnahme", result)

    def test_deepseek_edit_file_requires_one_exact_match(self):
        path = self.workspace / "target.txt"
        path.write_text("alpha\nbeta\n", encoding="utf-8")
        result = DeepSeekBackend(api_key="test-only-key")._run_tool(
            "edit_file",
            {"path": "target.txt", "old_text": "beta", "new_text": "gamma"},
            {"workspace": str(self.workspace), "sandbox": "workspace-write"},
            5,
        )
        self.assertIn('"edited": "target.txt"', result)
        self.assertEqual("alpha\ngamma\n", path.read_text(encoding="utf-8"))

    def test_edit_preserves_crlf_and_rejects_ambiguous_matches(self):
        path = self.workspace / "target.txt"
        backend = DeepSeekBackend(api_key="test-only-key")
        context = {"workspace": str(self.workspace), "sandbox": "workspace-write"}
        path.write_bytes(b"alpha\r\nbeta\r\n")
        result = backend._run_tool("edit_file", {
            "path": "target.txt", "old_text": "alpha\nbeta\n", "new_text": "alpha\ngamma\n"
        }, context, 5)
        self.assertIn('"edited"', result)
        self.assertEqual(b"alpha\r\ngamma\r\n", path.read_bytes())
        original = b"beta\r\nbeta\r\n"
        path.write_bytes(original)
        result = backend._run_tool("edit_file", {
            "path": "target.txt", "old_text": "beta\n", "new_text": "gamma\n"
        }, context, 5)
        self.assertIn("edit_requires_one_match", result)
        self.assertEqual(original, path.read_bytes())

    def test_mixed_newline_edit_recovers_with_single_line_span(self):
        path = self.workspace / "target.py"
        original = b"def value():\n    return 1\r\n"
        path.write_bytes(original)
        backend = DeepSeekBackend(api_key="test-only-key")
        context = {"workspace": str(self.workspace), "sandbox": "workspace-write"}
        result = backend._run_tool("edit_file", {
            "path": "target.py", "old_text": "def value():\n    return 1\n",
            "new_text": "def value():\n    return 2\n",
        }, context, 5)
        self.assertIn("preferably without newlines", result)
        self.assertEqual(original, path.read_bytes())
        result = backend._run_tool("edit_file", {
            "path": "target.py", "old_text": "return 1", "new_text": "return 2",
        }, context, 5)
        self.assertIn('"edited"', result)
        self.assertEqual(b"def value():\n    return 2\r\n", path.read_bytes())

    def test_deepseek_refuses_large_existing_file_rewrite(self):
        path = self.workspace / "large.py"
        path.write_text("x" * 2_000, encoding="utf-8")
        result = DeepSeekBackend(api_key="test-only-key")._run_tool(
            "write_file",
            {"path": "large.py", "content": "short"},
            {"workspace": str(self.workspace), "sandbox": "workspace-write"},
            5,
        )
        self.assertIn("refusing_large_file_rewrite", result)
        self.assertEqual(2_000, path.stat().st_size)

    def test_deepseek_pytest_prefers_workspace_src(self):
        source_root = self.workspace / "src"
        source_root.mkdir()
        test_path = self.workspace / "tests" / "test_smoke.py"
        test_path.parent.mkdir()
        test_path.write_text("def test_ok(): pass\n", encoding="utf-8")
        completed = (0, "1 passed", "")
        with patch("agentkit.backends._process_result", return_value=completed) as run:
            DeepSeekBackend(api_key="test-only-key")._run_tool(
                "run_pytest",
                {"path": "tests/test_smoke.py"},
                {"workspace": str(self.workspace), "sandbox": "workspace-write"},
                5,
            )
        env = run.call_args.kwargs["env"]
        self.assertEqual("1", env["PYTHONDONTWRITEBYTECODE"])
        self.assertEqual(
            ["-p", "no:cacheprovider", "--", str(test_path.resolve())],
            run.call_args.args[0][-4:],
        )
        self.assertEqual(
            source_root.resolve(), Path(env["PYTHONPATH"].split(os.pathsep)[0]).resolve()
        )

    def test_pytest_subprocess_does_not_inherit_server_secrets(self):
        path = self.workspace / "test_environment.py"
        path.write_text(
            "import os\ndef test_environment():\n"
            "    assert 'DEEPSEEK_API_KEY' not in os.environ\n"
            "    assert 'UNRELATED_PRIVATE_TOKEN' not in os.environ\n"
            "    assert 'OPENAI_API_KEY' not in os.environ\n", encoding="utf-8")
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "probe-secret", "UNRELATED_PRIVATE_TOKEN": "other-secret", "OPENAI_API_KEY": "openai-secret"}):
            result = json.loads(DeepSeekBackend(api_key="probe-secret")._run_tool(
                "run_pytest", {"path": path.name},
                {"workspace": str(self.workspace), "sandbox": "workspace-write"}, 15))
        self.assertEqual(0, result["exit_code"], result)

    def test_resume_rejects_external_directory_and_mismatched_identity(self):
        state = self.run_backend(DemoBackend())
        external = self.root / "external"
        external.mkdir()
        save(external / "state.json", state)
        engine = Engine(self.agent, self.workspace, DemoBackend())
        with self.assertRaises(ContractError):
            engine.run("", run_dir=external, feedback="resume")
        folder = self.agent / ".runs" / state["run_id"]
        state["run_id"] = "0" * 32
        save(folder / "state.json", state)
        with self.assertRaises(ContractError):
            engine.run("", run_dir=folder, feedback="resume")

    def test_codex_adapter_uses_schema_stdin_and_role_sandbox(self):
        with patch("agentkit.backends.codex_command", return_value=["codex"]), patch(
            "agentkit.backends._windows_sandbox_selection", return_value="unelevated"
        ):
            backend = CodexBackend()
        ctx = {"workspace": str(self.workspace), "sandbox": "read-only"}

        def fake_run(args, prompt, cwd, timeout, *, capture_console_output=True):
            self.assertEqual("-", args[-1])
            self.assertEqual("read-only", args[args.index("--sandbox") + 1])
            self.assertIn("--output-schema", args)
            self.assertFalse(capture_console_output)
            Path(args[args.index("--output-last-message") + 1]).write_text(
                json.dumps(report()), encoding="utf-8"
            )
            return ""

        with patch("agentkit.backends.run_process", side_effect=fake_run):
            self.assertEqual(
                "success", backend._call("Task", "report", ctx, 5)["status"]
            )

    def test_process_timeout_and_nonzero_exit(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            run_process(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                "",
                self.workspace,
                0.1,
            )
        with self.assertRaises(RuntimeError):
            run_process(
                [sys.executable, "-c", "raise SystemExit(7)"], "", self.workspace, 5
            )

    def test_codex_planner_delegates_through_returned_json(self):
        with patch("agentkit.backends.codex_command", return_value=["codex"]), patch(
            "agentkit.backends._windows_sandbox_selection", return_value="unelevated"
        ):
            backend = CodexBackend()
        with patch.object(backend, "_call", return_value=decision()) as call:
            backend.decide({"workspace": str(self.workspace)}, 5)
        prompt = call.call_args.args[0]
        self.assertIn('"action":"delegate"', prompt)
        self.assertIn("No dispatcher tool is required", prompt)
        self.assertIn("host consumes your returned JSON", prompt)

    def test_codex_disables_native_planner_shell_and_nested_agents(self):
        with patch("agentkit.backends.codex_command", return_value=["codex"]), patch(
            "agentkit.backends._windows_sandbox_selection", return_value="unelevated"
        ):
            backend = CodexBackend()
        captured = []
        def fake_run(args, prompt, cwd, timeout, *, capture_console_output=True):
            captured.append(args)
            self.assertFalse(capture_console_output)
            value = decision() if prompt == "plan" else report()
            Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(value), encoding="utf-8")
            return ""
        with patch("agentkit.backends.run_process", side_effect=fake_run):
            backend._call("plan", "decision", {"workspace": str(self.workspace)}, 5)
            backend._call("work", "report", {"workspace": str(self.workspace), "sandbox": "workspace-write"}, 5)
        planner, worker = [
            {args[i + 1] for i, value in enumerate(args[:-1]) if value == "--disable"}
            for args in captured
        ]
        self.assertIn("shell_tool", planner)
        self.assertNotIn("shell_tool", worker)
        self.assertIn("multi_agent", planner)
        self.assertIn("multi_agent", worker)

    def test_process_output_is_bounded_while_subprocess_runs(self):
        command = (
            "import sys; "
            "sys.stdout.buffer.write(b'x' * 2100000); sys.stdout.buffer.flush()"
        )
        with self.assertRaisesRegex(ContractError, "capture limit"):
            run_process([sys.executable, "-c", command], "", self.workspace, 5)

        combined_command = (
            "import sys; "
            "sys.stdout.buffer.write(b'x' * 1100000); "
            "sys.stderr.buffer.write(b'y' * 950000); "
            "sys.stdout.flush(); sys.stderr.flush()"
        )
        with self.assertRaisesRegex(ContractError, "capture limit"):
            run_process(
                [sys.executable, "-c", combined_command], "", self.workspace, 5
            )

    def test_process_capture_returns_complete_single_stream_under_combined_limit(self):
        size = 1_100_000
        cases = (
            ("stdout", "sys.stdout.buffer.write(b'x' * 1100000)"),
            ("stderr", "sys.stderr.buffer.write(b'y' * 1100000)"),
        )
        for expected_stream, write_statement in cases:
            with self.subTest(stream=expected_stream):
                command = f"import sys; {write_statement}; sys.stdout.flush(); sys.stderr.flush()"
                returncode, stdout, stderr = _process_result(
                    [sys.executable, "-c", command], "", self.workspace, 5
                )
                self.assertEqual(0, returncode)
                captured = stdout if expected_stream == "stdout" else stderr
                other = stderr if expected_stream == "stdout" else stdout
                self.assertEqual(size, len(captured))
                self.assertTrue(captured.endswith("x" if expected_stream == "stdout" else "y"))
                self.assertEqual("", other)

    def test_process_closes_first_capture_file_if_second_allocation_fails(self):
        class CaptureFile:
            closed = False

            def close(self):
                self.closed = True

        first = CaptureFile()
        with patch("agentkit.backends.tempfile.TemporaryFile", side_effect=[first, OSError("allocation failed")]):
            with self.assertRaisesRegex(OSError, "allocation failed"):
                _process_result([sys.executable, "-c", "pass"], "", self.workspace, 5)
        self.assertTrue(first.closed)

    def _codex_cli_fixture(self, code):
        backend = CodexBackend.__new__(CodexBackend)
        backend.command = [sys.executable, "-c", code]
        backend.model = None
        backend.windows_sandbox = None
        return backend

    def test_codex_discards_large_console_progress_and_reads_bounded_result_file(self):
        payload = json.dumps(decision()).replace("\\", "\\\\").replace("'", "\\'")
        code = (
            "import pathlib,sys; "
            f"pathlib.Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text('{payload}'); "
            "sys.stdout.write('progress-' * 300000); sys.stdout.flush()"
        )
        backend = self._codex_cli_fixture(code)
        result = backend._call("Task", "decision", {"workspace": str(self.workspace)}, 5)
        self.assertEqual(decision(), result)
        self.assertNotIn("progress", json.dumps(result))

    def test_codex_missing_or_oversized_result_file_fails_closed_after_discarding_console(self):
        codes = (
            "import sys; sys.stdout.write('progress-' * 300000); sys.stdout.flush()",
            "import pathlib,sys; pathlib.Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text('x' * 200001); sys.stdout.write('progress-' * 300000)",
        )
        for code in codes:
            with self.subTest(code=code[:20]), self.assertRaisesRegex(
                ContractError, "Missing or oversized structured backend response"
            ):
                self._codex_cli_fixture(code)._call(
                    "Task", "decision", {"workspace": str(self.workspace)}, 5
                )

    def test_codex_nonzero_exit_discards_chatty_output_and_keeps_generic_private_error(self):
        code = (
            "import sys; sys.stdout.write('PUBLIC-PROGRESS-' * 150000); "
            "sys.stderr.write('PRIVATE-ERROR-SENTINEL'); sys.exit(7)"
        )
        with self.assertRaises(RuntimeError) as raised:
            self._codex_cli_fixture(code)._call(
                "Task", "decision", {"workspace": str(self.workspace)}, 5
            )
        self.assertIn("Raw output is not logged", str(raised.exception))
        self.assertNotIn("PRIVATE-ERROR-SENTINEL", str(raised.exception))
        self.assertNotIn("PUBLIC-PROGRESS", str(raised.exception))

    def test_codex_discarded_console_path_preserves_timeout_and_process_tree_kill(self):
        code = (
            "import sys,time; sys.stdout.write('progress-' * 300000); "
            "sys.stdout.flush(); time.sleep(30)"
        )
        real_popen = subprocess.Popen
        processes = []

        def capture_popen(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            processes.append(process)
            return process

        with patch("agentkit.backends.subprocess.Popen", side_effect=capture_popen):
            with self.assertRaises(subprocess.TimeoutExpired):
                self._codex_cli_fixture(code)._call(
                    "Task", "decision", {"workspace": str(self.workspace)}, 0.2
                )
        self.assertGreaterEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].poll())

    def test_readonly_deepseek_tools_cannot_modify_or_execute_workspace(self):
        backend = DeepSeekBackend(api_key="test-only-key")
        target = self.workspace / "target.txt"
        target.write_text("original")
        for sandbox in (None, "read-only"):
            for name in ("write_file", "edit_file", "run_pytest"):
                with self.subTest(sandbox=sandbox, tool=name), self.assertRaises(ContractError):
                    backend._run_tool(name, {"path": "target.txt", "content": "changed", "old_text": "original", "new_text": "changed"}, {"workspace": str(self.workspace), "sandbox": sandbox}, 5)
        self.assertEqual("original", target.read_text())
        self.assertEqual({"read_file", "list_files"}, {s["function"]["name"] for s in backend._tool_specs()})

    def test_deepseek_batch_cannot_exceed_tool_budget(self):
        backend = DeepSeekBackend(api_key="test-only-key")
        backend.max_tool_calls = 1
        calls = [{"id": str(i), "function": {"name": "list_files", "arguments": "{}"}} for i in range(2)]
        with patch.object(backend, "_chat", return_value={"tool_calls": calls}), patch.object(backend, "_run_tool", return_value="[]") as run:
            with self.assertRaisesRegex(ContractError, "limit exhausted"):
                backend._call("Task", "report", {"workspace": str(self.workspace)}, 5)
        self.assertEqual(1, run.call_count)

    def test_deepseek_expired_tool_cannot_write(self):
        with self.assertRaisesRegex(ContractError, "deadline"):
            DeepSeekBackend(api_key="test-only-key")._run_tool("write_file", {"path": "late.txt", "content": "late"}, {"workspace": str(self.workspace), "sandbox": "workspace-write"}, 0)
        self.assertFalse((self.workspace / "late.txt").exists())

    def test_deepseek_test_process_preserves_timeout_and_isolates_path_argument(self):
        target = self.workspace / "--help"
        target.mkdir()
        with patch("agentkit.backends._process_result", return_value=(1, "failure", "details")) as run:
            result = DeepSeekBackend(api_key="test-only-key")._run_tool("run_pytest", {"path": "--help"}, {"workspace": str(self.workspace), "sandbox": "workspace-write"}, 0.25)
        self.assertEqual(0.25, run.call_args.args[3])
        self.assertEqual(
            ["-p", "no:cacheprovider", "--", str(target.resolve())],
            run.call_args.args[0][-4:],
        )
        self.assertEqual(1, json.loads(result)["exit_code"])

    def test_deepseek_cannot_overwrite_coordination_files(self):
        for path in (".agentkit.lock", ".runs/run/state.json", "nested/.lock",
                     ".git/config", ".GIT/hooks/post-checkout", ".pytest_cache/state",
                     "nested/__pycache__/payload.pyc"):
            with self.subTest(path=path), self.assertRaisesRegex(ContractError, "coordination"):
                DeepSeekBackend(api_key="test-only-key")._run_tool("write_file", {"path": path, "content": "bad"}, {"workspace": str(self.workspace), "sandbox": "workspace-write"}, 5)

    def test_deepseek_allows_safe_relative_path_under_internal_named_ancestor(self):
        workspace = self.root / ".runs" / "workspace"
        workspace.mkdir(parents=True)
        result = DeepSeekBackend(api_key="test-only-key")._run_tool(
            "write_file", {"path": "safe.txt", "content": "safe"},
            {"workspace": str(workspace), "sandbox": "workspace-write"}, 5,
        )
        self.assertIn('"written": "safe.txt"', result)
        self.assertEqual("safe", (workspace / "safe.txt").read_text())

    @unittest.skipUnless(os.name == "nt", "Windows path aliases only")
    def test_deepseek_rejects_windows_ads_and_reserved_device_paths(self):
        for path in ("safe.txt:stream", "NUL", "nested/COM1.txt", "trailing. "):
            with self.subTest(path=path), self.assertRaises(ContractError):
                DeepSeekBackend(api_key="test-only-key")._run_tool(
                    "write_file", {"path": path, "content": "bad"},
                    {"workspace": str(self.workspace), "sandbox": "workspace-write"}, 5)

    @unittest.skipUnless(os.name == "nt", "Windows 8.3 aliases only")
    def test_deepseek_rejects_short_aliases_for_internal_paths(self):
        import ctypes

        internal = self.workspace / ".git"
        internal.mkdir()
        (internal / "config").write_text("credential = secret", encoding="utf-8")
        buffer = ctypes.create_unicode_buffer(32_768)
        length = ctypes.windll.kernel32.GetShortPathNameW(
            str(internal), buffer, len(buffer)
        )
        if not length or length >= len(buffer):
            self.skipTest("Windows short names are unavailable")
        alias = Path(buffer.value).name
        if alias.casefold() == ".git":
            self.skipTest("8.3 alias generation is disabled on this volume")
        backend = DeepSeekBackend(api_key="test-only-key")
        context = {"workspace": str(self.workspace), "sandbox": "workspace-write"}
        # Refused reads come back as an observation, without content; refused writes raise.
        for tool, arguments in (("read_file", {"path": f"{alias}/config"}), ("list_files", {"path": alias})):
            with self.subTest(tool=tool):
                result = backend._run_tool(tool, arguments, context, 5)
                self.assertEqual("path_not_allowed", json.loads(result)["error"])
                self.assertNotIn("secret", result)
        with self.assertRaises(ContractError):
            backend._run_tool("write_file", {"path": f"{alias}/new", "content": "bad"}, context, 5)

    def test_tool_results_name_paths_the_tools_accept_again(self):
        # Real-model eval 2026-11-29: list_files answered "quellen\\x.md" on Windows and
        # read_file then rejected that exact path, so the run blocked.
        (self.workspace / "quellen").mkdir()
        (self.workspace / "quellen" / "auszug.md").write_text("Art. 50", encoding="utf-8")
        backend = DeepSeekBackend(api_key="test-only-key")
        context = {"workspace": str(self.workspace), "sandbox": "workspace-write"}
        listed = json.loads(backend._run_tool("list_files", {"path": "quellen"}, context, 5))
        paths = [entry["path"] for entry in (listed["entries"] if isinstance(listed, dict) else listed)]
        self.assertIn("quellen/auszug.md", paths)
        self.assertIn("Art. 50", backend._run_tool("read_file", {"path": paths[0]}, context, 5))
        written = json.loads(backend._run_tool(
            "write_file", {"path": "quellen/neu.md", "content": "x"}, context, 5))
        self.assertEqual(written["written"], "quellen/neu.md")

    @unittest.skipUnless(os.name == "nt", "Windows 8.3 aliases only")
    def test_action_replay_identity_canonicalizes_case_and_short_aliases(self):
        import ctypes

        directory = self.workspace / "Long Replay Directory"
        directory.mkdir()
        buffer = ctypes.create_unicode_buffer(32_768)
        length = ctypes.windll.kernel32.GetShortPathNameW(
            str(directory), buffer, len(buffer)
        )
        if not length or length >= len(buffer):
            self.skipTest("Windows short names are unavailable")
        alias = Path(buffer.value).name
        if alias.casefold() == directory.name.casefold():
            self.skipTest("8.3 alias generation is disabled on this volume")
        variants = (
            ("write_file", {"content": "x"}),
            ("edit_file", {"old_text": "a", "new_text": "b"}),
            ("run_pytest", {}),
        )
        for tool, extra in variants:
            long_arguments = {
                "path": f"{directory.name}/Result.PY", **extra,
            }
            alias_arguments = {"path": f"{alias}/RESULT.py", **extra}
            with self.subTest(tool=tool):
                self.assertNotEqual(
                    action_digest(tool, long_arguments),
                    action_digest(tool, alias_arguments),
                )
                self.assertEqual(
                    replay_action_digest(tool, long_arguments, self.workspace),
                    replay_action_digest(tool, alias_arguments, self.workspace),
                )

    def test_new_run_id_is_bound_and_cannot_overwrite_checkpoint(self):
        run_id = "a" * 32
        engine = Engine(self.agent, self.workspace, DemoBackend())
        state = engine.run("Demo", new_run_id=run_id)
        self.assertEqual(run_id, state["run_id"])
        self.assertTrue((self.agent / ".runs" / run_id / "state.json").is_file())
        with self.assertRaisesRegex(ContractError, "already has a checkpoint"):
            engine.run("Other task", new_run_id=run_id)
        for invalid in ("../outside", "g" * 32, "A" * 32):
            with self.assertRaises(ContractError):
                engine.run("Demo", new_run_id=invalid)


if __name__ == "__main__":
    unittest.main()
