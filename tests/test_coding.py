"""Use real Git and pytest, with only model replies replaced by a deterministic fixture."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import coding, pruefung_fall
from agentkit.mcp import Fehler


class CodingTests(unittest.TestCase):
    def setUp(self):
        # Windows can lose empty config values when earlier tests restore os.environ.
        self.enterContext(patch.dict(coding.os.environ, {"GIT_CONFIG_COUNT": "0"}))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "repo"
        self.original = {"shop.py": b"def fee(x):\n    return x > 100\n",
                         "tests/test_basis.py": b"from shop import fee\ndef test_old():\n    assert fee(120)\n"}
        coding._write(self.root, self.original)
        coding._git(self.root, "init", "--quiet")
        coding._git(self.root, "add", ".")
        coding._git(self.root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-m", "base")
        state = patch.object(coding.spezialisten, "state_dir", return_value=base / "state")
        state.start()
        self.addCleanup(state.stop)

    def propose(self, files="shop.py,tests/test_limit.py", rounds=2):
        return coding.vorschlag(self.root, "inklusive", files, "tests", "ollama:local", rounds)

    @unittest.skipUnless(coding.os.environ.get("AGENTKIT_CONTAINER_TESTS") == "1", "requires Docker test image")
    def test_autonomous_repair_with_real_red_and_green_tests(self):
        prompts = []

        def act(name, root, prompt, *args, **kwargs):
            prompts.append(prompt)
            if coding.os.name == "nt":
                coding._write(root, {"Microsoft/Windows/PowerShell/ModuleAnalysisCache": b"cache"})
            (root / "tests/test_limit.py").write_bytes(b"from shop import fee\ndef test_limit():\n    assert fee(100)\n")
            (root / "shop.py").write_bytes(self.original["shop.py"].replace(b">", b">=" if len(prompts) == 2 else b"> 0 and x >"))
            return {"outcome": "completed"}

        with patch.object(coding.pruefung, "ausfuehren", side_effect=act):
            report = self.propose()
        self.assertIn("assert", prompts[1])
        self.assertEqual(report["runden"], 2)
        self.assertIn("2 passed", json.loads(report["bericht"].read_text(encoding="utf-8"))["runden"][1]["nachher"])
        self.assertIn(b"+    return x >= 100", report["patch"].read_bytes())
        self.assertNotIn(b"ModuleAnalysisCache", report["patch"].read_bytes())
        self.assertEqual(coding._snapshot(self.root), self.original)

    def test_coding_eval_requires_independent_result(self):
        templates = coding.spezialisten.CATALOG / "coding-agent" / "evals"
        for name in ("rabatt", "leere-liste"):
            case = templates / name
            with self.subTest(case=name), patch.object(coding, "_test", side_effect=[(1, ""), (0, ""), (1, "")]) as call:
                self.assertIn("Unabhängige", coding.muster_pruefen(case, case / "beispiel_gut")[0])
                self.assertEqual(call.call_count, 3)
                original = call.call_args_list[0].args[0]
                self.assertEqual((case / "modul.py").read_bytes(), original["modul.py"])

    def test_docker_failure_stops_before_model(self):
        with patch.object(coding.sandbox, "run", side_effect=Fehler("Docker")), \
                patch.object(coding.pruefung, "ausfuehren") as worker:
            with self.assertRaisesRegex(Fehler, "Docker"):
                self.propose()
            worker.assert_not_called()

    def test_no_scope_expansion(self):
        for files in ("../x.py,tests/test_x.py", "shop.py", "tests/test_basis.py,tests/test_x.py",
                      "shop.py,other/test_x.py", ".git/config.py,tests/test_x.py", "shop.py,tests/x.py"):
            with self.subTest(files=files), self.assertRaises(Fehler):
                self.propose(files)
        (self.root / "dirty.py").touch()
        with self.assertRaisesRegex(Fehler, "sauberes"):
            self.propose()

    @patch.object(coding, "_test", return_value=coding.sandbox.TestResult(0, "1 passed", 1))
    def test_model_cannot_change_existing_tests(self, baseline):
        def act(name, root, *args, **kwargs):
            (root / "tests/test_basis.py").write_bytes(b"")
            return {"outcome": "completed"}
        with patch.object(coding.pruefung, "ausfuehren", side_effect=act), self.assertRaisesRegex(Fehler, "Freigabe"):
            self.propose()
        self.assertEqual(coding._snapshot(self.root), self.original)

    @patch.object(coding, "_test", return_value=coding.sandbox.TestResult(0, "1 passed", 1))
    def test_no_false_success(self, baseline):
        with patch.object(coding.pruefung, "ausfuehren", return_value={"outcome": "completed"}), \
                self.assertRaisesRegex(Fehler, "Keine geprüfte"):
            self.propose(rounds=1)
        with patch.object(coding, "_test", return_value=coding.sandbox.TestResult(1, "failed", 0, 1)), self.assertRaisesRegex(Fehler, "Bestehende"):
            self.propose()

    def test_reject_test_without_proof(self):
        new = {"m.py": b"x = 1", "test_x.py": b"assert True"}
        with patch.object(coding, "_test", return_value=coding.sandbox.TestResult(0, "1 passed", 1)):
            self.assertIn("scheitern", coding._check({"m.py": b""}, new, set(new), "test_x.py", "tests", {}))
        new["m.py"] = b"def"
        self.assertIn("Syntax", coding._check({"m.py": b""}, new, set(new), "test_x.py", "tests", {}))

    def test_regression_cannot_mask_failure_or_change_the_inventory(self):
        old = self.original
        test = "tests/test_limit.py"
        new = {**old, "shop.py": b"def fee(x): return x == 100", test: b"def test_limit(): assert 1"}
        result = coding.sandbox.TestResult
        red = result(1, "failure", 0, 1, 1, "limit")
        fixed = result(0, "truncated", 1, inventory="limit")
        baseline = result(0, "baseline", 1, inventory="original")
        for reports, reason in [
            ([result(1, "assert x", 0, 1, 0)], "Assertion"),
            ([red, baseline], "Derselbe"),
            ([red, fixed, result(1, "failure", 0, 1)], "Bestandstests"),
            ([red, fixed, fixed], "Bestandstests"),
            ([red, fixed, baseline, fixed], "unvollständig"),
            ([red, fixed, baseline, result(0, "truncated", 2)], ""),
        ]:
            with self.subTest(reason=reason), patch.object(coding, "_test", side_effect=reports) as run:
                log = {}
                problem = coding._check(old, new, set(new), test, "tests", log, baseline)
                if reason:
                    self.assertIn(reason, problem)
                else:
                    self.assertEqual("", problem)
                    self.assertEqual(2, log["tests"]["nachher"]["bestanden"])
                if len(reports) > 2:
                    self.assertNotIn(test, run.call_args_list[2].args[0])

    def test_no_credentials_passed_to_pytest(self):
        with patch.dict(coding.os.environ, {"ANTHROPIC_API_KEY": "example"}), \
                patch.object(coding.sandbox, "_wheels", return_value={}), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, stdout=json.dumps({
                        "rc": 0, "text": "1 passed", "stats": {"passed": 1, "failed": 0,
                        "assertions": 0, "inventory": "0"*64}}).encode())) as runner:
            coding._test(self.original, "tests")
        self.assertNotIn("ANTHROPIC_API_KEY", runner.call_args.kwargs["env"])


class OrderTests(unittest.TestCase):
    def test_calculation_precedes_report(self):
        a, b = [pruefung_fall.werkzeugname("agentkit-finanzanalyse/" + x)
                for x in ("kennzahlen_berechnen", "memo_schreiben")]
        spec = {"werkzeuge": [a, b]}
        calls = [{"name": b, "ok": True}, {"name": a, "ok": True}]
        self.assertIn("Reihenfolge", pruefung_fall.werkzeug_probleme(spec, calls)[0])
        self.assertEqual([], pruefung_fall.werkzeug_probleme(spec, calls[::-1]))
        self.assertTrue(pruefung_fall._failed('{"bestanden": false}'))
