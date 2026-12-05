from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentkit.contracts import ContractError
from agentkit.wake_queue import WakeQueue, parse_due


class WakeQueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pack = Path(tmp.name).resolve()
        (self.pack / "agent.json").write_text("{}", encoding="utf-8")
        self.queue = WakeQueue(self.pack)

    def test_idle_uses_zero_dispatches_and_no_outbox(self):
        self.assertEqual(self.queue.tick(None), {"state": "idle", "recovered": 0})
        self.assertEqual(self.queue.status(), {"counts": {}, "timers": [], "outbox": []})

    def test_manual_idempotency_binds_exact_input_across_instances(self):
        first = self.queue.enqueue("one", "self-only task")
        duplicate = WakeQueue(self.pack).enqueue("one", "self-only task")
        self.assertEqual(first["run_id"], duplicate["run_id"])
        self.assertTrue(duplicate["duplicate"])
        with self.assertRaisesRegex(ContractError, "different input"):
            self.queue.enqueue("one", "different task")
        with self.assertRaises(ContractError):
            self.queue.enqueue("x", "ä" * 4097)

    def test_recurring_timer_coalesces_missed_occurrences_and_can_be_cancelled(self):
        self.queue.schedule("test", 100, "timer task", 60)
        self.assertEqual(self.queue.tick(None, now=99)["state"], "idle")
        timer = self.queue.tick(lambda task, _: "completed", now=640)
        self.assertEqual(timer["state"], "completed")
        self.assertEqual(self.queue.status()["timers"][0]["next_due"], 700)
        self.assertEqual(self.queue.tick(None, now=640)["state"], "idle")
        self.assertTrue(self.queue.cancel("test")["cancelled"])
        self.assertEqual(self.queue.tick(None, now=800)["state"], "idle")
        self.assertEqual(len(self.queue.status()["outbox"]), 1)

    def test_backlog_keeps_only_one_pending_event_per_timer(self):
        self.queue.enqueue("first", "manual")
        self.queue.enqueue("second", "manual")
        self.queue.schedule("recurring", 100, "timer", 60)
        calls = []
        def dispatch(task, run_id):
            calls.append(task)
            return "completed"
        for moment in (100, 160, 220):
            self.queue.tick(dispatch, now=moment)
        self.assertEqual(calls, ["manual", "manual", "timer"])
        self.assertEqual(self.queue.tick(None, now=220)["state"], "idle")

    def test_one_shot_is_persistent_and_not_rearmed_by_duplicate_registration(self):
        self.queue.schedule("test", 100, "timer task")
        result = WakeQueue(self.pack).tick(lambda task, _: "awaiting_approval", now=100)
        self.assertEqual(result["state"], "awaiting_approval")
        self.assertIsNone(self.queue.schedule("test", 100, "timer task")["next_due"])
        with self.assertRaises(ContractError):
            self.queue.schedule("test", 120, "timer task")
        self.assertEqual(self.queue.tick(None, now=120)["state"], "idle")
        self.assertEqual(self.queue.status()["outbox"],
                         [{"run_id": result["run_id"], "state": "awaiting_approval"}])
        self.assertNotIn("timer task", json.dumps(self.queue.status()))

    def test_promotion_rolls_back_event_and_timer_together(self):
        self.queue.schedule("test", 100, "timer task")
        insert = self.queue._insert
        def fail_after_insert(*args):
            insert(*args)
            raise RuntimeError("interrupted during timer promotion")
        with patch.object(self.queue, "_insert", side_effect=fail_after_insert):
            with self.assertRaises(RuntimeError):
                self.queue.tick(None, now=100)
        self.assertEqual(self.queue.status()["timers"][0]["next_due"], 100)
        self.assertEqual(self.queue.status()["counts"], {})
        self.assertEqual(self.queue.tick(lambda *_: "completed", now=100)["state"], "completed")
        self.assertEqual(self.queue.tick(None, now=100)["state"], "idle")

    def test_unknown_crash_is_not_replayed(self):
        run_id = self.queue.enqueue("one", "maybe already acted")["run_id"]
        with self.assertRaises(KeyboardInterrupt):
            self.queue.tick(lambda *_: self._interrupt())
        self.assertEqual(WakeQueue(self.pack).tick(None), {"state": "idle", "recovered": 1, "attention": 1})
        self.assertEqual(self.queue.status()["outbox"],
                         [{"run_id": run_id, "state": "needs_attention"}])
        self.assertEqual(self.queue.tick(None)["recovered"], 0)

    @staticmethod
    def _interrupt():
        raise KeyboardInterrupt

    def test_completed_checkpoint_survives_worker_crash_before_queue_ack(self):
        run_id = self.queue.enqueue("one", "completed before crash")["run_id"]
        def dispatch(_, received):
            self.assertEqual(received, run_id)
            path = self.pack / ".runs" / run_id / "state.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"status":"completed"}', encoding="utf-8")
            self._interrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.queue.tick(dispatch)
        self.assertEqual(WakeQueue(self.pack).tick(None)["recovered"], 1)
        self.assertEqual(self.queue.status()["outbox"],
                         [{"run_id": run_id, "state": "completed"}])

    def test_enqueue_remains_available_but_second_worker_is_locked(self):
        opened, release = threading.Event(), threading.Event()
        self.queue.enqueue("first", "first")
        def dispatch(_, __):
            opened.set()
            if not release.wait(5):
                raise TimeoutError
            return "completed"
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(self.queue.tick, dispatch)
            try:
                self.assertTrue(opened.wait(5))
                other = WakeQueue(self.pack)
                self.assertFalse(other.enqueue("second", "second")["duplicate"])
                with self.assertRaisesRegex(RuntimeError, "already in use"):
                    other.tick(None)
            finally:
                release.set()
            self.assertEqual(worker.result()["state"], "completed")
        self.assertEqual(self.queue.status()["counts"], {"completed": 1, "pending": 1})

    def test_due_requires_explicit_offset(self):
        with self.assertRaises(ContractError):
            parse_due("2026-12-05T19:00:00")
        self.assertEqual(parse_due("2026-12-05T19:00:00+01:00"),
                         parse_due("2026-12-05T18:00:00Z"))


class AwakeCommandTest(unittest.TestCase):
    def test_offline_demo_through_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "demo-agent"

            def cli(*args):
                result = subprocess.run(
                    [sys.executable, "-m", "agentkit", *args],
                    check=True, text=True, encoding="utf-8", capture_output=True, timeout=30
                )
                return json.loads(result.stdout)

            def awake(*args):
                return cli("awake", "--agent", str(pack), *args)

            cli("init", str(pack), "--profile", "developer", "--name", "demo-agent")
            self.assertTrue(cli("validate", "--agent", str(pack))["valid"])
            self.assertIn(".agentkit-awake/", (pack / ".gitignore").read_text(encoding="utf-8"))
            inserted = awake("enqueue", "demo", "--task", "Run the offline acceptance demo.")
            self.assertEqual(awake("tick")["state"], "completed")
            self.assertEqual(awake("status")["outbox"],
                             [{"run_id": inserted["run_id"], "state": "completed"}])
            self.assertTrue((pack / ".runs" / inserted["run_id"] / "state.json").is_file())
            self.assertEqual(awake("tick")["state"], "idle")
