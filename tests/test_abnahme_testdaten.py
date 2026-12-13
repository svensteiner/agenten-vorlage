from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import abnahme_testdaten as demo


class TestdatenTests(unittest.TestCase):
    def test_known_answers_and_fault_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            first = demo.exercise(root)
            self.assertTrue(first["bestanden"])
            self.assertEqual(len(first["pruefungen"]), 30)
            with self.assertRaises(FileExistsError):
                demo.exercise(root)
            call = demo.rpc

            def altered(folder, server, calls):
                rows = call(folder, server, calls)
                if server == "bmd":
                    rows[1]["structuredContent"]["betrag"] = "136,01"
                return rows

            with patch.object(demo, "rpc", side_effect=altered), tempfile.TemporaryDirectory() as other:
                second = demo.exercise(Path(other).resolve())
            self.assertEqual(first["eingaben"], second["eingaben"])
            self.assertFalse(second["bestanden"])
            self.assertEqual(["UVA 1"], [x["fall"] for x in second["pruefungen"] if not x["ok"]])
