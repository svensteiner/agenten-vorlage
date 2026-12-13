"""Independent, local benchmark paths. No model calls, including in integration tests."""
import io
import json
import os
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agentkit.sandbox import TestResult as Result
from scripts import benchmark_code as bench


SUCCESSES = {
    "kalender-v1": {
        "periods.py": b"""from calendar import monthrange


def add_months(start, months):
    offset, month = divmod(start.month - 1 + months, 12)
    year = start.year + offset
    day = min(start.day, monthrange(year, month + 1)[1])
    return start.replace(year=year, month=month + 1, day=day)
""",
        "invoice.py": b"""from periods import add_months


def next_invoice(start, cycle):
    if cycle < 0:
        raise ValueError
    return add_months(start, cycle)
""",
        "tests/test_dates.py": b"""from datetime import date
from invoice import next_invoice


def test_negative():
    try:
        next_invoice(date(2024, 1, 31), -1)
    except ValueError:
        return
    assert False, 'negative cycle accepted'
""",
    },
    "intervalle-v1": {
        "slots.py": b"""def merge_slots(slots):
    result = []
    for a, b in sorted(slots):
        if b < a:
            raise ValueError
        if a == b:
            continue
        if result and result[-1][1] >= a:
            start, end = result.pop()
            result.append((start, max(b, end)))
        else:
            result.append((a, b))
    return result
""",
        "schedule.py": b"""from slots import merge_slots


def occupied_minutes(slots):
    return sum(end - start for start, end in merge_slots(slots))
""",
        "tests/test_slots.py": b"""from schedule import occupied_minutes


def test_double():
    assert occupied_minutes([(1, 5), (3, 5)]) == 4
""",
    },
}


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "suite"
        self.propose = bench.coding.vorschlag
        self.worker = self.enterContext(patch.object(bench.coding, "vorschlag", side_effect=AssertionError))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def prepare(self):
        bench.export(self.root, bench.CASES.values())
        for name, files in SUCCESSES.items():
            bench.coding._write(self.root / name, files)

    def test_export_is_new_and_excludes_answers_and_holdouts(self):
        with patch.object(bench.coding, "_test", side_effect=AssertionError):
            self.assertEqual(0, bench.main(["--export", str(self.root)]))
        for case in bench.CASES.values():
            self.assertEqual(bench.coding._tree(self.root / case.name), case.source)
            self.assertEqual((self.root / (case.name + ".txt")).read_bytes(), case.assignment)
        with self.assertRaises(FileExistsError):
            bench.export(self.root, [bench.CALENDAR])
        self.worker.assert_not_called()

    def test_exported_assignment_matches_actual_first_agent_prompt(self):
        bench.export(self.root, bench.CASES.values())
        for case in bench.CASES.values():
            with self.subTest(case=case.name), \
                    patch.object(bench.coding, "_snapshot", return_value=case.source), \
                    patch.object(bench.coding.spezialisten, "state_dir", return_value=self.root / "state"), \
                    patch.object(bench.coding, "_test", return_value=Result(0, "", 2)), \
                    patch.object(bench.coding.pruefung, "ausfuehren", return_value={"outcome": "cancelled"}) as agent:
                with self.assertRaisesRegex(bench.Fehler, "OpenWorker"):
                    self.propose(self.root / case.name, case.task, ",".join(case.allowed), "tests", "ollama:local")
                prompt = agent.call_args.args[2].encode()
                self.assertEqual(prompt, (self.root / (case.name + ".txt")).read_bytes())

    def test_action_and_execution_consent_required(self):
        for args in (["--testcode-ausfuehren"], ["--modell", "ollama:local"], ["--vergleich", str(self.root)],
                     ["--modell", "ollama:local", "--vergleich", str(self.root), "--testcode-ausfuehren"]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                bench.main(args)
            self.assertEqual(exc.exception.code, 2)
        self.worker.assert_not_called()

    def test_compare_rejects_missing_files_and_changed_visible_tests_before_execution(self):
        self.prepare()
        (self.root / "kalender-v1/tests/test_existing.py").write_bytes(b"def test_ok(): pass")
        (self.root / "intervalle-v1/slots.py").unlink()
        with patch.object(bench.coding, "_test", side_effect=AssertionError):
            self.assertEqual(1, bench.main(["--vergleich", str(self.root), "--testcode-ausfuehren"]))
        report = json.loads(self.output.getvalue())
        self.assertEqual((report["schema"], report["aufgaben"], report["geloest"]), (1, 2, 0))
        self.assertIn("slots.py", report["ergebnisse"][1]["befund"])
        self.worker.assert_not_called()

    def test_comparison_rejects_different_assignment_before_running_tests(self):
        self.prepare()
        (self.root / "kalender-v1.txt").write_bytes(b"other")
        with patch.object(bench.coding, "_test", side_effect=AssertionError):
            report = bench.benchmark(None, bench.CALENDAR, self.root)
        self.assertFalse(report["erfolg"])
        self.assertIn("Auftragsdatei", report["befund"])
        self.worker.assert_not_called()

    def test_missing_regression_and_broken_container_have_distinct_messages(self):
        self.prepare()
        with patch.object(bench.coding, "_test", side_effect=[Result(0, "", 2), Result(2, "")]):
            invalid = bench.benchmark(None, bench.CALENDAR, self.root)
            self.assertIn("Container", invalid["befund"])
        with patch.object(bench.coding, "_test", side_effect=bench.Fehler("private details")) as runner:
            broken = bench.benchmark(None, bench.CALENDAR, self.root)
            self.assertFalse(broken["erfolg"])
            self.assertIn("Docker", broken["befund"])
            self.assertNotIn("private details", broken["befund"])
            (self.root / bench.CALENDAR.name / bench.CALENDAR.regression).unlink()
            missing = bench.benchmark(None, bench.CALENDAR, self.root)
            self.assertFalse(missing["erfolg"])
            self.assertIn(bench.CALENDAR.regression, missing["befund"])
            runner.assert_called_once()

    def test_only_structured_counts_and_independent_tests_can_pass(self):
        self.prepare()
        case = bench.CALENDAR
        for holdout, passed in ((Result(0, "90 passed", 89), 0), (Result(1, "90 passed", 87, 3), 87),
                                (Result(0, "", 90), 90), (Result(2, "90 passed"), 0)):
            with self.subTest(holdout=holdout), patch.object(bench.coding, "_check", return_value=""), \
                    patch.object(bench.coding, "_test", side_effect=[Result(0, "", 2), holdout]) as run:
                row = bench.benchmark(None, case, self.root)
            self.assertEqual(row["bestanden"], passed)
            self.assertEqual(row["erfolg"], passed == 90)
            self.assertEqual(set(run.call_args.args[0]), {"periods.py", "invoice.py", "test_holdout.py"})
            self.assertEqual(len(row["loesung_sha256"]), 64)

    def test_candidate_applies_agent_patch_only_in_temporary_repository(self):
        case = bench.CALENDAR
        files = {**case.source, **SUCCESSES[case.name]}
        patch_path = self.root.with_suffix(".patch")
        patch_path.write_bytes(bench.coding._patch(case.source, files))
        self.worker.side_effect = None
        self.worker.return_value = {"patch": patch_path, "bericht": "local.json", "runden": 2}
        actual, meta = bench.candidate(case, "ollama:local")
        self.assertEqual(self.worker.call_args.args[1], case.task)
        self.assertFalse(self.worker.call_args.args[0].exists())
        self.assertEqual(set(actual), set(files))
        for path, data in files.items():
            self.assertEqual(actual[path].replace(b"\r\n", b"\n"), data)
        self.assertEqual(meta, {"runden": 2, "protokoll": "local.json"})

    def test_model_mode_defaults_to_one_case_and_uses_same_grader(self):
        case = bench.CALENDAR
        files = {**case.source, **SUCCESSES[case.name]}
        with patch.object(bench, "candidate", return_value=(files, {"runden": 1})) as generate, \
                patch.object(bench, "evaluate", return_value={"erfolg": True}) as grade:
            self.assertEqual(0, bench.main(["--modell", "ollama:local", "--testcode-ausfuehren"]))
        generate.assert_called_once_with(case, "ollama:local")
        grade.assert_called_once_with(case, files)
        self.assertEqual(json.loads(self.output.getvalue())["aufgaben"], 1)

    @unittest.skipUnless(os.environ.get("AGENTKIT_CONTAINER_TESTS") == "1", "requires prepared Docker test image")
    def test_local_reference_solutions_pass_both_real_containers(self):
        self.prepare()
        status = bench.main(["--vergleich", str(self.root), "--testcode-ausfuehren"])
        self.assertEqual(status, 0, self.output.getvalue())
        report = json.loads(self.output.getvalue())
        self.assertEqual(report["geloest"], 2)
        self.assertEqual([row["bestanden"] for row in report["ergebnisse"]], [90, 68])
        self.worker.assert_not_called()
