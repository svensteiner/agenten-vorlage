"""Coding agent: exact write allowlist in a clean Git repository, host checks afterwards."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import coding
from agentkit.contracts import ContractError

BUGGY = "def endpreis(wert):\n    return round(wert * 0.9, 2) if wert > 100 else wert\n"
FIXED = BUGGY.replace("> 100", ">= 100")
GIT_CONFIG = "[core]\n\tfsmonitor = calc.exe\n"
TEST = "from shop import endpreis\n\n\ndef test_grenze():\n    assert endpreis(100) == 90\n"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    *args], check=True, capture_output=True)


class FakeEngine:
    """Stands in for the model run: writes what a worker would write."""

    writes: dict[str, str] = {}
    tasks: list[str] = []

    def __init__(self, agent, workspace, backend, **kwargs):
        self.workspace, self.kwargs = Path(workspace), kwargs

    def run(self, task):
        FakeEngine.tasks.append(task)
        assert self.kwargs["require_approvals"] is False
        (self.workspace / ".agentkit.lock").write_text("0")  # the real engine leaves this behind
        for name, text in FakeEngine.writes.items():
            (self.workspace / name).parent.mkdir(parents=True, exist_ok=True)
            (self.workspace / name).write_text(text, encoding="utf-8")
        return {"status": "completed", "summary": "Grenze auf >= 100 korrigiert."}


class CodingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "shop"
        (self.repo / "tests").mkdir(parents=True)
        (self.repo / "shop.py").write_text(BUGGY, encoding="utf-8")
        (self.repo / "tests" / "test_preis.py").write_text(
            "from shop import endpreis\n\n\ndef test_klein():\n    assert endpreis(50) == 50\n", encoding="utf-8")
        (self.repo / "conftest.py").write_text("", encoding="utf-8")  # puts the repo root on sys.path
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "start")

    def run_with(self, writes, files=("shop.py", "tests/test_shop.py")):
        FakeEngine.writes, FakeEngine.tasks = writes, []
        with patch("agentkit.engine.Engine", FakeEngine):
            return coding.run(self.repo, "Rabatt ab genau 100 EUR", list(files), "tests", backend=None)

    def test_parse_files_splits_trims_and_uses_slashes(self):
        self.assertEqual(["shop.py", "tests/test_shop.py"], coding.parse_files(" tests\\test_shop.py, shop.py,,"))
        with self.assertRaisesRegex(ContractError, "--dateien"):
            coding.parse_files(" , ")

    def test_fix_in_allowed_files_with_passing_tests_is_ready(self):
        report = self.run_with({"shop.py": FIXED, "tests/test_shop.py": TEST})
        self.assertTrue(report["bereit"], report)
        self.assertEqual(["shop.py", "tests/test_shop.py"], report["geaendert"])
        self.assertEqual([], report["ausserhalb"])
        self.assertIn("shop.py", report["diff"])
        self.assertIn("shop.py, tests/test_shop.py", FakeEngine.tasks[0])
        self.assertFalse((self.repo / ".agentkit.lock").exists())
        self.assertIn("Bereit zur Durchsicht", coding.summary(report))
        self.assertIn("Bericht: Grenze", coding.summary(report))

    def test_failing_host_tests_block_the_result(self):
        report = self.run_with({"tests/test_shop.py": TEST})  # test added, bug not fixed
        self.assertFalse(report["tests"]["bestanden"])
        self.assertFalse(report["bereit"])
        self.assertIn("NICHT bestanden", coding.summary(report))

    def test_change_outside_the_allowlist_is_reported(self):
        report = self.run_with({"shop.py": FIXED, "README.md": "neu"})
        self.assertEqual(["README.md"], report["ausserhalb"])
        self.assertFalse(report["bereit"])
        self.assertIn("außerhalb der Freigabe", coding.summary(report))

    def test_git_config_written_by_the_run_is_reported_without_calling_git(self):
        report = self.run_with({"shop.py": FIXED, ".git/config": GIT_CONFIG})
        self.assertEqual([coding.GIT_TAMPERED], report["ausserhalb"])
        self.assertFalse(report["bereit"])

    def test_engine_error_still_reports_the_tree(self):
        def boom(self, task):
            (self.workspace / "shop.py").write_text(FIXED, encoding="utf-8")
            raise RuntimeError("Netzwerk weg")
        with patch.object(FakeEngine, "run", boom):
            report = self.run_with({})
        self.assertEqual("error", report["status"])
        self.assertIn("Netzwerk weg", report["bericht"])
        self.assertEqual(["shop.py"], report["geaendert"])
        self.assertFalse(report["bereit"])

    def test_renames_and_nested_caches_parse_correctly(self):
        git(self.repo, "mv", "shop.py", "laden.py")
        (self.repo / "pkg" / "__pycache__").mkdir(parents=True)
        (self.repo / "pkg" / "__pycache__" / "x.pyc").write_bytes(b"0")
        self.assertEqual(["laden.py"], coding.changed_files(self.repo))

    def test_no_change_is_not_ready(self):
        report = self.run_with({})
        self.assertEqual([], report["geaendert"])
        self.assertFalse(report["bereit"])

    def test_dirty_tree_and_subfolder_are_refused_before_any_run(self):
        (self.repo / "shop.py").write_text(FIXED, encoding="utf-8")
        with self.assertRaisesRegex(ContractError, "Ungesicherte"):
            self.run_with({})
        git(self.repo, "checkout", "--", ".")
        with self.assertRaisesRegex(ContractError, "Repository-Ordner"):
            coding.preflight(self.repo / "tests")
        self.assertEqual([], FakeEngine.tasks)

    def test_protected_or_escaping_paths_are_refused(self):
        for bad in ("../x.py", ".git/config", "C:/x.py"):
            with self.subTest(bad=bad), self.assertRaises(ContractError):
                self.run_with({}, files=(bad,))
        self.assertEqual([], FakeEngine.tasks)


if __name__ == "__main__":
    unittest.main()
