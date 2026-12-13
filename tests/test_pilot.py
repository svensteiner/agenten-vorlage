import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from agentkit import pilot
from agentkit.mcp import Fehler
from tests.test_bmd import GOOD


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "eingang").mkdir()
        self.file = self.root / "eingang" / "vorschlag.csv"
        self.file.write_text(GOOD, encoding="utf-8")

    def record(self):
        return pilot.erfassen(self.root, "A", self.file)

    def decide(self, case, decision="geprueft"):
        return pilot.entscheiden(self.root, "A", self.file, case["case_id"], case["digest"],
                                 "pruefer-1", decision)

    def test_website_demo(self):
        self.assertEqual({"musterbetrag_eur": "288,00", "normalfall": "wartet_auf_mensch",
                          "duplikat_erkannt": True, "konto_fehlt": "gesperrt", "bestanden": True}, pilot.demo())

    def test_offline_backup_restore_keeps_decision_scope_and_stop(self):
        record = self.record()
        self.decide(record, "abgelehnt")
        (self.root / "STOP").touch()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve() / "restored"
            shutil.copytree(self.root, dest)
            csv = dest / "eingang" / self.file.name
            with self.assertRaises(Fehler):
                pilot.erfassen(dest, "A", csv)
            with closing(sqlite3.connect(dest / "pruefung.sqlite3")) as db:
                self.assertEqual("ok", db.execute("PRAGMA integrity_check").fetchone()[0])
            (dest / "STOP").unlink()
            restored = pilot.erfassen(dest, "A", csv)
            self.assertTrue(restored["bereits_erfasst"])
            self.assertEqual("abgelehnt", restored["state"])
            self.assertEqual(record["case_id"], restored["case_id"])
            self.assertEqual(record["digest"], restored["digest"])
            with self.assertRaises(Fehler):
                pilot.erfassen(dest, "B", csv)
            with self.assertRaises(Fehler):
                pilot.entscheiden(dest, "A", csv, record["case_id"], record["digest"], "p2", "geprueft")

    def test_strict_rules_keep_decimal_rates_and_net_tax(self):
        for row in ("0;7600;3300;ER;14.10.2026;ER;1;4,9;2;104,90;4,90;Ware",
                    "0;7600;3300;ER;14.10.2026;ER;1;20;6;100,00;20,00;Test"):
            self.file.write_text(GOOD.splitlines()[0] + "\n" + row, encoding="utf-8")
            self.assertEqual("wartet_auf_mensch", self.record()["state"])

    def test_linked_inputs_are_not_accepted(self):
        (self.root / "kopie.csv").hardlink_to(self.file)
        with self.assertRaisesRegex(Fehler, "Link"):
            self.record()
        self.assertFalse((self.root / "pruefung.sqlite3").exists())

    def test_valid_case_human_ownership_and_no_double_review(self):
        a = self.record()
        self.assertEqual("wartet_auf_mensch", a["state"])
        self.assertEqual("geprueft", self.decide(a)["state"])
        self.assertEqual("geprueft", self.record()["state"])
        with self.assertRaises(Fehler):
            self.decide(a)
        self.assertEqual(GOOD, self.file.read_text(encoding="utf-8"))
        self.assertNotIn(b"Bueromaterial", (self.root / "pruefung.sqlite3").read_bytes())

    def test_concurrent_retries_only_create_one_case(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            cases = list(pool.map(lambda _: self.record(), range(16)))
        self.assertEqual(1, sum(not c["bereits_erfasst"] for c in cases))
        self.assertEqual(1, len({c["case_id"] for c in cases}))
        with closing(sqlite3.connect(self.root / "pruefung.sqlite3")) as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM cases").fetchone()[0])

    def test_cent_exact_and_wrong_sign_block_even_manual_confirmation(self):
        for tax in ("19,99", "-20,00"):
            self.file.write_text(GOOD.replace(";20,00;", ";" + tax + ";"), encoding="utf-8")
            case = self.record()
            self.assertEqual("gesperrt", case["state"])
            with self.assertRaises(Fehler):
                self.decide(case)
            self.assertEqual("gesperrt", self.record()["state"])

    def test_malformed_csv_is_not_queued_for_approval(self):
        cases = (GOOD.replace(";betrag;", ";konto;betrag;"),
                 GOOD + '\n"offenes Zitat', GOOD + "\n" + GOOD.splitlines()[1].replace("120,00", "120"))
        for content in cases:
            self.file.write_text(content, encoding="utf-8")
            self.assertEqual("gesperrt", self.record()["state"])

    def test_changed_evidence_refused_and_stop_blocks_both_paths(self):
        case = self.record()
        self.file.write_text(GOOD + "\n", encoding="utf-8")
        with self.assertRaisesRegex(Fehler, "geändert"):
            self.decide(case)
        (self.root / "STOP").touch()
        with self.assertRaisesRegex(Fehler, "gestoppt"):
            self.record()
        with self.assertRaisesRegex(Fehler, "gestoppt"):
            self.decide(case)

    def test_other_tenant_and_inbox_escape_refused(self):
        self.record()
        with self.assertRaises(Fehler):
            pilot.erfassen(self.root, "B", self.file)
        outside = self.root / "extern.csv"
        outside.write_text(GOOD, encoding="utf-8")
        with self.assertRaises(Fehler):
            pilot.erfassen(self.root, "A", Path("../extern.csv"))

    def test_review_persists_across_cli_processes(self):
        args = ["--ordner", str(self.root), "--mandant", "A", "vorschlag.csv"]

        def cli(step, *more):
            done = subprocess.run([sys.executable, "-m", "agentkit", "pilot", step, *args, *more],
                                  check=True, capture_output=True, encoding="utf-8", timeout=15)
            return json.loads(done.stdout)

        case = cli("erfassen")
        review = cli("entscheiden", "--fall", case["case_id"], "--sha256", case["digest"],
                     "--pruefer", "svc-1", "--entscheidung", "abgelehnt")
        self.assertEqual("abgelehnt", review["state"])
        self.assertEqual("abgelehnt", cli("erfassen")["state"])
