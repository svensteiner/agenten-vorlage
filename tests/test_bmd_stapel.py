import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from agentkit import pilot
from agentkit.mcp import Fehler
from scripts import bmd_stapel, pruefe_betrieb


def blocked(code=sqlite3.SQLITE_BUSY):
    cause = sqlite3.OperationalError("locked")
    cause.sqlite_errorcode = code
    error = Fehler("Register blockiert.")
    error.__cause__ = cause
    return error


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.file = self.root / "eingang" / "test.csv"
        self.file.parent.mkdir()
        self.file.write_bytes(pruefe_betrieb.sample(13))
        self.wait = self.enterContext(patch("scripts.bmd_stapel.time.sleep"))

    def collect(self):
        return bmd_stapel.erfassen(self.root, "demo", Path(self.file.name))

    def test_only_busy_retries_and_result_is_idempotent(self):
        first = self.collect()
        original = pilot.erfassen
        with patch.object(pilot, "erfassen", side_effect=[blocked(), blocked(),
                          original(self.root, "demo", self.file)]) as submit:
            retry = self.collect()
        self.assertEqual(3, submit.call_count)
        self.assertEqual(first["case_id"], retry["case_id"])
        self.assertTrue(retry["bereits_erfasst"])
        self.assertEqual(1, len(pruefe_betrieb.register(self.root)))

    def test_bounded_and_no_retry_on_other_errors(self):
        for error, expected in ((blocked(), 3), (blocked(sqlite3.SQLITE_FULL), 1), (Fehler("STOP"), 1)):
            with patch.object(pilot, "erfassen", side_effect=error) as submit:
                with self.assertRaises(Fehler):
                    self.collect()
                self.assertEqual(expected, submit.call_count)

    def test_stop_and_changed_input_prevent_resubmission(self):
        for change in (lambda: self.file.write_bytes(pruefe_betrieb.sample(20)),
                       lambda: (self.root / "STOP").touch()):
            self.wait.side_effect = lambda _: change()
            with patch.object(pilot, "erfassen", side_effect=blocked()) as submit:
                with self.assertRaises(Fehler):
                    self.collect()
                self.assertEqual(1, submit.call_count)

    @unittest.skipUnless(os.name == "nt", "Windows sharing guard")
    def test_windows_prevents_replacement_during_submit(self):
        real = pilot.erfassen

        def guarded(*args):
            with self.assertRaises(PermissionError):
                self.file.write_bytes(pruefe_betrieb.sample(99))
            with self.assertRaises(PermissionError):
                self.file.rename(self.root / "other.csv")
            return real(*args)

        with patch.object(pilot, "erfassen", side_effect=guarded):
            self.assertEqual(self.collect()["state"], "wartet_auf_mensch")
        self.assertEqual(self.file.read_bytes(), pruefe_betrieb.sample(13))
