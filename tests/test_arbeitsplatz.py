from datetime import datetime, timedelta
from pathlib import Path
import copy
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from betrieb import importer, plan, pruefung

CSV = ("Debitor;Belegnr;Saldo;Fällig am;Strittig;Mahnsperre\n"
       "Privatfirma;A-23;1.800,00;11.12.2020;nein;nein\n"
       "Sperre GmbH;A-24;19,99;01.01.2020;nein;ja\n").encode()


class ArbeitsplatzTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Meine Firma"
        self.root.mkdir()
        self.source = self.root / "OP Export.csv"
        self.source.write_bytes(CSV)
        self.layout = importer.profil_vorschlag(CSV)
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_ROOT": str(self.root)}))

    def start(self):
        _, digest = pruefung.vorschau(self.root, self.source.name, self.layout)
        return pruefung.einrichten(self.root, self.source.name, self.layout, digest)

    def test_release_stale_partial_and_reappearance(self):
        initial = self.start()
        self.assertEqual("1819.99", initial["offen"])
        self.assertEqual("1800.00", initial["nachfassen"])
        with self.assertRaises(ValueError):
            pruefung.entwurf(self.root, initial, "A-23")
        with self.assertRaises(ValueError):
            pruefung.bearbeiten(self.root, initial, "A-24", "geprueft")
        confirmed = pruefung.bearbeiten(self.root, initial, "A-23", "geprueft")
        self.assertIn("1800,00 EUR", pruefung.entwurf(self.root, confirmed, "A-23"))
        self.assertEqual(confirmed, plan.tageslauf(self.root))
        self.source.write_bytes(CSV.replace(b"1.800", b"1.000"))
        with self.assertRaises(ValueError):
            pruefung.entwurf(self.root, confirmed, "A-23")
        new = plan.tageslauf(self.root)
        self.assertEqual("1000.00", new["nachfassen"])
        self.assertEqual("offen", new["posten"][0]["status"])
        self.source.write_bytes(CSV.replace(b"1.800", b"0"))
        missing = plan.tageslauf(self.root)
        self.assertEqual("A-23", missing["entfallen"][0]["beleg"])
        closed = pruefung.abschliessen(self.root, missing, "Privatfirma", "A-23")
        self.assertFalse(closed["entfallen"])
        self.source.write_bytes(CSV.replace(b"1.800", b"900"))
        again = plan.tageslauf(self.root)
        self.assertIn("Wieder offen", again["posten"][0]["verlauf"])
        self.assertEqual("offen", again["posten"][0]["status"])

    def test_folder_binding_and_no_duplicate_setup(self):
        self.start()
        with self.assertRaises(ValueError):
            self.start()
        profile = self.root / pruefung.PROFILE
        data = json.loads(profile.read_bytes())
        data["ordner"] = "D:/andere"
        profile.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            plan.tageslauf(self.root)
        with self.assertRaises(ValueError):
            pruefung.export(self.root, "../OP Export.csv")
        with self.assertRaises(ValueError):
            pruefung.ordner(self.root.parent)

    def test_preview_changed(self):
        _, digest = pruefung.vorschau(self.root, self.source.name, self.layout)
        self.source.write_bytes(CSV.replace(b"1.800", b"1.000"))
        with self.assertRaises(ValueError):
            pruefung.einrichten(self.root, self.source.name, self.layout, digest)
        self.assertEqual([self.source], list(self.root.iterdir()))

    def test_manipulated_draft_and_stop(self):
        current = self.start()
        corrupt = copy.deepcopy(current)
        corrupt["posten"][0]["entwurf"] = "Anderes Konto"
        with self.assertRaises(ValueError):
            pruefung.bearbeiten(self.root, corrupt, "A-23", "geprueft")
        (self.root / "STOP").touch()
        with self.assertRaises(ValueError):
            pruefung.bearbeiten(self.root, current, "A-23", "geprueft")

    def test_stale_status_never_logs_identifiers(self):
        self.start()
        yesterday = (datetime.now() - timedelta(days=1)).timestamp()
        os.utime(self.source, (yesterday, yesterday))
        with self.assertRaises(ValueError):
            plan.tageslauf(self.root)
        text = (self.root / "AgentKit-Laufstatus.txt").read_text(encoding="utf-8")
        self.assertIn("STOPP", text)
        for value in ("Privatfirma", "A-23", "1.800", "Meine Firma", "OP Export"):
            self.assertNotIn(value, text)

    def test_missing_history_must_not_silently_restart(self):
        self.start()
        (self.root / "forderungen.sqlite3").unlink()
        with self.assertRaisesRegex(ValueError, "Verlauf fehlt"):
            plan.tageslauf(self.root)

    def test_no_status_in_unconfigured_folder(self):
        with self.assertRaises(ValueError):
            plan.tageslauf(self.root)
        self.assertEqual([self.source], list(self.root.iterdir()))

    def test_no_scheduling_side_effects(self):
        exe = Path("C:/Program Files/AI Studio/Forderungsagent.exe")
        args = plan.aufgabe(self.root, exe, "08:10")
        self.assertIn("/IT", args)
        self.assertNotIn("/F", args)
        self.assertIn("--tageslauf", args[args.index("/TR")+1])
        self.assertNotIn("Meine Firma", args[4])
        for bad in ("25:00", "09:60", "08:00 /F", ""):
            with self.assertRaises(ValueError):
                plan.aufgabe(self.root, exe, bad)

    def test_outdated_second_window_cannot_overwrite_hold(self):
        stale = self.start()
        held = pruefung.bearbeiten(self.root, stale, "A-23", "zurueck")
        with self.assertRaisesRegex(ValueError, "Prüfstatus"):
            pruefung.bearbeiten(self.root, stale, "A-23", "geprueft")
        self.assertEqual(held, plan.tageslauf(self.root))

    def test_recover_setup_after_interrupted_database_write(self):
        with patch("betrieb.verlauf.speichern", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.start()
        with self.assertRaisesRegex(ValueError, "Ersteinrichtung"):
            plan.tageslauf(self.root)
        self.assertEqual("1819.99", self.start()["offen"])
        self.assertEqual("1819.99", plan.tageslauf(self.root)["offen"])

    def test_stop_overrides_earlier_status(self):
        self.start()
        plan.tageslauf(self.root)
        (self.root / "STOP").touch()
        with self.assertRaises(ValueError):
            plan.tageslauf(self.root)
        self.assertIn("STOPP", (self.root / "AgentKit-Laufstatus.txt").read_text(encoding="utf-8"))
