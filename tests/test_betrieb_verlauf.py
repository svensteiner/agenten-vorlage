"""Integration checks with real CSV calculations and separate SQLite connections."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from agentkit.risiko.forderungen import pruefen
from betrieb import verlauf


def snapshot(day=1, amount="1800", customer="Muster GmbH", number="AR-1042", dispute="nein", promise=""):
    csv = ("kunde;beleg;offen;faellig;strittig;mahnstopp;zusage\n"
           f"{customer};{number};{amount};2026-11-20;{dispute};nein;{promise}\n")
    tag = (date(2026, 12, 1) + timedelta(days=day - 1)).isoformat()
    return pruefen(csv, tag), hashlib.sha256(csv.encode()).hexdigest()


class VerlaufTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Büro #1"
        self.root.mkdir()
        self.database = self.root / verlauf.DATEINAME

    def save(self, *args, **kwargs):
        return verlauf.speichern(self.root, *snapshot(*args, **kwargs))

    def test_empty_read_does_not_create_database(self):
        self.assertIsNone(verlauf.lesen(self.root))
        with self.assertRaises(ValueError):
            verlauf.entscheiden(self.root, "1" * 64, "A", "geprueft")
        self.assertFalse(self.database.exists())

    def test_multiple_changes_disappearance_and_reappearance(self):
        first = self.save()
        self.assertIn("Neu", first["posten"][0]["verlauf"])
        verlauf.entscheiden(self.root, first["digest"], "ar-1042", "geprueft")
        second = self.save(2, "1000")
        row = second["posten"][0]
        self.assertEqual(row["status"], "offen")
        self.assertIn("Geändert", row["verlauf"])
        self.assertIn("1800,00 EUR", row["verlauf"])
        self.assertIn("1000,00 EUR", row["verlauf"])
        self.assertIn("Nachfassen", row["verlauf"])
        empty = self.save(3, "0")
        self.assertEqual(empty["offen"], "0.00")
        self.assertEqual(empty["posten"], [])
        missing, = empty["entfallen"]
        self.assertEqual(missing["aktion"], "klaeren")
        self.assertIsNone(missing["entwurf"])
        self.assertIn("unbestätigt", missing["verlauf"])
        self.assertEqual(self.save(4, "0")["entfallen"], empty["entfallen"])
        with self.assertRaises(ValueError):
            verlauf.entscheiden(self.root, empty["digest"], "AR-1042", "geprueft", stichtag="2026-12-04")
        back = self.save(5, "600", customer="MUSTER GmbH", number="ar-1042")
        self.assertEqual(back["entfallen"], [])
        row = back["posten"][0]
        self.assertIn("Wieder offen", row["verlauf"])
        self.assertIn("03.12.2026", row["verlauf"])
        self.assertIn("05.12.2026", row["verlauf"])
        self.assertIn("Kein Versand", row["verlauf"])
        self.assertEqual(row["status"], "offen")

    def test_manual_reconciliation_is_limited_to_one_missing_pair_until_reappearance(self):
        self.save()
        self.save(2, "0")
        current = self.save(3, "99", "Zweite GmbH")
        ack = verlauf.klaeren
        sha, tag = current["digest"], current["stichtag"]
        for digest, customer, number, day in ((sha, "Zweite GmbH", "AR-1042", tag),
                                              (sha, "Muster GmbH", "andere", tag),
                                              ("a" * 64, "Muster GmbH", "AR-1042", tag),
                                              (sha, "Muster GmbH", "AR-1042", "2026-12-02")):
            with self.assertRaises(ValueError):
                ack(self.root, digest, customer, number, stichtag=day)
        self.assertEqual(verlauf.lesen(self.root), current)
        ack(self.root, sha, "MUSTER GmbH", "ar-1042", stichtag=tag)
        self.assertEqual(self.save(3, "99", "Zweite GmbH")["entfallen"], [])
        with self.assertRaises(ValueError):
            ack(self.root, sha, "Muster GmbH", "AR-1042", stichtag=tag)
        self.assertEqual(self.save(4, "90", "Zweite GmbH")["entfallen"], [])
        back = self.save(5)
        self.assertEqual(back["posten"][0]["status"], "offen")
        self.assertIn("03.12.2026 · Geklärt", back["posten"][0]["verlauf"])
        self.assertIn("Wieder offen", back["posten"][0]["verlauf"])
        self.assertEqual([x["kunde"] for x in back["entfallen"]], ["Zweite GmbH"])
        self.assertEqual(len(self.save(6, "0")["entfallen"]), 2)

    def test_changed_customer_creates_independent_history(self):
        first = self.save()
        verlauf.entscheiden(self.root, first["digest"], "AR-1042", "geprueft")
        second = self.save(2, "99", "Zweite GmbH")
        self.assertEqual(second["entfallen"][0]["kunde"], "Muster GmbH")
        self.assertNotIn("1800,00", second["posten"][0]["verlauf"])
        self.assertEqual(second["posten"][0]["status"], "offen")
        self.assertEqual(second["entfallen"][0]["status"], "offen")

    def test_same_day_export_replaces_review_and_refuses_stale_replay(self):
        initial = self.save()
        for status in ("zurueck", "offen", "geprueft"):
            verlauf.entscheiden(self.root, initial["digest"], "AR-1042", status)
            self.assertEqual(self.save()["posten"][0]["status"], status)
        updated = self.save(amount="1800.00")
        self.assertEqual(updated["posten"][0]["status"], "offen")
        with self.assertRaises(ValueError):
            self.save()
        with self.assertRaises(ValueError):
            verlauf.entscheiden(self.root, initial["digest"], "AR-1042", "geprueft")
        with self.assertRaises(ValueError):
            verlauf.speichern(self.root, snapshot(amount="55")[0], updated["digest"])
        self.assertEqual(verlauf.lesen(self.root), updated)

    def test_new_day_same_bytes_requires_current_date_and_rechecks_rules(self):
        first = self.save(promise="2026-12-01")
        second = self.save(2, promise="2026-12-01")
        self.assertEqual(first["digest"], second["digest"])
        self.assertEqual(first["posten"][0]["aktion"], "zusage")
        self.assertEqual(second["posten"][0]["aktion"], "nachfassen")
        for day in (None, first["stichtag"]):
            with self.assertRaises(ValueError):
                verlauf.entscheiden(self.root, first["digest"], "AR-1042", "geprueft", stichtag=day)
        verlauf.entscheiden(self.root, second["digest"], "AR-1042", "geprueft", stichtag=second["stichtag"])
        self.assertEqual(verlauf.lesen(self.root)["posten"][0]["status"], "geprueft")
        for day in range(3, 10):
            latest = self.save(day, promise="2026-12-01")
        self.assertEqual(latest["posten"][0]["status"], "offen")
        self.assertIn("03.12.2026 bis 09.12.2026 · Unverändert", latest["posten"][0]["verlauf"])
        with self.assertRaises(ValueError):
            self.save(8)
        self.assertEqual(verlauf.lesen(self.root), latest)

    def test_non_actionable_and_invalid_decisions(self):
        latest = self.save(dispute="ja")
        for nr, status in (("XX", "offen"), ("AR-1042", "geprueft"), ("AR-1042", "bezahlt")):
            with self.assertRaises(ValueError):
                verlauf.entscheiden(self.root, latest["digest"], nr, status)
        self.assertEqual(latest, verlauf.lesen(self.root))

    def test_invalid_report_and_digest_do_not_replace_current_snapshot(self):
        latest = self.save()
        report, digest = snapshot(2)
        for override in ({"posten": []}, {"offen": "1.00"}, {"stichtag": "20260202"},
                         {"posten": report["posten"] * 2, "anzahl": 2}, {"status": "geprueft"}):
            with self.subTest(change=override), self.assertRaises(ValueError):
                verlauf.speichern(self.root, {**report, **override}, digest)
        with self.assertRaises(ValueError):
            verlauf.speichern(self.root, report, "oops")
        self.assertEqual(verlauf.lesen(self.root), latest)

    def test_concurrent_idempotent_writers_and_reader(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            batches = list(pool.map(lambda _: self.save(), range(16)))
        self.assertTrue(all(result == batches[0] for result in batches))
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM lauf").fetchone()[0])
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM chronik").fetchone()[0])
            self.assertEqual("ok", db.execute("PRAGMA integrity_check").fetchone()[0])

    def test_no_other_folder_hardlink_or_stopped_mutation(self):
        latest = self.save()
        clone = self.root.parent / "anderer Mandant"
        clone.mkdir()
        shutil.copyfile(self.database, clone / verlauf.DATEINAME)
        with self.assertRaisesRegex(ValueError, "Mandantenordner"):
            verlauf.lesen(clone)
        (self.root / "STOP").touch()
        with self.assertRaisesRegex(ValueError, "STOP"):
            self.save(2)
        with self.assertRaisesRegex(ValueError, "STOP"):
            verlauf.entscheiden(self.root, latest["digest"], "AR-1042", "geprueft")
        self.assertEqual(verlauf.lesen(self.root), latest)
        os.link(self.database, self.root.parent / "zweite-kopie")
        with self.assertRaisesRegex(ValueError, "Link"):
            verlauf.lesen(self.root)

    def test_no_linked_sqlite_side_files(self):
        self.save()
        for suffix in ("-wal", "-shm", "-journal"):
            original = self.root.parent / ("other" + suffix)
            original.write_bytes(b"untouched")
            link = self.root / (verlauf.DATEINAME + suffix)
            os.link(original, link)
            try:
                with self.assertRaisesRegex(ValueError, "Link"):
                    self.save(2)
                with self.assertRaisesRegex(ValueError, "Link"):
                    verlauf.lesen(self.root)
                self.assertEqual(original.read_bytes(), b"untouched")
            finally:
                link.unlink()

    def test_sqlite_full_leaves_exact_prior_decision_and_history(self):
        first = self.save()
        verlauf.entscheiden(self.root, first["digest"], "AR-1042", "geprueft")
        before = verlauf.lesen(self.root)
        connect = sqlite3.connect

        def no_space(*args, **kwargs):
            db = connect(*args, **kwargs)
            pages = int(db.execute("PRAGMA page_count").fetchone()[0])
            db.execute(f"PRAGMA max_page_count={pages}")
            return db

        csv = "kunde;beleg;offen;faellig;strittig;mahnstopp\n" + "".join(
            f"Test;A{i};100;2026-10-10;nein;nein\n" for i in range(250))
        report = pruefen(csv, "2026-12-02")
        digest = hashlib.sha256(csv.encode()).hexdigest()
        with patch.object(sqlite3, "connect", side_effect=no_space):
            with self.assertRaisesRegex(ValueError, "Speicherplatz") as failure:
                verlauf.speichern(self.root, report, digest)
        self.assertEqual(failure.exception.__cause__.sqlite_errorcode, sqlite3.SQLITE_FULL)
        self.assertEqual(verlauf.lesen(self.root), before)
        recovered = verlauf.speichern(self.root, report, digest)
        self.assertEqual(recovered["anzahl"], 250)
        self.assertEqual(recovered["entfallen"][0]["status"], "offen")

    def test_altered_report_is_not_reviewable(self):
        latest = self.save()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE bestand SET daten=replace(daten,'1800.00','1000.00')")
        with self.assertRaisesRegex(ValueError, "verändert"):
            verlauf.lesen(self.root)
        with self.assertRaisesRegex(ValueError, "verändert"):
            verlauf.entscheiden(self.root, latest["digest"], "AR-1042", "geprueft")
        with self.assertRaisesRegex(ValueError, "verändert"):
            self.save(2)
