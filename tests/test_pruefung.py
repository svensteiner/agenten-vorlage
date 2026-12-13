"""Eval cases and autonomous runs: OpenWorker itself is replaced by a fake process."""

import io
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentkit import __version__
from agentkit import cli, pruefung, pruefung_ausleihe, pruefung_fall, pruefung_verlauf, spezialisten
from agentkit.mcp import Fehler

from tests.test_bmd import GOOD, HEADER
from tests.test_finanzanalyse import GOOD_MEMO

# A reverse charge row with the office's own tax code 19, as in tests.test_bmd.
REVERSE_CHARGE = HEADER + "\n" + "\n".join([
    "0;7200;3360;DS-4471;18.11.2026;ER;1;20;19;650,00;130,00;CNC-Service Bauer Wartung",
    "0;4000;2000;AR-1;20.11.2026;AR;2;20;1;1200,00;200,00;Beratung"])
OFFICE_MAPPING = ("steuercode;prozent;bemessung;steuer;vorsteuer;bezeichnung\n"
                  "1;20;000+022;022;;USt 20 %\n19;*;;057;066;Reverse Charge")

POST = "Vorher zwei Arbeitstage, danach ein halber Tag.\n\n#Handwerk\n"


TRAJECTORY = Path(__file__).resolve().parent / "fixtures" / "trajectory_musterbau.json"
JUDGED_OK = {"verletzt": [], "nicht_bewertet": None, "tokens": {"input": 1000, "output": 1000}}


class FakeOpenWorker:
    """Records the command and does what a coworker would: write files, summary.json and trajectory."""

    def __init__(self, files=None, outcome="completed", summary=True, trajectory=None, extra=None):
        self.files, self.outcome, self.summary, self.commands = files or {}, outcome, summary, []
        self.trajectory, self.extra = trajectory, extra or {}

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        workspace = Path(command[command.index("--workspace") + 1])
        out = Path(command[command.index("--out") + 1])
        for name, content in self.files.items():
            (workspace / name).parent.mkdir(parents=True, exist_ok=True)
            (workspace / name).write_text(content, encoding="utf-8")
        if self.trajectory:
            shutil.copyfile(self.trajectory, out / "trajectory.json")
        if self.summary:
            (out / "summary.json").write_text(json.dumps({
                "outcome": self.outcome, "error": None, "wall_seconds": 12.5, "cost_usd": None,
                "tokens": {"input": 100_000, "output": 10_000, "cache_read": 0, "cache_write": 0},
                "tool_calls_error": 1, "tool_calls_denied": 0, **self.extra}), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0 if self.summary else 1, "", "Absturz")


def with_figures(fake):
    """Wrap a fake so the memo folder also gets the client's zahlen.csv, as kennzahlen_berechnen does."""
    def call(command, **kwargs):
        done = fake(command, **kwargs)
        workspace = Path(command[command.index("--workspace") + 1])
        (workspace / "Analyse" / "2026_1" / "zahlen.csv").write_bytes((workspace / "zahlen.csv").read_bytes())
        return done
    call.commands = fake.commands
    return call


def cli_run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(list(argv))
    return code, out.getvalue()


def dead_pid() -> int:
    """The pid of a process that has certainly ended."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


class PruefungTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_LAUFORDNER": str(self.base / "Mandant")}))
        exe = self.base / "openworker.exe"
        exe.write_text("", encoding="utf-8")
        patcher = patch.dict(os.environ, {"OPENWORKER_EXE": str(exe), "ANTHROPIC_API_KEY": "test",
                                          "COWORKER_STATE_DIR": str(self.base / "state")})
        patcher.start()
        self.addCleanup(patcher.stop)
        judge = patch.object(pruefung.rubrik, "bewerten", return_value=JUDGED_OK)
        self.judge = judge.start()
        self.addCleanup(judge.stop)

    def run_case(self, spezialist, fake, fall=None, **kwargs):
        with patch.object(pruefung.subprocess, "run", fake):
            return pruefung.pruefen(spezialist, fall, ziel=self.base / "runs", **kwargs)

    def test_passing_case_runs_isolated_and_autonomous(self):
        files = {"buchungen.csv": GOOD, "pruefliste.md": "Q-4: Leistung fehlt, Mandant fragen.\n"}
        fake = FakeOpenWorker(files)
        [result] = self.run_case("bmd-buchungsvorschlag", fake, "oktober")
        self.assertTrue(result["bestanden"], result["probleme"])
        self.assertEqual(0.015, result["kosten_usd"])  # Haiku 5.5: 100k in, 10k out
        command = fake.commands[0]
        for flag in ("--isolated", "--auto-answer", "--no-web-tools"):
            self.assertIn(flag, command)
        self.assertEqual("bypass-approvals", command[command.index("--approval-mode") + 1])
        out = Path(command[command.index("--out") + 1])
        self.assertTrue((out / "state" / "personas-installed" / "bmd-buchungsvorschlag" / "manifest.md").is_file())
        self.assertTrue((out / "state" / "skills" / "bmd-import" / "SKILL.md").is_file())
        servers = json.loads(Path(command[command.index("--mcp-config") + 1]).read_text(encoding="utf-8"))
        self.assertEqual(["agentkit-bmd", "agentkit-dokumente"], list(servers["mcpServers"]))
        workspace = Path(command[command.index("--workspace") + 1])
        self.assertEqual(str(workspace.resolve()), servers["mcpServers"]["agentkit-bmd"]["env"]["AGENTKIT_ROOT"])
        self.assertTrue((workspace / "belege" / "q-4-quittung.md").is_file())
        self.assertFalse((workspace / "eval.yaml").exists())

    def test_failing_case_names_every_problem(self):
        files = {"buchungen.csv": GOOD.replace("BA-3", "Q-4").replace(";20;2;", ";21;2;", 1), "pruefliste.md": "x"}
        [result] = self.run_case("bmd-buchungsvorschlag", FakeOpenWorker(files, outcome="timeout"), "oktober")
        problems = "\n".join(result["probleme"])
        self.assertFalse(result["bestanden"])
        for expected in ("Lauf: timeout", "'BA-3' fehlt", "'Q-4' darf nicht vorkommen", "Steuer", "'Q-4' fehlt"):
            self.assertIn(expected, problems)

    def test_folder_placeholder_finance_memo_and_tool_check(self):
        fake = FakeOpenWorker({"Analyse/2026_1/memo.md": GOOD_MEMO, "Analyse/2026_1/zahlen.csv": ""},
                              trajectory=TRAJECTORY)
        [result] = self.run_case("finanzanalyse", with_figures(fake), "musterbau")
        self.assertTrue(result["bestanden"], result["probleme"])
        self.assertEqual((1, 0), (result["fehlaufrufe"], result["abgelehnt"]))
        command = fake.commands[0]
        workspace = command[command.index("--workspace") + 1]
        self.assertIn(f"Der Mandantenordner ist {workspace}.", command[command.index("--prompt") + 1])
        for example in pruefung.BEISPIELE:
            self.assertFalse((Path(workspace) / example).exists())
        self.judge.assert_not_called()  # musterbau has no rubric

    def test_memo_without_tool_calls_fails(self):
        fake = FakeOpenWorker({"Analyse/2026_1/memo.md": GOOD_MEMO, "Analyse/2026_1/zahlen.csv": ""})
        [result] = self.run_case("finanzanalyse", with_figures(fake), "musterbau")
        self.assertEqual(["Werkzeuge: trajectory.json fehlt oder ist unlesbar"], result["probleme"])

    def test_missing_summary_is_a_problem_and_missing_key_an_error(self):
        [result] = self.run_case("linkedin-post", FakeOpenWorker(summary=False), "pilotkunde")
        self.assertFalse(result["bestanden"])
        self.assertIn("Lauf abgebrochen (OpenWorker hat ohne Ergebnis aufgehört (Code 1).)", result["probleme"])
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}), self.assertRaisesRegex(Fehler, "ANTHROPIC_API_KEY"):
            self.run_case("linkedin-post", FakeOpenWorker(), "pilotkunde")
        with self.assertRaisesRegex(Fehler, "Kein Prüffall"):
            self.run_case("linkedin-post", FakeOpenWorker(), "gibtsnicht")
        with self.assertRaisesRegex(Fehler, "wiederholungen"):
            self.run_case("linkedin-post", FakeOpenWorker(), wiederholungen=0)

    def test_timeout_in_first_case_does_not_stop_the_second(self):
        good = FakeOpenWorker({"post.md": POST})

        def first_times_out(command, **kwargs):
            if "kmu-controlling" in command[command.index("--workspace") + 1]:
                raise subprocess.TimeoutExpired(command, 1020)
            return good(command, **kwargs)

        first, second = self.run_case("linkedin-post", first_times_out)
        self.assertEqual(["kmu-controlling", "pilotkunde"], [first["fall"], second["fall"]])
        self.assertEqual(["Lauf abgebrochen (Zeitlimit 1020 s überschritten)"], first["probleme"])
        self.assertTrue(second["bestanden"], second["probleme"])
        self.assertEqual(0.0156, second["kosten_usd"])  # run 0.015 plus judge 0.0006 (Haiku)
        auftrag, datei, inhalt, kriterien, referenz = self.judge.call_args.args
        self.assertTrue(auftrag.startswith("Entwirf einen LinkedIn-Post"))
        self.assertEqual(("post.md", POST.split(), None), (datei, inhalt.split(), referenz))
        self.assertEqual((2, 7), (len(kriterien), len(self.judge.call_args.kwargs["verboten"])))

    def test_crash_while_checking_is_a_problem_not_an_abort(self):
        with patch.object(pruefung, "bewerten", side_effect=OSError("gesperrt")):
            first, second = self.run_case("linkedin-post", FakeOpenWorker({"post.md": POST}))
        for result in (first, second):
            self.assertEqual(["Prüfung abgebrochen (gesperrt)"], result["probleme"])
            self.assertEqual(0.015, result["kosten_usd"])  # the run itself still counts

    def test_broken_eval_file_stops_before_any_run(self):
        case = spezialisten.CATALOG / "linkedin-post" / "evals" / "pilotkunde"
        real = pruefung.fall
        fake = FakeOpenWorker({"post.md": POST})
        with patch.object(pruefung, "fall", side_effect=lambda c: (_ for _ in ()).throw(Fehler("kaputt"))
                          if c == case else real(c)):
            with self.assertRaisesRegex(Fehler, "kaputt"):
                self.run_case("linkedin-post", fake)
        self.assertEqual([], fake.commands)

    def test_repetitions_count_problems_sum_costs_and_report_pass_k(self):
        posts = iter([POST, POST.replace("#", ""), POST])

        def alternating(command, **kwargs):
            return FakeOpenWorker({"post.md": next(posts)})(command, **kwargs)

        with patch.object(pruefung, "MAX_PARALLEL", 1):
            [result] = self.run_case("linkedin-post", alternating, "pilotkunde", wiederholungen=3)
        self.assertEqual(("WACKELIG", 2, 3, False), (result["status"], result["bestanden_laeufe"], result["laeufe"],
                                                      result["bestanden"]))
        self.assertEqual([r"1/3: post.md: Muster '(?<![#\w])#\w' fehlt"], result["probleme"])
        self.assertEqual(round(3 * 0.0156, 4), result["kosten_usd"])
        self.assertAlmostEqual(2 / 3, result["pass_hoch_k"][1])
        self.assertEqual(0.0, result["pass_hoch_k"][3])
        self.assertEqual(1.0, result["pass_at_k"][2])
        self.assertEqual(3, result["fehlaufrufe"])
        lines = pruefung.verlauf_lesen("linkedin-post")
        self.assertEqual(3, len(lines))
        self.assertEqual({lines[0]["zeit"]}, {line["zeit"] for line in lines})
        self.assertEqual(pruefung.fingerabdruck("linkedin-post", spezialisten.CATALOG / "linkedin-post" / "evals"
                                                / "pilotkunde"), lines[0]["fingerabdruck"])
        self.assertEqual(__version__, lines[0]["version"])

    def test_unjudged_runs_are_kept_apart_and_fail(self):
        self.judge.return_value = {"verletzt": [], "nicht_bewertet": "HTTP 529", "tokens": {}}
        [result] = self.run_case("linkedin-post", FakeOpenWorker({"post.md": POST}), "pilotkunde", wiederholungen=2)
        self.assertEqual(("NICHT BEWERTET", False, []), (result["status"], result["bestanden"], result["probleme"]))
        self.assertEqual(["2/2: post.md: nicht bewertet: HTTP 529"], result["nicht_bewertet"])
        self.assertIsNone(result["pass_hoch_k"][1])  # no judged run: pass^k undefined
        self.assertEqual(0.03, result["kosten_usd"])  # a judge that never answered costs nothing
        self.judge.return_value = {"verletzt": [{"kriterium": "Kein Köder", "erfuellt": False,
                                                 "begruendung": "endet mit 'Gedanken?'"}],
                                   "nicht_bewertet": None, "tokens": {"input": 10}}
        [result] = self.run_case("linkedin-post", FakeOpenWorker({"post.md": POST}), "pilotkunde")
        self.assertEqual(["post.md: Rubrik nicht erfüllt: Kein Köder (endet mit 'Gedanken?')"], result["probleme"])
        self.assertEqual("FEHLER", result["status"])

    def test_lauf_uses_the_users_openworker_without_isolation(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        fake = FakeOpenWorker({"post.md": "Entwurf"})
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}), patch.object(pruefung.subprocess, "run", fake):
            result = pruefung.lauf("linkedin-post", folder, "Schreib nach post.md in {ordner}")
        self.assertEqual("completed", result["ergebnis"])
        command = fake.commands[0]
        self.assertNotIn("--isolated", command)
        self.assertNotIn("--mcp-config", command)  # linkedin-post needs no AgentKit server
        self.assertIn(str(folder.resolve()), command[command.index("--prompt") + 1])
        self.assertTrue(result["protokoll"].startswith(str(self.base / "state" / "agentkit-laeufe")))
        with self.assertRaises(Fehler):
            pruefung.lauf("linkedin-post", self.base / "fehlt", "x")

    def test_lauf_refuses_real_data_before_starting_any_process(self):
        os.environ.pop("AGENTKIT_LAUFORDNER", None)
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
            self.run_case("bmd-buchungsvorschlag", process, "oktober")
        args, kwargs = process.call_args
        self.assertNotIn("PAYMENT_API_KEY", kwargs["env"])
        self.assertEqual(subprocess.DEVNULL, kwargs["stdin"])
        self.assertIn("--max-iterations", args[0])

    def test_wrong_folder_and_stop_are_refused_before_scanning(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        (folder / "STOP").touch()
        with patch.object(pruefung, "dateistand") as scan:
            for path in (self.base, folder):
                with self.assertRaises(Fehler):
                    pruefung.lauf_beobachten("linkedin-post", path, "Text")
            scan.assert_not_called()

    def test_lauf_lends_skills_and_removes_only_its_own(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        skills = self.base / "state" / "skills"
        (skills / "ki-floskeln").mkdir(parents=True)
        (skills / "ki-floskeln" / "eigen.md").write_text("vom Nutzer", encoding="utf-8")
        seen = []

        def records_skills(command, **kwargs):
            seen.append(sorted(p.name for p in skills.iterdir() if p.is_dir()))
            seen.append((skills / "linkedin-format" / "SKILL.md").is_file())
            return FakeOpenWorker({"post.md": "x"})(command, **kwargs)

        with patch.object(pruefung.subprocess, "run", records_skills):
            pruefung.lauf("linkedin-post", folder, "x")
        self.assertEqual([["ki-floskeln", "linkedin-format"], True], seen)
        self.assertEqual(["ki-floskeln"], [p.name for p in skills.iterdir()])
        self.assertEqual(["eigen.md"], [p.name for p in (skills / "ki-floskeln").iterdir()])

        def crashes(command, **kwargs):
            raise subprocess.TimeoutExpired(command, 5)

        with patch.object(pruefung.subprocess, "run", crashes), self.assertRaises(subprocess.TimeoutExpired):
            pruefung.lauf("linkedin-post", folder, "x")
        self.assertEqual(["ki-floskeln"], [p.name for p in skills.iterdir()])

    def test_two_parallel_lauf_share_borrowed_skills(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        skills = self.base / "state" / "skills"
        both_running = threading.Barrier(2, timeout=10)
        seen = []

        def waits_for_the_other(command, **kwargs):
            both_running.wait()  # both runs are inside OpenWorker now
            seen.append((skills / "linkedin-format" / "SKILL.md").is_file())
            both_running.wait()  # neither has given anything back yet
            return FakeOpenWorker({"post.md": "x"})(command, **kwargs)

        with patch.object(pruefung.subprocess, "run", waits_for_the_other), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: pruefung.lauf("linkedin-post", folder, "x"), range(2)))
        self.assertEqual(["completed", "completed"], [r["ergebnis"] for r in results])
        self.assertEqual([True, True], seen)
        self.assertEqual([], list(skills.iterdir()))

    def test_borrowed_skill_stays_until_the_last_run_gives_it_back(self):
        skills = self.base / "state" / "skills"
        first = pruefung._skills_leihen("linkedin-post", skills)
        second = pruefung._skills_leihen("linkedin-post", skills)
        self.assertEqual(first.skills, second.skills)
        self.assertNotEqual(first.besitzer, second.besitzer)  # threads of one process share the pid
        owners = json.loads((skills / pruefung_ausleihe.COUNTER_NAME).read_text(encoding="utf-8"))
        self.assertEqual({skill: [first.besitzer, second.besitzer] for skill in first.skills},
                         {skill: [o["id"] for o in users] for skill, users in owners.items()})
        self.assertEqual({os.getpid()}, {o["pid"] for users in owners.values() for o in users})
        pruefung._skills_zurueckgeben(skills, first)
        self.assertTrue(all((skills / skill / "SKILL.md").is_file() for skill in first.skills))
        pruefung._skills_zurueckgeben(skills, second)
        self.assertEqual([], list(skills.iterdir()))
        self.assertFalse((skills / pruefung_ausleihe.LOCK_NAME).exists())

    def test_unreadable_counter_never_removes_a_folder(self):
        skills = self.base / "state" / "skills"
        (skills / "linkedin-format").mkdir(parents=True)
        (skills / pruefung_ausleihe.COUNTER_NAME).write_text("{kaputt", encoding="utf-8")
        borrowed = pruefung._skills_leihen("linkedin-post", skills)
        self.assertNotIn("linkedin-format", borrowed.skills)
        pruefung._skills_zurueckgeben(skills, borrowed)
        self.assertTrue((skills / "linkedin-format").is_dir())
        broken = {"ki-floskeln": True, "x": 0, "y": [1], "z": [{"id": "a", "pid": True, "start": 1.0}],
                  "w": [{"id": "a", "pid": 1, "start": "gestern"}], "v": "drei",
                  "u": [{"id": "a", "pid": 2 ** 40, "start": 1.0}], "t": [{"id": "a", "pid": -1, "start": 1.0}]}
        (skills / pruefung_ausleihe.COUNTER_NAME).write_text(json.dumps(broken), encoding="utf-8")
        self.assertEqual({}, pruefung_ausleihe._zaehler_lesen(skills))
        (skills / pruefung_ausleihe.COUNTER_NAME).write_text("[1]", encoding="utf-8")
        self.assertEqual({}, pruefung_ausleihe._zaehler_lesen(skills))

    def test_lost_counter_keeps_the_folder_another_run_may_use(self):
        skills = self.base / "state" / "skills"
        borrowed = pruefung._skills_leihen("linkedin-post", skills)
        (skills / pruefung_ausleihe.COUNTER_NAME).write_text("{kaputt", encoding="utf-8")
        second = pruefung._skills_leihen("linkedin-post", skills)  # takes the folders for the user's
        self.assertEqual((), second.skills)
        pruefung._skills_zurueckgeben(skills, borrowed)
        self.assertTrue(all((skills / skill / "SKILL.md").is_file() for skill in borrowed.skills))

    def test_counter_write_is_atomic_and_cleans_up(self):
        skills = self.base / "state" / "skills"
        skills.mkdir(parents=True)
        one = {"linkedin-format": [pruefung_ausleihe._besitzer()]}
        pruefung_ausleihe._zaehler_schreiben(skills, one)
        with patch.object(pruefung.os, "replace", side_effect=PermissionError("belegt")), \
                self.assertRaises(PermissionError):
            pruefung_ausleihe._zaehler_schreiben(skills, {"linkedin-format": one["linkedin-format"] * 2})
        self.assertEqual([pruefung_ausleihe.COUNTER_NAME], [p.name for p in skills.iterdir()])
        self.assertEqual(one, pruefung_ausleihe._zaehler_lesen(skills))
        pruefung._skills_zurueckgeben(skills, pruefung_ausleihe.Ausleihe("x", ()))  # nothing borrowed: no lock
        self.assertEqual(one, pruefung_ausleihe._zaehler_lesen(skills))

    def test_failed_copy_leaves_no_half_folder_and_no_count(self):
        skills = self.base / "state" / "skills"
        real = shutil.copytree
        calls = []

        def second_fails(src, dst, **kwargs):
            calls.append(dst)
            real(src, dst, **kwargs)
            if len(calls) == 2:
                raise OSError("Platte voll")

        with patch.object(pruefung.shutil, "copytree", second_fails), self.assertRaises(OSError):
            pruefung._skills_leihen("linkedin-post", skills)
        self.assertEqual(2, len(calls))
        self.assertEqual([], list(skills.iterdir()))

    def test_stale_lock_is_taken_over_fresh_one_waits(self):
        skills = self.base / "state" / "skills"
        skills.mkdir(parents=True)
        lock = skills / pruefung_ausleihe.LOCK_NAME
        lock.write_text(f"{os.getpid()} 2026-12-08T10:00:00", encoding="utf-8")
        with patch.object(pruefung_ausleihe, "LOCK_WAIT_SECONDS", 0), self.assertRaisesRegex(Fehler, "richtet gerade die Skills ein"):
            pruefung._skills_leihen("linkedin-post", skills)
        self.assertEqual([], [p for p in skills.iterdir() if p.is_dir()])
        old = time.time() - pruefung_ausleihe.LOCK_STALE_SECONDS - 60
        os.utime(lock, (old, old))
        borrowed = pruefung._skills_leihen("linkedin-post", skills)
        self.assertTrue(borrowed.skills)
        self.assertFalse(lock.exists())
        pruefung._skills_zurueckgeben(skills, borrowed)
        self.assertFalse(pruefung_ausleihe._sperre_veraltet(lock))  # a missing lock is not stale

    def test_lock_of_an_ended_process_is_taken_over_at_once(self):
        skills = self.base / "state" / "skills"
        skills.mkdir(parents=True)
        lock = skills / pruefung_ausleihe.LOCK_NAME
        lock.write_text(f"{dead_pid()} 2026-12-08T10:00:00", encoding="utf-8")
        with patch.object(pruefung_ausleihe, "LOCK_WAIT_SECONDS", 0):
            borrowed = pruefung._skills_leihen("linkedin-post", skills)
        self.assertTrue(borrowed.skills)
        pruefung._skills_zurueckgeben(skills, borrowed)
        for content in ("", "keine-pid"):  # a lock being written right now is not stale
            lock.write_text(content, encoding="utf-8")
            self.assertFalse(pruefung_ausleihe._sperre_veraltet(lock))

    def write_owners(self, owners):
        skills = self.base / "state" / "skills"
        shutil.copytree(spezialisten.SKILLS / "linkedin-format", skills / "linkedin-format")
        (skills / pruefung_ausleihe.COUNTER_NAME).write_text(json.dumps({"linkedin-format": owners}), encoding="utf-8")
        return skills

    def test_owner_of_a_killed_run_is_cleaned_up(self):
        skills = self.write_owners([{"id": "tot", "pid": dead_pid(), "start": time.time()}])
        borrowed = pruefung._skills_leihen("linkedin-post", skills)
        self.assertIn("linkedin-format", borrowed.skills)
        owners = pruefung_ausleihe._zaehler_lesen(skills)
        self.assertEqual({skill: [borrowed.besitzer] for skill in borrowed.skills},
                         {skill: [o["id"] for o in users] for skill, users in owners.items()})
        pruefung._skills_zurueckgeben(skills, borrowed)
        self.assertEqual([], list(skills.iterdir()))  # healed: no folder, no counter

    def test_living_owner_keeps_the_folder(self):
        alive = {"id": "lebt", "pid": os.getpid() + 1, "start": time.time()}
        skills = self.write_owners([alive])
        with patch.object(pruefung_ausleihe, "_prozess_lebt", return_value=True):
            borrowed = pruefung._skills_leihen("linkedin-post", skills)
            pruefung._skills_zurueckgeben(skills, borrowed)
        self.assertTrue((skills / "linkedin-format" / "SKILL.md").is_file())
        self.assertEqual({"linkedin-format": [alive]}, pruefung_ausleihe._zaehler_lesen(skills))

    def test_owner_older_than_six_hours_counts_as_dead(self):
        old = time.time() - pruefung_ausleihe.OWNER_MAX_AGE_SECONDS - 60
        skills = self.write_owners([{"id": "alt", "pid": os.getpid() + 1, "start": old}])
        with patch.object(pruefung_ausleihe, "_prozess_lebt", return_value=True):  # e.g. the pid was reused
            pruefung._skills_zurueckgeben(skills, pruefung._skills_leihen("linkedin-post", skills))
        self.assertEqual([], list(skills.iterdir()))

    def test_count_of_an_older_agentkit_expires_by_age(self):
        skills = self.write_owners(2)
        counter = skills / pruefung_ausleihe.COUNTER_NAME
        owners = pruefung_ausleihe._zaehler_lesen(skills)
        self.assertEqual([0], [o["pid"] for o in owners["linkedin-format"]])  # one stand-in suffices
        counter.write_text(json.dumps({"linkedin-format": 10 ** 12}), encoding="utf-8")
        self.assertEqual(1, len(pruefung_ausleihe._zaehler_lesen(skills)["linkedin-format"]))
        counter.write_text(json.dumps({"linkedin-format": 2}), encoding="utf-8")
        pruefung._skills_zurueckgeben(skills, pruefung._skills_leihen("linkedin-post", skills))
        self.assertTrue((skills / "linkedin-format").is_dir())  # unknown owners may still run
        old = time.time() - pruefung_ausleihe.OWNER_MAX_AGE_SECONDS - 60
        counter.write_text(json.dumps({"linkedin-format": 2}), encoding="utf-8")
        os.utime(counter, (old, old))
        pruefung._skills_zurueckgeben(skills, pruefung._skills_leihen("linkedin-post", skills))
        self.assertEqual([], list(skills.iterdir()))

    def test_ctrl_c_during_lauf_gives_the_skills_back(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        skills = self.base / "state" / "skills"

        def interrupted(command, **kwargs):
            self.assertTrue((skills / "linkedin-format").is_dir())
            raise KeyboardInterrupt

        with patch.object(pruefung.subprocess, "run", interrupted):
            result = pruefung.lauf("linkedin-post", folder, "x")
            code, out = cli_run("lauf", "linkedin-post", "--ordner", str(folder), "--auftrag", "x")
        self.assertEqual("abgebrochen", result["ergebnis"])
        self.assertIn("Strg+C", result["fehler"])
        self.assertEqual([], list(skills.iterdir()))
        self.assertEqual(1, code)
        self.assertIn("Ergebnis: abgebrochen", out)
        self.assertIn("Fehler: Mit Strg+C abgebrochen.", out)
        with patch.object(pruefung.subprocess, "run", interrupted):
            code, out = cli_run("lauf", "linkedin-post", "--ordner", str(folder), "--auftrag", "x", "--json")
        self.assertEqual(1, code)
        self.assertEqual("abgebrochen", json.loads(out)["ergebnis"])

    def test_ctrl_c_after_openworker_finished_keeps_the_real_result(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        skills = self.base / "state" / "skills"
        give_back = pruefung._skills_zurueckgeben

        def interrupted_once(*args):
            give_back(*args)
            raise KeyboardInterrupt

        with patch.object(pruefung.subprocess, "run", FakeOpenWorker({"post.md": "x"})),                 patch.object(pruefung, "_skills_zurueckgeben", side_effect=interrupted_once):
            result = pruefung.lauf("linkedin-post", folder, "x")
        self.assertEqual(("completed", None), (result["ergebnis"], result["fehler"]))
        self.assertEqual([], list(skills.iterdir()))

    def test_lauf_beobachten_names_written_files_and_survives_a_late_ctrl_c(self):
        folder = self.base / "Mandant"
        folder.mkdir()
        (folder / "alt.md").write_text("bleibt", encoding="utf-8")
        with patch.object(pruefung.subprocess, "run", FakeOpenWorker({"post.md": "x"})):
            seen = pruefung.lauf_beobachten("linkedin-post", folder, "Schreib nach {ordner}/post.md")
        self.assertEqual(("completed", True, False),
                         (seen.ergebnis["ergebnis"], seen.ergebnis["dateiliste_vollstaendig"], seen.unterbrochen))
        self.assertEqual([folder.resolve() / "post.md"], seen.geschrieben)
        complete = pruefung.dateistand(folder)
        with patch.object(pruefung.subprocess, "run", FakeOpenWorker({"post.md": "y"})),                 patch.object(pruefung, "dateistand", return_value=complete),                 patch.object(pruefung, "_erfassen", side_effect=KeyboardInterrupt):
            late = pruefung.lauf_beobachten("linkedin-post", folder, "x")
        self.assertEqual(("completed", False, True, []),
                         (late.ergebnis["ergebnis"], late.ergebnis["dateiliste_vollstaendig"], late.unterbrochen,
                          late.geschrieben))
        with self.assertRaisesRegex(Fehler, "Ordner fehlt"):
            pruefung.lauf_beobachten("linkedin-post", self.base / "fehlt", "x")

    def test_ctrl_c_during_pruefen_ends_with_a_message(self):
        def interrupted(command, **kwargs):
            raise KeyboardInterrupt

        with self.assertRaisesRegex(Fehler, "abgebrochen"):
            self.run_case("linkedin-post", interrupted, wiederholungen=2)
        with patch.object(pruefung.subprocess, "run", interrupted):
            code, _ = cli_run("pruefen", "linkedin-post")
        self.assertEqual(2, code)

    def test_unwritable_history_only_warns(self):
        err = io.StringIO()
        with patch.object(pruefung, "verlauf_schreiben", side_effect=PermissionError(13, "Zugriff verweigert")), \
                contextlib.redirect_stderr(err):
            [result] = self.run_case("linkedin-post", FakeOpenWorker({"post.md": POST}), "pilotkunde")
        self.assertTrue(result["bestanden"], result["probleme"])
        self.assertIn("Warnung: Verlauf nicht geschrieben", err.getvalue())
        self.assertIn("Zugriff verweigert", err.getvalue())

    def test_kalibrieren_runs_only_the_judge_on_both_examples(self):
        def judge(auftrag, datei, inhalt, kriterien, referenz=None, verboten=()):
            bad = "Seht ihr das auch so?" in inhalt
            return {"verletzt": [{"kriterium": kriterien[0], "erfuellt": False, "begruendung": "Köder"}] if bad else [],
                    "nicht_bewertet": None, "tokens": {"input": 1000, "output": 1000}}

        self.judge.side_effect = judge
        good, bad = pruefung.kalibrieren("linkedin-post")
        self.assertEqual(("beispiel_gut", True, True, []), (good["beispiel"], good["soll_bestehen"], good["stimmt"],
                                                            good["probleme"]))
        self.assertEqual(("beispiel_schlecht", True, 0.0006), (bad["beispiel"], bad["stimmt"], bad["kosten_usd"]))
        case = spezialisten.CATALOG / "linkedin-post" / "evals" / "pilotkunde"
        self.assertEqual((case / "beispiel_gut" / "post.md").read_text(encoding="utf-8").split(),
                         self.judge.call_args_list[0].args[2].split())
        code, out = cli_run("pruefen", "linkedin-post", "--kalibrieren")
        self.assertEqual(0, code)
        self.assertIn("OK     linkedin-post/pilotkunde/beispiel_schlecht  soll durchfallen", out)
        self.assertIn("Bewertungsmodell stimmt bei 2 von 2 Beispielen.", out)
        self.judge.side_effect = None  # now the judge passes everything: the bad example slips through
        code, out = cli_run("pruefen", "--kalibrieren")
        self.assertEqual(1, code)
        self.assertIn("FEHLER linkedin-post/pilotkunde/beispiel_schlecht", out)
        with self.assertRaisesRegex(Fehler, "Rubrik"):
            pruefung.kalibrieren("finanzanalyse")
        self.assertEqual(2, cli_run("pruefen", "finanzanalyse", "--kalibrieren")[0])
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}), self.assertRaisesRegex(Fehler, "ANTHROPIC_API_KEY"):
            pruefung.kalibrieren("linkedin-post")

    def test_cli_reports_repetitions_and_history(self):
        fake = FakeOpenWorker({"Analyse/2026_1/memo.md": GOOD_MEMO, "Analyse/2026_1/zahlen.csv": ""},
                              trajectory=TRAJECTORY)
        with patch.object(pruefung.subprocess, "run", with_figures(fake)), \
                patch.object(pruefung.tempfile, "gettempdir", return_value=str(self.base)):
            code, out = cli_run("pruefen", "finanzanalyse", "--fall", "musterbau", "--wiederholungen", "3")
        self.assertEqual(0, code, out)
        self.assertIn("OK 3/3 finanzanalyse/musterbau  12.5 s, 0.045 USD, Werkzeugaufrufe: 3 Fehler, 0 abgelehnt", out)
        self.assertIn("pass^1 1.00, pass^3 1.00, pass@3 1.00", out)
        self.assertEqual(3, len(fake.commands))
        code, out = cli_run("pruefen", "--verlauf", "finanzanalyse")
        self.assertEqual(0, code)
        self.assertRegex(out, r"finanzanalyse/musterbau  \S+  3/3 bestanden  anthropic:claude-haiku-5-5  [0-9a-f]{12}\n")
        with self.assertRaises(SystemExit):
            cli_run("pruefen", "finanzanalyse", "--wiederholungen", "0")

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

    def test_bmd_import_check_uses_the_office_mapping_in_the_workspace(self):
        folder = self.write("auftrag: x\nerwartet: [{datei: buchungen.csv, pruefung: bmd-import}]\n")
        (folder / "buchungen.csv").write_text(REVERSE_CHARGE, encoding="utf-8")
        item = [{"datei": "buchungen.csv", "pruefung": "bmd-import"}]
        self.assertTrue(pruefung.bewerten(item, folder))  # default mapping: code 19 is unknown
        (folder / "zuordnung.csv").write_text(OFFICE_MAPPING, encoding="utf-8-sig")
        self.assertEqual([], pruefung.bewerten(item, folder))
        (folder / "zuordnung.csv").write_text("falsch;kopf\n1;20", encoding="utf-8")
        [problem] = pruefung.bewerten(item, folder)
        self.assertTrue(problem.startswith("buchungen.csv: zuordnung.csv: Kopfzeile"), problem)

    def test_cost_estimate(self):
        self.assertIsNone(pruefung.kosten("anthropic:unbekannt", {"input": 1}))
        self.assertEqual(0.0006, pruefung.kosten("anthropic:claude-haiku-5-5", {"input": 1000, "output": 1000}))
        for invalid in ({"input": 1}, {"input": -1, "output": 0}, {"input": 0, "output": float("nan")}):
            self.assertIsNone(pruefung.kosten("anthropic:claude-haiku-5-5", invalid))

    def test_new_keys_are_validated(self):
        for text in ("auftrag: x\nerwartet: [{datei: a, muster: ['(']}]\n",
                     "auftrag: x\nerwartet: [{datei: a, enthaelt_eins: x}]\n",
                     "auftrag: x\nerwartet: [{datei: a, rubrik: ['']}]\n",
                     "auftrag: x\nerwartet: [{datei: a, referenz: r.md}]\n",
                     "auftrag: x\nerwartet: [{datei: a, rubrik: [k], referenz: ../r.md}]\n",
                     "auftrag: x\nerwartet: [{datei: a, rubrik: [k], referenz: fehlt.md}]\n",
                     "auftrag: x\nwerkzeuge: [agentkit-bmd/]\nerwartet: [{datei: a}]\n",
                     "auftrag: x\nwerkzeuge_nicht: shell\nerwartet: [{datei: a}]\n",
                     "auftrag: x\nkeine_fehlaufrufe: ja\nerwartet: [{datei: a}]\n",
                     "auftrag: x\nmax_kosten_usd: 0\nerwartet: [{datei: a}]\n",
                     "auftrag: x\nmax_sekunden: true\nerwartet: [{datei: a}]\n"):
            with self.subTest(text=text), self.assertRaises(Fehler):
                pruefung.fall(self.write(text))
        folder = self.write("auftrag: x\nwerkzeuge: [agentkit-bmd/bmd_import_pruefen]\nwerkzeuge_nicht: [run_shell]\n"
                            "keine_fehlaufrufe: true\nmax_kosten_usd: 0.5\nmax_sekunden: 600\n"
                            "erwartet: [{datei: a, rubrik: [k], referenz: r.md}]\n")
        (folder / "r.md").write_text("gut", encoding="utf-8")
        spec = pruefung.fall(folder)
        self.assertEqual((["mcp__agentkit-bmd__bmd_import_pruefen"], ["run_shell"], True, 0.5, 600.0),
                         (spec["werkzeuge"], spec["werkzeuge_nicht"], spec["keine_fehlaufrufe"],
                          spec["max_kosten_usd"], spec["max_sekunden"]))
        copy = folder.parent / (folder.name + "-kopie")
        (folder / "beispiel_gut").mkdir()
        shutil.copytree(folder, copy, ignore=pruefung._ignored(spec))
        self.addCleanup(shutil.rmtree, copy)
        self.assertEqual([], sorted(p.name for p in copy.iterdir()))

    def test_any_of_patterns_and_newest_file(self):
        folder = self.write("auftrag: x\nerwartet: [{datei: a}]\n")
        (folder / "a").mkdir()
        (folder / "a" / "post.md").write_text("alt: ein halber Arbeitstag", encoding="utf-8")
        newer = folder / "b" / "post.md"
        newer.parent.mkdir()
        newer.write_text("neu: zwei Tage", encoding="utf-8")
        stamp = time.time()
        os.utime(folder / "a" / "post.md", (stamp - 60, stamp - 60))
        item = {"datei": "*/post.md", "enthaelt_eins": ["halbe", "zwei"], "muster": [r"halbe[nr]?\s+(Arbeits)?tag"]}
        self.assertEqual(["*/post.md: Muster 'halbe[nr]?\\s+(Arbeits)?tag' fehlt"], pruefung.bewerten([item], folder))
        os.utime(folder / "a" / "post.md", (stamp + 60, stamp + 60))
        self.assertEqual([], pruefung.bewerten([item], folder))
        self.assertEqual(["*/post.md: keines von ['Stunde', 'Woche'] kommt vor"],
                         pruefung.bewerten([{"datei": "*/post.md", "enthaelt_eins": ["Stunde", "Woche"]}], folder))
        self.assertEqual([], pruefung.bewerten([{"datei": "*/post.md", "muster": ["HALBER"]}], folder))

    def test_budget(self):
        spec = {"max_kosten_usd": 0.5, "max_sekunden": 60.0}
        self.assertEqual([], pruefung._budget_probleme(spec, 59, 0.5))
        self.assertEqual(["Kosten 0.600 USD, erlaubt 0.500 USD", "Dauer 61 s, erlaubt 60 s"],
                         pruefung._budget_probleme(spec, 61, 0.6))
        self.assertEqual(["Kosten unbekannt, Budget max_kosten_usd nicht prüfbar",
                          "Dauer unbekannt, Budget max_sekunden nicht prüfbar"],
                         pruefung._budget_probleme(spec, None, None))
        self.assertEqual([], pruefung._budget_probleme({"max_kosten_usd": None, "max_sekunden": None}, None, None))


class OktoberCaseTests(unittest.TestCase):
    """The controlling case must book by the Austrian EKR: class 6 is personnel only."""

    CASE = spezialisten.CATALOG / "controlling-monatsbericht" / "evals" / "oktober"

    def rows(self, name):
        lines = (self.CASE / name).read_text(encoding="utf-8").splitlines()[1:]
        return [line.split(";") for line in lines if line]

    def test_accounts_follow_ekr_classes(self):
        for name in ("ist.csv", "soll.csv"):
            accounts = {row[2]: row[1] for row in self.rows(name)}
            self.assertEqual({"Umsatzerloese": "4000", "Wareneinsatz": "5000", "Personalaufwand": "6200",
                              "Miete": "7400", "Werbung": "7650"}, accounts)
        self.assertIn("Konto 7650 Werbung", (self.CASE / "belege.md").read_text(encoding="utf-8"))
        self.assertIn("7650", pruefung.fall(self.CASE)["erwartet"][0]["enthaelt"])

    def test_totals(self):
        ist = {row[1]: int(row[3]) for row in self.rows("ist.csv")}
        soll = {row[1]: int(row[3]) for row in self.rows("soll.csv")}
        costs = ("5000", "6200", "7400", "7650")
        self.assertEqual((102_000, 96_500), (sum(ist[k] for k in costs), sum(soll[k] for k in costs)))
        self.assertEqual(3_400, ist["7650"] - soll["7650"])  # Messe 3.200 explains most of it


class ToolCheckTests(unittest.TestCase):
    """The recorded trajectory of a musterbau run: kennzahlen_berechnen ok, memo_schreiben failed once, then ok."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_folder = Path(tmp.name)
        shutil.copyfile(TRAJECTORY, self.run_folder / "trajectory.json")
        self.calls = pruefung.werkzeugaufrufe(self.run_folder)

    def check(self, **spec):
        return pruefung.werkzeug_probleme(spec, self.calls)

    def test_parser_reads_every_call_and_its_outcome(self):
        names = [c["name"] for c in self.calls]
        self.assertEqual(["todo_write", "mcp__agentkit-finanzanalyse__kennzahlen_berechnen"], names[:2])
        self.assertEqual([True, True, False, True], [c["ok"] for c in self.calls])

    def test_required_tools(self):
        required = [pruefung.werkzeugname("agentkit-finanzanalyse/kennzahlen_berechnen"),
                    pruefung.werkzeugname("agentkit-finanzanalyse/memo_schreiben")]
        self.assertEqual([], self.check(werkzeuge=required))
        self.assertEqual(["Werkzeug mcp__agentkit-bmd__bmd_import_pruefen: nie aufgerufen"],
                         self.check(werkzeuge=["mcp__agentkit-bmd__bmd_import_pruefen"]))
        self.assertEqual([], self.check())

    def test_forbidden_tools_and_failed_calls(self):
        self.assertEqual(["Werkzeug todo_write: 1× aufgerufen, darf nicht vorkommen"],
                         self.check(werkzeuge_nicht=["todo_write", "run_shell"]))
        self.assertEqual(["1 fehlgeschlagene Werkzeugaufrufe: mcp__agentkit-finanzanalyse__memo_schreiben"],
                         self.check(keine_fehlaufrufe=True))

    def test_only_failed_calls_and_unreadable_trajectories(self):
        trajectory = json.loads((self.run_folder / "trajectory.json").read_text(encoding="utf-8"))
        trajectory["steps"] = [s for s in trajectory["steps"] if s["step_id"] != 6]
        trajectory["steps"].append({"source": "agent", "tool_calls": [{"tool_call_id": "x", "function_name": "y"}]})
        (self.run_folder / "trajectory.json").write_text(json.dumps(trajectory), encoding="utf-8")
        calls = pruefung.werkzeugaufrufe(self.run_folder)
        self.assertEqual(["Werkzeug mcp__agentkit-finanzanalyse__memo_schreiben: 1× aufgerufen, nie erfolgreich",
                          "Werkzeug y: 1× aufgerufen, nie erfolgreich"],
                         pruefung.werkzeug_probleme({"werkzeuge": [
                             "mcp__agentkit-finanzanalyse__memo_schreiben", "y"]}, calls))
        self.assertFalse(pruefung_fall._failed('{"error": null, "ergebnis": 1}'))
        self.assertTrue(pruefung_fall._failed({"error": "MCP tool error"}))
        for broken in ("kein json", "[]", '{"steps": 3}'):
            (self.run_folder / "trajectory.json").write_text(broken, encoding="utf-8")
            self.assertIsNone(pruefung.werkzeugaufrufe(self.run_folder))
        self.assertEqual(["Werkzeuge: trajectory.json fehlt oder ist unlesbar"],
                         pruefung.werkzeug_probleme({"keine_fehlaufrufe": True}, None))


class PassKTests(unittest.TestCase):
    def test_edge_cases(self):
        self.assertEqual(1.0, pruefung.pass_hoch_k(3, 3, 3))
        self.assertEqual(0.0, pruefung.pass_hoch_k(3, 2, 3))
        self.assertAlmostEqual(1 / 3, pruefung.pass_hoch_k(3, 2, 2))
        self.assertAlmostEqual(2 / 3, pruefung.pass_at_k(3, 1, 2))
        self.assertEqual(1.0, pruefung.pass_at_k(3, 2, 2))
        self.assertEqual(0.0, pruefung.pass_at_k(3, 0, 3))
        for function in (pruefung.pass_hoch_k, pruefung.pass_at_k):
            self.assertIsNone(function(2, 2, 3))  # n < k
            self.assertIsNone(function(0, 0, 1))
            self.assertIsNone(function(3, 3, 0))

    def test_status(self):
        self.assertEqual(["OK", "FEHLER", "WACKELIG", "NICHT BEWERTET"],
                         [pruefung._status(3, 3, 0), pruefung._status(3, 0, 1), pruefung._status(3, 2, 0),
                          pruefung._status(3, 2, 1)])


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.dict(os.environ, {"COWORKER_STATE_DIR": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def entry(self, zeit, bestanden, finger="aaaaaaaaaaaa", fall="musterbau"):
        return json.dumps({"zeit": zeit, "spezialist": "finanzanalyse", "fall": fall, "fingerabdruck": finger,
                           "bestanden": bestanden, "modell": "m"})

    def test_broken_lines_are_skipped_and_marks_set(self):
        self.assertEqual([], pruefung.verlauf_lesen())
        lines = [self.entry("1", True), "kaputt{", "[1, 2]", '{"zeit": "2"}', self.entry("2", True),
                 self.entry("2", False, "bbbbbbbbbbbb"), self.entry("3", True, fall="anderer"),
                 json.dumps({"zeit": "9", "spezialist": "linkedin-post", "fall": "p", "fingerabdruck": "c",
                             "bestanden": True})]
        target = pruefung.verlauf_datei()
        target.parent.mkdir(parents=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        entries = pruefung.verlauf_lesen("finanzanalyse")
        self.assertEqual(4, len(entries))
        musterbau, anderer = pruefung.verlauf_auswerten(entries)
        self.assertEqual((1, 2, ["REGRESSION", "NEU"]), (musterbau["bestanden_laeufe"], musterbau["laeufe"],
                                            musterbau["markierungen"]))
        self.assertEqual([], anderer["markierungen"])
        with target.open("a", encoding="utf-8") as handle:
            handle.write(self.entry("4", False, "bbbbbbbbbbbb") + "\n")
        # the batch before was already failing and the fingerprint is unchanged: nothing to mark
        self.assertEqual([], pruefung.verlauf_auswerten(pruefung.verlauf_lesen("finanzanalyse"))[0]["markierungen"])

    def test_regression_and_cli(self):
        target = pruefung.verlauf_datei()
        target.parent.mkdir(parents=True)
        target.write_text("\n".join([self.entry("1", True), self.entry("2", False)]) + "\n", encoding="utf-8")
        [report] = pruefung.verlauf_auswerten(pruefung.verlauf_lesen())
        self.assertEqual(["REGRESSION"], report["markierungen"])
        code, out = cli_run("pruefen", "finanzanalyse", "--verlauf")
        self.assertEqual(1, code)
        self.assertIn("finanzanalyse/musterbau  2  0/1 bestanden  m  aaaaaaaaaaaa  REGRESSION", out)
        code, out = cli_run("pruefen", "--verlauf", "linkedin-post")
        self.assertEqual(0, code)
        self.assertIn("Noch kein Verlauf", out)

    def test_release_requires_one_current_passing_batch_per_case_and_model(self):
        name = "finanzanalyse"
        case = spezialisten.CATALOG / name / "evals" / "musterbau"
        stamp = pruefung.fingerabdruck(name, case)
        ok = {"bestanden": True, "probleme": [], "nicht_bewertet": [], "sekunden": 1, "kosten_usd": 0}
        self.enterContext(patch.object(spezialisten, "ids", return_value=[name]))
        self.enterContext(patch.object(pruefung, "faelle", return_value=[case]))
        self.assertEqual(1, cli_run("abnahme", "--modell", "m")[0])
        for n in (1, 2, 3):
            pruefung.verlauf_schreiben(name, case, "m", [ok] * n)
            self.assertEqual(int(n < 3), cli_run("abnahme", "--modell", "m")[0])
        self.assertEqual("anderes Modell", pruefung.modellabnahme("x")[0]["status"])
        with patch.object(pruefung, "fingerabdruck", return_value=stamp + "x"):
            self.assertEqual("veraltet", pruefung.modellabnahme("m")[0]["status"])
        pruefung.verlauf_schreiben(name, case, "m", [ok, ok, {**ok, "bestanden": False}])
        self.assertIn("REGRESSION", pruefung.modellabnahme("m")[0]["status"])

    def test_git_sha_and_fingerprint(self):
        sha = pruefung_verlauf._git_sha()
        self.assertTrue(sha is None or len(sha) == 12)
        with patch.object(pruefung.subprocess, "Popen", side_effect=OSError("kein git")):
            self.assertIsNone(pruefung_verlauf._git_sha())
        with patch.object(pruefung.subprocess, "Popen") as hanging:
            proc = hanging.return_value.__enter__.return_value
            proc.communicate.side_effect = subprocess.TimeoutExpired("git", 10)
            self.assertIsNone(pruefung_verlauf._git_sha())
        proc.kill.assert_called_once()
        case = spezialisten.CATALOG / "finanzanalyse" / "evals" / "musterbau"
        self.assertRegex(pruefung.fingerabdruck("finanzanalyse", case), r"^[0-9a-f]{12}$")



class ProcessCheckTests(unittest.TestCase):
    """Whether the owner of a borrowed skill still runs; os.kill(pid, 0) only on POSIX."""

    def test_this_process_lives_an_ended_one_does_not(self):
        self.assertTrue(pruefung_ausleihe._prozess_lebt(os.getpid()))
        self.assertTrue(pruefung_ausleihe._prozess_lebt(0))  # unknown owner: its age decides
        self.assertFalse(pruefung_ausleihe._prozess_lebt(dead_pid()))

    def test_posix_check_with_signal_zero(self):
        cases = [(None, True), (ProcessLookupError(), False), (PermissionError(), True), (OSError(), True)]
        for error, alive in cases:
            with self.subTest(error=error), patch.object(pruefung_ausleihe, "WINDOWS", False), \
                    patch.object(pruefung.os, "kill", side_effect=error) as kill:
                self.assertEqual(alive, pruefung_ausleihe._prozess_lebt(4711))
                kill.assert_called_once_with(4711, 0)

    def test_windows_never_sends_a_signal(self):
        with patch.object(pruefung_ausleihe, "WINDOWS", True), patch.object(pruefung.os, "kill") as kill, \
                patch.object(pruefung_ausleihe, "_windows_prozess_lebt", return_value=False) as check:
            self.assertFalse(pruefung_ausleihe._prozess_lebt(4711))
        kill.assert_not_called()
        check.assert_called_once_with(4711)

    def test_pids_out_of_range_are_never_checked(self):
        with patch.object(pruefung.os, "kill") as kill,                 patch.object(pruefung_ausleihe, "_windows_prozess_lebt") as check:
            for pid in (-1, 0, pruefung_ausleihe.MAX_PID, 10 ** 20):
                self.assertTrue(pruefung_ausleihe._prozess_lebt(pid))
        kill.assert_not_called()
        check.assert_not_called()

    def test_broken_lock_content_is_not_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / pruefung_ausleihe.LOCK_NAME
            for content in ("² x", "99999999999999999999 x", "-5 x"):
                lock.write_text(content, encoding="utf-8")
                self.assertFalse(pruefung_ausleihe._sperre_veraltet(lock))

    def test_owner_with_a_start_in_the_future_expires(self):
        future = time.time() + pruefung_ausleihe.OWNER_MAX_AGE_SECONDS + 60
        self.assertTrue(pruefung_ausleihe._tot({"id": "x", "pid": os.getpid(), "start": future}))
        self.assertFalse(pruefung_ausleihe._tot({"id": "x", "pid": os.getpid(), "start": time.time()}))


if __name__ == "__main__":
    unittest.main()
