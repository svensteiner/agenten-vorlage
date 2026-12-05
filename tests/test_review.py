"""Code review: the worker sees a copy of the change, the host checks every finding's location."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import review
from agentkit.contracts import ContractError

from tests.test_coding import git

BASE = "def bester_monat(umsaetze):\n    return umsaetze.index(max(umsaetze)) + 1\n"
CHANGED = ("def durchschnitt(umsaetze):\n    return sum(umsaetze) / len(umsaetze)\n\n\n" + BASE)
FINDINGS = ("# Review\n\n- [hoch] statistik.py:2 – Leere Liste: ZeroDivisionError.\n"
            "- [niedrig] statistik.py:6 – Kein Test.\n")


class FakeEngine:
    """Stands in for the model run: records what it saw and writes a review."""

    text = FINDINGS
    seen: dict = {}

    def __init__(self, agent, workspace, backend, **kwargs):
        self.workspace, self.kwargs = Path(workspace), kwargs

    def run(self, task):
        assert self.kwargs["write_policy"].paths == ("review.md",)
        FakeEngine.seen = {"task": task, "files": sorted(p.relative_to(self.workspace).as_posix()
                                                         for p in self.workspace.rglob("*") if p.is_file()),
                           "diff": (self.workspace / "aenderungen.txt").read_text(encoding="utf-8")}
        (self.workspace / "review.md").write_text(self.text, encoding="utf-8")
        return {"status": "completed"}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()
        (self.repo / "statistik.py").write_text(BASE, encoding="utf-8")
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "start")
        (self.repo / "statistik.py").write_text(CHANGED, encoding="utf-8")

    def run_with(self, text=FINDINGS, basis="HEAD"):
        FakeEngine.text = text
        with patch("agentkit.engine.Engine", FakeEngine):
            return review.run(self.repo, "Durchschnitt berechnen", backend=None, basis=basis)

    def test_worker_sees_only_the_diff_and_changed_files_and_repo_stays_untouched(self):
        (self.repo / "neu.py").write_text("x = 1\n", encoding="utf-8")
        (self.repo / ".env").write_text("TOKEN=geheim\n", encoding="utf-8")
        report = self.run_with()
        self.assertEqual(["aenderungen.txt", "dateien/neu.py", "dateien/statistik.py"],
                         FakeEngine.seen["files"])
        self.assertIn("+def durchschnitt", FakeEngine.seen["diff"])
        self.assertIn("neu.py", FakeEngine.seen["diff"])
        self.assertNotIn("geheim", FakeEngine.seen["diff"])
        self.assertEqual([".env"], report["ausgelassen"])
        self.assertIn("Durchschnitt berechnen", FakeEngine.seen["task"])
        self.assertFalse((self.repo / "review.md").exists())
        self.assertEqual({"hoch": 1, "mittel": 0, "niedrig": 1}, report["anzahl"])
        self.assertEqual([], report["nicht_nachvollziehbar"])  # a blank line before a finding is fine
        self.assertFalse(report["sauber"])
        self.assertIn("Vor Übernahme", review.summary(report))
        self.assertIn("Nicht an das Modell gegeben", review.summary(report))

    def test_finding_at_a_missing_line_or_file_is_flagged(self):
        report = self.run_with("- [mittel] statistik.py:99 – x\n- [niedrig] anderswo.py:1 – y\n")
        self.assertEqual([("statistik.py", 99), ("anderswo.py", 1)],
                         [(f["datei"], f["zeile"]) for f in report["nicht_nachvollziehbar"]])
        self.assertFalse(report["sauber"])
        self.assertIn("Stelle existiert nicht: statistik.py:99", review.summary(report))

    def test_clean_review_is_sauber(self):
        report = self.run_with("# Review\n\nKeine Befunde.\n")
        self.assertTrue(report["keine_befunde"])
        self.assertTrue(report["sauber"])
        self.assertIn("Keine schweren Befunde", review.summary(report))

    def test_dateien_prefix_is_accepted(self):
        report = self.run_with("- [mittel] dateien/statistik.py:2 – z\n")
        self.assertEqual([], report["nicht_nachvollziehbar"])

    def test_branch_against_basis_includes_committed_changes(self):
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "durchschnitt")
        self.assertIn("+def durchschnitt", review.collect(self.repo, "HEAD~1")["diff"])
        with self.assertRaisesRegex(ContractError, "Keine Änderungen"):
            review.collect(self.repo)

    def test_bad_basis_and_subfolder_are_refused(self):
        for bad in ("--output=x", "a b", "HEAD;rm"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ContractError, "Ungültige Basis"):
                review.collect(self.repo, bad)
        with self.assertRaises(ContractError):
            review.collect(self.repo, "gibtsnicht")
        (self.repo / "sub").mkdir()
        with self.assertRaisesRegex(ContractError, "Repository-Ordner"):
            review.collect(self.repo / "sub")

    def test_other_markdown_spellings_of_a_finding_count(self):
        text = "* **[Hoch]** `statistik.py:2` – leer\n1. [MITTEL] dateien/statistik.py.txt:6 – kein Test\n"
        report = self.run_with(text)
        self.assertEqual({"hoch": 1, "mittel": 1, "niedrig": 0}, report["anzahl"])
        self.assertEqual([], report["nicht_nachvollziehbar"])
        self.assertFalse(report["sauber"])

    def test_unreadable_finding_or_missing_verdict_is_not_clean(self):
        report = self.run_with("[hoch] irgendwo in der Schleife\n")
        self.assertEqual(1, len(report["nicht_nachvollziehbar"]))
        self.assertIn("nicht lesbar", review.summary(report))
        self.assertFalse(report["sauber"])
        silent = self.run_with("# Review\n\nSieht gut aus.\n")
        self.assertFalse(silent["sauber"])

    def test_secret_files_by_folder_and_content_are_left_out(self):
        (self.repo / "secrets").mkdir()
        (self.repo / "secrets" / "app.yaml").write_text("x: 1\n", encoding="utf-8")
        (self.repo / ".npmrc").write_text("registry=x\n", encoding="utf-8")
        (self.repo / "config.py").write_text('API_KEY = "abcd1234efgh5678"\n', encoding="utf-8")
        (self.repo / "schluessel.txt").write_text("-----BEGIN RSA PRIVATE KEY-----\nabc\n", encoding="utf-8")
        (self.repo / "harmlos.py").write_text("token = get_token()\n", encoding="utf-8")
        change = review.collect(self.repo)
        self.assertEqual([".npmrc", "config.py", "schluessel.txt", "secrets/app.yaml"], sorted(change["ausgelassen"]))
        self.assertEqual(["harmlos.py", "statistik.py"], change["dateien"])
        self.assertNotIn("abcd1234", change["diff"])

    def test_secret_in_a_removed_line_is_left_out(self):
        (self.repo / "alt.py").write_text('PASSWORD = "hunter2hunter2"\n', encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "alt")
        (self.repo / "alt.py").unlink()
        (self.repo / "statistik.py").write_text(BASE, encoding="utf-8")
        change = review.collect(self.repo)
        self.assertIn("alt.py", change["ausgelassen"])
        self.assertNotIn("hunter2", change["diff"])

    def test_engine_error_is_reported_not_raised(self):
        def boom(self, task):
            raise RuntimeError("Netz weg")
        with patch.object(FakeEngine, "run", boom):
            report = self.run_with()
        self.assertEqual("error", report["status"])
        self.assertFalse(report["sauber"])
        self.assertIn("Review nicht abgeschlossen", review.summary(report))


if __name__ == "__main__":
    unittest.main()
