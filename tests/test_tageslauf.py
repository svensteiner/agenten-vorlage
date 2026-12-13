"""Offline receivables CLI and Windows pilot. Never register a task."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agentkit import cli
from agentkit.mcp import Fehler
from agentkit.risiko import tageslauf

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "Forderungen-planen.ps1"
CSV = ("kunde;beleg;offen;faellig;strittig;mahnstopp\n"
       "Privatfirma GmbH;RG-777;1800,50;2020-04-04;nein;nein\n").encode("utf-8-sig")


class TageslaufTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Prüfung 01"
        self.root.mkdir()
        self.source = self.root / "posten.csv"
        self.source.write_bytes(CSV)
        self.day = date.today().isoformat()
        self.target = self.root / f"Forderungen-{self.day}.json"
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.root)}))

    def command(self, *mode):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["forderungen", "--ordner", str(self.root), "--datei", str(self.source), *mode])
        return code, out.getvalue(), err.getvalue()

    def test_preview_has_hash_and_no_side_effects(self):
        code, out, err = self.command("--stichtag", "04.04.2020")
        self.assertEqual((0, ""), (code, err))
        result = json.loads(out)
        self.assertEqual(hashlib.sha256(CSV).hexdigest(), result["eingabe_sha256"])
        self.assertEqual("2020-04-04", result["stichtag"])
        self.assertEqual("warten", result["posten"][0]["aktion"])
        self.assertEqual([self.source], list(self.root.iterdir()))
        self.assertEqual(CSV, self.source.read_bytes())

    def test_daily_run_repeat_and_conflict(self):
        code, out, err = self.command("--taeglich")
        self.assertEqual((0, ""), (code, err))
        self.assertNotIn("Privatfirma", out)
        self.assertNotIn("RG-777", out)
        original = self.target.read_bytes()
        self.assertEqual("1800.50", json.loads(original)["nachfassen"])
        with patch.object(tageslauf.os, "link", side_effect=AssertionError("unexpected replacement")):
            self.assertEqual(0, self.command("--taeglich")[0])
            self.source.write_bytes(CSV.replace(b"1800", b"1000"))
            self.assertNotEqual(0, self.command("--taeglich")[0])
        self.assertEqual(original, self.target.read_bytes())

    def test_reject_stale_future_wrong_encoding_and_stop(self):
        for days in (-1, 1):
            stamp = (datetime.now() + timedelta(days=days)).timestamp()
            os.utime(self.source, (stamp, stamp))
            self.assertNotEqual(0, self.command("--taeglich")[0])
        self.source.write_bytes(b"\xff")
        self.assertIn("UTF-8", self.command("--taeglich")[2])
        self.source.write_bytes(CSV)
        (self.root / "STOP").touch()
        self.assertIn("STOP", self.command("--taeglich")[2])
        self.assertIn("STOP", self.command()[2])
        self.assertFalse(self.target.exists())

    def test_no_access_to_other_tenants_or_linked_files(self):
        outside = self.root.parent / "other.csv"
        outside.write_bytes(CSV)
        with patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.root.parent)}):
            self.assertNotEqual(0, self.command("--taeglich")[0])
        wrong_type = self.root / "other.txt"
        wrong_type.write_bytes(CSV)
        for folder, source in ((self.root, outside), (self.root, wrong_type), (Path("."), self.source),
                               (Path(self.root.anchor), self.source)):
            with self.assertRaises(Fehler):
                tageslauf.auswerten(folder, source, self.day)
        os.link(outside, self.root / "linked.csv")
        with self.assertRaises(Fehler):
            tageslauf.auswerten(self.root, self.root / "linked.csv", self.day)

    def test_changed_export_and_date_switch_prevent_publication(self):
        report = tageslauf.auswerten(self.root, self.source, self.day)
        self.source.write_bytes(CSV + b"\n")
        with self.assertRaises(Fehler):
            tageslauf._save(self.root, self.source, report)
        self.source.write_bytes(CSV)
        with self.assertRaises(Fehler):
            tageslauf._save(self.root, self.source, {**report, "stichtag": "2000-01-01"})
        self.assertEqual([self.source], list(self.root.iterdir()))

    def test_stop_during_write_prevents_publication(self):
        stop = self.root / "STOP"
        with patch.object(tageslauf.os, "fsync", side_effect=lambda _: stop.touch()):
            self.assertNotEqual(0, self.command("--taeglich")[0])
        self.assertEqual({stop, self.source}, set(self.root.iterdir()))

    def test_disk_failure_and_competing_writer_never_overwrite(self):
        with patch.object(tageslauf.os, "fsync", side_effect=OSError("disk full")):
            self.assertNotEqual(0, self.command("--taeglich")[0])
        self.assertEqual([self.source], list(self.root.iterdir()))
        link = os.link

        def publish_other(temp, target):
            target.write_bytes(b"existing")
            link(temp, target)

        with patch.object(tageslauf.os, "link", side_effect=publish_other):
            self.assertNotEqual(0, self.command("--taeglich")[0])
        self.assertEqual(b"existing", self.target.read_bytes())
        self.assertEqual({self.source, self.target}, set(self.root.iterdir()))

    def run_windows(self, *mode):
        run = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", SCRIPT,
                              "-Ordner", self.root, "-PythonPfad", sys.executable, *mode],
                             cwd=self.root, timeout=60, capture_output=True)
        for value in (b"Privatfirma", b"RG-777", b"1800.50", b"posten.csv"):
            self.assertNotIn(value, run.stdout + run.stderr)
        return run

    def historical(self, days, content):
        day = (date.today() - timedelta(days=days)).isoformat()
        self.source.write_bytes(content)
        report = tageslauf.auswerten(self.root, self.source, day)
        target = self.root / f"Forderungen-{day}.json"
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell only")
    def test_windows_preflight_daily_stop_and_private_console(self):
        preview = self.run_windows("-Zeit", "09:45")
        self.assertEqual(0, preview.returncode, preview.stderr)
        self.assertIn(b"09:45", preview.stdout)
        self.assertFalse(self.target.exists())
        self.assertEqual(0, self.run_windows("-Jetzt").returncode)
        saved = self.target.read_bytes()
        html = self.root / f"Verlauf-{self.day}.html"
        initial = html.read_bytes()
        self.assertIn(b"Erste Liste", initial)
        self.source.write_bytes(CSV.replace(b"1800", b"1666"))
        self.assertEqual(2, self.run_windows("-Jetzt").returncode)
        (self.root / "STOP").touch()
        self.assertEqual(3, self.run_windows("-Jetzt").returncode)
        self.assertEqual(saved, self.target.read_bytes())
        self.assertEqual(initial, html.read_bytes())

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell only")
    def test_windows_changes_by_customer_and_receipt_and_safe_drafts(self):
        before = (b"kunde;beleg;offen;faellig;strittig;mahnstopp;zusage\n"
                  b"Privatfirma;A;1800;01.01.2020;nein;nein;2020-01-02\n"
                  b"Beta;B;21;01.01.2020;nein;ja;\n"
                  b"Alt;C;13;01.01.2020;nein;nein;\n")
        previous = self.historical(1, before)
        old = previous.read_bytes()
        current = before.replace(b"1800", b"1000").replace(b"2020-01-02", b"2020-02-02")
        self.source.write_bytes(current.replace(b"Alt;C;13;01.01.2020;nein", b"<script>X</script>;C;13;01.01.2020;ja"))
        self.assertEqual(0, self.run_windows("-Jetzt").returncode)
        page = (self.root / f"Verlauf-{self.day}.html").read_text(encoding="utf-8")
        for value in ("1800,00 EUR", "1000,00 EUR", "Zusage ge&auml;ndert", "2020-01-02", "2020-02-02",
                      "&lt;script&gt;X&lt;/script&gt;", "default-src 'none'", "keine Zahlung"):
            self.assertIn(value, page)
        for kind in ("neu", "entfallen", "geaendert", "gleich"):
            self.assertEqual(1, page.count(f"class='{kind}'"))
        self.assertEqual(1, page.count("<details>"))
        self.assertNotIn("<script>", page)
        self.assertEqual(previous.read_bytes(), old)

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell only")
    def test_windows_missing_item_uses_latest_list_and_never_assumes_payment(self):
        first = CSV.replace(b"1800,50", b"1800")
        self.historical(2, first)
        self.historical(1, first.replace(b"1800", b"1000"))
        self.source.write_bytes(first.replace(b"1800", b"0"))
        self.assertEqual(0, self.run_windows("-Jetzt").returncode)
        page = (self.root / f"Verlauf-{self.day}.html").read_text(encoding="utf-8")
        self.assertIn("1000,00 EUR", page)
        self.assertNotIn("1800,00 EUR", page)
        self.assertIn("Entfallen", page)
        self.assertIn("keine Zahlung", page)
        self.assertNotIn("<details>", page)

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell only")
    def test_windows_history_rejects_bad_totals_and_marks_missing_days(self):
        old = self.historical(2, CSV)
        good = old.read_bytes()
        old.write_bytes(good.replace(b'"offen": "1800.50"', b'"offen": "999.99"', 1))
        html = self.root / f"Verlauf-{self.day}.html"
        self.assertEqual(5, self.run_windows("-Jetzt").returncode)
        self.assertFalse(html.exists())
        old.write_bytes(good)
        self.assertEqual(0, self.run_windows("-Jetzt").returncode)
        self.assertIn(b"L&uuml;cke", html.read_bytes())
