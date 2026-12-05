"""Finanzanalyse: client folder in, ratios by the program, memo by the worker, numbers checked."""

import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from agentkit import finanzanalyse, kennzahlen, plugins
from agentkit.contracts import ContractError

from tests.test_kennzahlen import FIXTURE, MUSTER

GOOD_MEMO = ("# Memo\n\nDer Umsatz sank um 7,7 % auf 2,4 Mio. EUR, das EBITDA auf 270 TEUR. "
             "Die Eigenkapitalquote liegt bei 9,7 %. Keine Vermutung nach URG. Ursache: Bauträger insolvent.\n")


class FakeEngine:
    """Stands in for the model run: writes what a worker would write."""

    memo = GOOD_MEMO
    tasks: list[str] = []

    def __init__(self, agent, workspace, backend, **kwargs):
        self.workspace, self.kwargs = Path(workspace), kwargs

    def run(self, task):
        FakeEngine.tasks.append(task)
        assert self.kwargs["require_approvals"] is False
        assert self.kwargs["write_policy"].paths == ("memo.md",)
        assert (self.workspace / "kennzahlen.md").is_file()
        (self.workspace / ".agentkit.lock").write_text("", encoding="utf-8")
        if self.memo is not None:
            (self.workspace / "memo.md").write_text(self.memo, encoding="utf-8")
        return {"status": "completed"}


class FinanzanalyseTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "Musterbau GmbH"
        self.folder.mkdir()
        (self.folder / "zahlen.csv").write_text(MUSTER, encoding="utf-8")

    def run_with(self, memo):
        FakeEngine.memo, FakeEngine.tasks = memo, []
        with patch("agentkit.engine.Engine", FakeEngine):
            return finanzanalyse.run(self.folder, "Musterbau GmbH", "2026", backend=None,
                                     now=datetime(2026, 12, 1, 9, 0))

    def test_fixture_table_matches_the_program(self):
        """The eval works from kennzahlen.md; it must be exactly what the program writes."""
        expected = kennzahlen.report(kennzahlen.analyse(MUSTER), "Musterbau GmbH", "2026")
        self.assertEqual(expected, (FIXTURE / "kennzahlen.md").read_text(encoding="utf-8"))

    def test_good_memo_passes_and_the_folder_holds_the_inputs(self):
        report = self.run_with(GOOD_MEMO)
        workspace = Path(report["ordner"])
        self.assertEqual(self.folder.resolve() / "Analyse" / "2026_20261201-090000", workspace)
        self.assertTrue(report["memo"]["bestanden"], report)
        self.assertEqual("9,7", report["eigenkapitalquote"])
        self.assertIn("| EBITDA | 460.000 EUR | 270.000 EUR |", (workspace / "kennzahlen.md").read_text("utf-8"))
        self.assertIn("Musterbau GmbH", FakeEngine.tasks[0])
        self.assertIn("jede Zahl stammt aus den Daten", finanzanalyse.summary(report))
        self.assertIn("hinweise.md fehlt", finanzanalyse.summary(report))
        self.assertEqual(["kennzahlen.md", "memo.md", "zahlen.csv"], sorted(p.name for p in workspace.iterdir()))

    def test_invented_number_blocks_the_memo(self):
        report = self.run_with(GOOD_MEMO + "Die Marge liegt bei 14,2 %.\n")
        self.assertEqual(["14,2 %"], report["memo"]["unbelegte_zahlen"])
        self.assertIn("NICHT weitergeben", finanzanalyse.summary(report))
        self.assertIn("Zahl nicht aus den Daten belegt: 14,2 %", finanzanalyse.summary(report))

    def test_memo_naming_internal_files_is_blocked(self):
        report = self.run_with(GOOD_MEMO + "- STATUS.md war nicht lesbar.\n")
        self.assertEqual(["STATUS.md"], report["memo"]["interna"])
        self.assertFalse(report["memo"]["bestanden"])
        self.assertIn("Interne Arbeitsdatei erwähnt: STATUS.md", finanzanalyse.summary(report))

    def test_missing_memo_is_reported(self):
        report = self.run_with(None)
        self.assertFalse(report["memo"]["vorhanden"])
        self.assertIn("Kein Memo", finanzanalyse.summary(report))

    def test_notes_are_copied_and_urg_warning_is_shown(self):
        shutil.copyfile(FIXTURE / "hinweise.md", self.folder / "hinweise.md")
        report = self.run_with(GOOD_MEMO)
        self.assertTrue((Path(report["ordner"]) / "hinweise.md").is_file())
        self.assertNotIn("hinweise.md fehlt", finanzanalyse.summary(report))
        self.assertIn("ACHTUNG", finanzanalyse.summary({**report, "urg_vermutung": True}))

    def test_bad_input_is_refused_before_any_run(self):
        for unternehmen, jahr in ((" ", "2026"), ("X", "26"), ("X", "２０２６")):
            with self.subTest(jahr=jahr), self.assertRaises(ContractError):
                finanzanalyse.run(self.folder, unternehmen, jahr, backend=None)
        (self.folder / "zahlen.csv").write_text(MUSTER.replace("150.000,00", "999.000,00"), encoding="utf-8")
        with self.assertRaisesRegex(ContractError, "Bilanz geht nicht auf"):
            self.run_with(GOOD_MEMO)
        (self.folder / "zahlen.csv").unlink()
        with self.assertRaisesRegex(ContractError, "zahlen.csv fehlt"):
            self.run_with(GOOD_MEMO)
        self.assertEqual([], FakeEngine.tasks)
        self.assertFalse((self.folder / "Analyse").exists())

    def test_excel_cp1252_export_is_read(self):
        (self.folder / "zahlen.csv").write_bytes(MUSTER.encode("cp1252") + "\n".encode("cp1252"))
        self.assertTrue(self.run_with(GOOD_MEMO)["memo"]["bestanden"])


class MemoToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name)
        (self.workspace / "zahlen.csv").write_text(MUSTER, encoding="utf-8")
        (self.workspace / "memo.md").write_text(GOOD_MEMO + "Marge 14,2 %.", encoding="utf-8")

    def call(self, **context):
        from agentkit.backends import DeepSeekBackend

        return DeepSeekBackend(api_key="test-only-key")._run_tool(
            "check_finanz_memo", {"path": "memo.md"},
            {"workspace": str(self.workspace), "sandbox": "workspace-write", **context}, 5)

    def test_tool_is_offered_only_with_the_memo_skill_and_names_invented_numbers(self):
        from agentkit.backends import DeepSeekBackend

        names = lambda **kw: {s["function"]["name"] for s in  # noqa: E731
                              DeepSeekBackend(api_key="k").available_tool_specs("workspace-write", **kw)}
        self.assertNotIn("check_finanz_memo", names())
        self.assertIn("check_finanz_memo", names(host_checks=("kennzahlen-memo",)))
        result = json.loads(self.call(host_checks=("kennzahlen-memo",)))
        self.assertEqual({"passed": False, "unbelegte_zahlen": ["14,2 %"]}, result)
        with self.assertRaises(ContractError):
            self.call()

    def test_eval_check_uses_the_workspace_figures(self):
        plugin = plugins.resolve("finanzanalyse")

        def writer(text):
            def run(task, workspace, case):
                (workspace / "memo.md").write_text(text, encoding="utf-8")
                return {"status": "completed"}
            return run

        good = plugins.evaluate(plugin, writer(GOOD_MEMO), self.workspace / "ok")["cases"][0]
        self.assertEqual((True, []), (good["passed"], good["check_problems"]))
        bad = plugins.evaluate(plugin, writer(GOOD_MEMO + "14,2 %"), self.workspace / "bad")["cases"][0]
        self.assertEqual(["Zahl nicht belegt: 14,2 %"], bad["check_problems"])


if __name__ == "__main__":
    unittest.main()
