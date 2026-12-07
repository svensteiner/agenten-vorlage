"""Eval cases and autonomous runs: OpenWorker itself is replaced by a fake process."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import pruefung, spezialisten
from agentkit.mcp import Fehler

from tests.test_bmd import GOOD
from tests.test_finanzanalyse import GOOD_MEMO


class FakeOpenWorker:
    """Records the command and does what a coworker would: write files and summary.json."""

    def __init__(self, files=None, outcome="completed", summary=True):
        self.files, self.outcome, self.summary, self.commands = files or {}, outcome, summary, []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        workspace = Path(command[command.index("--workspace") + 1])
        out = Path(command[command.index("--out") + 1])
        for name, content in self.files.items():
            (workspace / name).parent.mkdir(parents=True, exist_ok=True)
            (workspace / name).write_text(content, encoding="utf-8")
        if self.summary:
            (out / "summary.json").write_text(json.dumps({
                "outcome": self.outcome, "error": None, "wall_seconds": 12.5, "cost_usd": None,
                "tokens": {"input": 100_000, "output": 10_000, "cache_read": 0, "cache_write": 0}}),
                encoding="utf-8")
        return subprocess.CompletedProcess(command, 0 if self.summary else 1, "", "Absturz")


class PruefungTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        exe = self.base / "openworker.exe"
        exe.write_text("", encoding="utf-8")
        patcher = patch.dict(os.environ, {"OPENWORKER_EXE": str(exe), "ANTHROPIC_API_KEY": "test",
                                          "COWORKER_STATE_DIR": str(self.base / "state")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_case(self, spezialist, fake, fall=None):
        with patch.object(pruefung.subprocess, "run", fake):
            return pruefung.pruefen(spezialist, fall, ziel=self.base / "runs")

    def test_passing_case_runs_isolated_and_autonomous(self):
        files = {"buchungen.csv": GOOD, "pruefliste.md": "Q-4: Leistung fehlt, Mandant fragen.\n"}
        fake = FakeOpenWorker(files)
        [result] = self.run_case("bmd-buchungsvorschlag", fake)
        self.assertTrue(result["bestanden"], result["probleme"])
        self.assertEqual(0.3, result["kosten_usd"])  # Sonnet 5.5: 100k in, 10k out
        command = fake.commands[0]
        for flag in ("--isolated", "--auto-answer", "--no-web-tools"):
            self.assertIn(flag, command)
        self.assertEqual("bypass-approvals", command[command.index("--approval-mode") + 1])
        out = Path(command[command.index("--out") + 1])
        self.assertTrue((out / "state" / "personas-installed" / "bmd-buchungsvorschlag" / "manifest.md").is_file())
        self.assertTrue((out / "state" / "skills" / "bmd-import" / "SKILL.md").is_file())
        servers = json.loads(Path(command[command.index("--mcp-config") + 1]).read_text(encoding="utf-8"))
        self.assertEqual(["agentkit-bmd"], list(servers["mcpServers"]))
        workspace = Path(command[command.index("--workspace") + 1])
        self.assertEqual(str(workspace.resolve()), servers["mcpServers"]["agentkit-bmd"]["env"]["AGENTKIT_ROOT"])
        self.assertTrue((workspace / "belege" / "q-4-quittung.md").is_file())
        self.assertFalse((workspace / "eval.yaml").exists())

    def test_failing_case_names_every_problem(self):
        files = {"buchungen.csv": GOOD.replace("BA-3", "Q-4").replace(";20;2;", ";21;2;", 1), "pruefliste.md": "x"}
        [result] = self.run_case("bmd-buchungsvorschlag", FakeOpenWorker(files, outcome="timeout"))
        problems = "\n".join(result["probleme"])
        self.assertFalse(result["bestanden"])
        for expected in ("Lauf: timeout", "'BA-3' fehlt", "'Q-4' darf nicht vorkommen", "Steuer", "'Q-4' fehlt"):
            self.assertIn(expected, problems)

    def test_folder_placeholder_and_finance_memo_check(self):
        fake = FakeOpenWorker({"Analyse/2026_1/memo.md": GOOD_MEMO, "Analyse/2026_1/zahlen.csv": ""})
        original = FakeOpenWorker.__call__

        def with_figures(self, command, **kwargs):
            done = original(self, command, **kwargs)
            workspace = Path(command[command.index("--workspace") + 1])
            (workspace / "Analyse" / "2026_1" / "zahlen.csv").write_bytes((workspace / "zahlen.csv").read_bytes())
            return done

        with patch.object(FakeOpenWorker, "__call__", with_figures):
            [result] = self.run_case("finanzanalyse", fake)
        self.assertTrue(result["bestanden"], result["probleme"])
        command = fake.commands[0]
        workspace = command[command.index("--workspace") + 1]
        self.assertIn(f"Der Mandantenordner ist {workspace}.", command[command.index("--prompt") + 1])

    def test_missing_summary_and_missing_key_are_errors(self):
        with self.assertRaisesRegex(Fehler, "ohne Ergebnis"):
            self.run_case("linkedin-post", FakeOpenWorker(summary=False), "pilotkunde")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}), self.assertRaisesRegex(Fehler, "ANTHROPIC_API_KEY"):
            self.run_case("linkedin-post", FakeOpenWorker(), "pilotkunde")
        with self.assertRaisesRegex(Fehler, "Kein Prüffall"):
            self.run_case("linkedin-post", FakeOpenWorker(), "gibtsnicht")

    def test_lauf_refuses_real_data_before_starting_any_process(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        with patch.object(pruefung.subprocess, "run") as process, self.assertRaisesRegex(Fehler, "gesperrt"):
            pruefung.lauf("linkedin-post", folder, "Schreib nach post.md in {ordner}")
        process.assert_not_called()
        self.assertEqual([], list(folder.iterdir()))

    def test_eval_passes_no_unrelated_secrets_and_has_hard_iteration_limit(self):
        fake = FakeOpenWorker({"buchungen.csv": GOOD, "pruefliste.md": "Q-4"})
        with patch.dict(os.environ, {"PAYMENT_API_KEY": "test-not-for-worker"}), patch.object(
            pruefung.subprocess, "run", side_effect=fake
        ) as process:
            self.run_case("bmd-buchungsvorschlag", process)
        args, kwargs = process.call_args
        self.assertNotIn("PAYMENT_API_KEY", kwargs["env"])
        self.assertEqual(subprocess.DEVNULL, kwargs["stdin"])
        self.assertIn("--max-iterations", args[0])

    def test_openworker_must_exist(self):
        with patch.dict(os.environ, {"OPENWORKER_EXE": str(self.base / "fehlt.exe"), "PATH": ""}), \
                patch.object(spezialisten, "PACKAGE_ROOT", self.base / "nirgends" / "repo"), \
                self.assertRaisesRegex(Fehler, "OpenWorker nicht gefunden"):
            pruefung.openworker()


class EvalFileTests(unittest.TestCase):
    def write(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "eval.yaml").write_text(text, encoding="utf-8")
        return folder

    def test_invalid_eval_files_are_refused(self):
        for text in ("auftrag: x\n", "erwartet: [{datei: a}]\n", "auftrag: x\nerwartet: [{pfad: a}]\n",
                     "auftrag: x\nerwartet: [{datei: a, pruefung: raten}]\n", "auftrag: x\nerwartet: [a]\n"):
            with self.subTest(text=text), self.assertRaises(Fehler):
                pruefung.fall(self.write(text))

    def test_word_limit_and_encodings(self):
        folder = self.write("auftrag: x\nerwartet: [{datei: a.md}]\n")
        (folder / "a.md").write_bytes("Größe wort wort".encode("cp1252"))
        self.assertEqual([], pruefung.bewerten([{"datei": "a.md", "enthaelt": ["Größe"]}], folder))
        self.assertEqual(["a.md: 3 Wörter, erlaubt 2"], pruefung.bewerten([{"datei": "a.md", "max_woerter": 2}], folder))
        self.assertEqual(["b.md: fehlt"], pruefung.bewerten([{"datei": "b.md"}], folder))

    def test_cost_estimate(self):
        self.assertIsNone(pruefung.kosten("anthropic:unbekannt", {"input": 1}))
        self.assertEqual(0.0006, pruefung.kosten("anthropic:claude-haiku-5-5", {"input": 1000, "output": 1000}))
        for invalid in ({"input": 1}, {"input": -1, "output": 0}, {"input": 0, "output": float("nan")}):
            self.assertIsNone(pruefung.kosten("anthropic:claude-haiku-5-5", invalid))


if __name__ == "__main__":
    unittest.main()
