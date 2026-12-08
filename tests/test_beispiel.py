"""agentkit beispiel: example folders from the eval cases."""

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import beispiel, pruefung, spezialisten
from agentkit.mcp import Fehler


class _Key:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_registry(value):
    """A stand-in winreg whose documents value is ``value`` (an exception is raised instead)."""
    registry = types.SimpleNamespace(HKEY_CURRENT_USER=object(), opened=[], queried=[])

    def open_key(root, path):
        registry.opened.append((root, path))
        return _Key()

    def query(key, name):
        registry.queried.append(name)
        if isinstance(value, BaseException):
            raise value
        return value, 2  # REG_EXPAND_SZ

    registry.OpenKey, registry.QueryValueEx = open_key, query
    return _Registry(registry)


class _Registry:
    def __init__(self, module):
        self.module = module
        self._patch = patch.dict(sys.modules, {"winreg": module})

    def __enter__(self):
        self._patch.start()
        return self.module

    def __exit__(self, *exc):
        self._patch.stop()
        return False


class BeispielTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        # Never read the real registry: Windows' documents folder only where a test sets it.
        no_registry = patch.dict(sys.modules, {"winreg": None})
        no_registry.start()
        self.addCleanup(no_registry.stop)

    def test_copies_inputs_without_eval_files_and_writes_the_task(self):
        done = beispiel.anlegen("finanzanalyse")
        folder = self.home / "Dokumente" / "AgentKit-Beispiele" / "finanzanalyse"
        self.assertEqual(folder, done["ordner"])
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(["LIESMICH.txt", "hinweise.md", "zahlen.csv"], names)
        case = spezialisten.CATALOG / "finanzanalyse" / "evals" / "musterbau"
        self.assertEqual((case / "zahlen.csv").read_bytes(), (folder / "zahlen.csv").read_bytes())
        text = (folder / "LIESMICH.txt").read_text(encoding="utf-8-sig")
        self.assertIn("Coworker „Finanzanalyse“", text)
        self.assertIn(f"Der Mandantenordner ist {folder}.", text)
        self.assertNotIn("{ordner}", done["auftrag"])

    def test_never_overwrites_but_numbers_the_folder(self):
        first = beispiel.anlegen("finanzanalyse")["ordner"]
        (first / "zahlen.csv").write_text("meine Änderung", encoding="utf-8")
        second = beispiel.anlegen("finanzanalyse")["ordner"]
        third = beispiel.anlegen("finanzanalyse")["ordner"]
        self.assertEqual([first.name + "-2", first.name + "-3"], [second.name, third.name])
        self.assertEqual("meine Änderung", (first / "zahlen.csv").read_text(encoding="utf-8"))

    def test_gives_up_after_too_many_folders(self):
        with patch.object(beispiel, "MAX_NUMMER", 2):
            beispiel.anlegen("finanzanalyse")
            with self.assertRaisesRegex(Fehler, "zu viele Beispielordner"):
                beispiel.anlegen("finanzanalyse")

    def test_uses_an_existing_documents_folder(self):
        (self.home / "Documents").mkdir()
        self.assertEqual(self.home / "Documents", beispiel.dokumente())
        (self.home / "Dokumente").mkdir()
        self.assertEqual(self.home / "Dokumente", beispiel.dokumente())

    def test_example_lands_in_the_onedrive_documents_folder(self):
        onedrive = self.home / "OneDrive - Kanzlei" / "Dokumente"
        onedrive.mkdir(parents=True)
        (self.home / "Documents").mkdir()  # the old, now empty local folder
        profile = "%USERPROFILE%" if os.name == "nt" else "$USERPROFILE"  # REG_EXPAND_SZ syntax per OS
        with fake_registry(os.path.join(profile, "OneDrive - Kanzlei", "Dokumente")), \
                patch.dict(os.environ, {"USERPROFILE": str(self.home)}):
            self.assertEqual(onedrive, beispiel.dokumente())
            done = beispiel.anlegen("finanzanalyse")
        self.assertEqual(onedrive / "AgentKit-Beispiele" / "finanzanalyse", done["ordner"])
        self.assertTrue((done["ordner"] / "LIESMICH.txt").is_file())

    def test_unusable_registry_values_fall_back_to_the_home_folder(self):
        (self.home / "Documents").mkdir()
        for value in ("", "   ", 42, os.path.join("relativ", "Dokumente"), str(self.home / "gibt-es-nicht")):
            with self.subTest(value=value), fake_registry(value):
                self.assertEqual(self.home / "Documents", beispiel.dokumente())
        with fake_registry(OSError(2, "Wert fehlt")):
            self.assertEqual(self.home / "Documents", beispiel.dokumente())

    def test_registry_key_and_value_that_are_read(self):
        with fake_registry(str(self.home)) as registry:
            self.assertEqual(self.home, beispiel.dokumente())
        self.assertEqual([(registry.HKEY_CURRENT_USER, beispiel.SHELL_FOLDERS)], registry.opened)
        self.assertEqual(["Personal"], registry.queried)

    def test_chosen_case_and_subfolders(self):
        done = beispiel.anlegen("bmd-buchungsvorschlag", "oktober", self.home / "probe")
        self.assertEqual("oktober", done["fall"])
        self.assertTrue((self.home / "probe" / "belege").is_dir())
        self.assertFalse((self.home / "probe" / "beispiel_gut").exists())
        self.assertIn("belege/", (self.home / "probe" / "LIESMICH.txt").read_text(encoding="utf-8-sig"))

    def test_case_without_inputs_still_gets_a_task(self):
        done = beispiel.anlegen("linkedin-post", "kmu-controlling")
        self.assertEqual([], done["dateien"])
        self.assertIn("(keine, der Auftrag reicht)", (done["ordner"] / "LIESMICH.txt").read_text(encoding="utf-8-sig"))

    def test_rejects_unknown_case_and_unknown_specialist(self):
        with self.assertRaisesRegex(Fehler, "Vorhanden: musterbau"):
            beispiel.anlegen("finanzanalyse", "../oktober")
        with self.assertRaisesRegex(Fehler, "Unbekannter Spezialist"):
            beispiel.anlegen("gibt-es-nicht")

    def test_rejects_a_target_inside_the_package(self):
        with self.assertRaisesRegex(Fehler, "außerhalb von AgentKit"):
            beispiel.anlegen("finanzanalyse", ziel=spezialisten.PACKAGE / "beispiel-hier")

    def test_specialist_without_cases(self):
        with patch.object(pruefung, "faelle", return_value=[]):
            with self.assertRaisesRegex(Fehler, "noch kein Beispiel"):
                beispiel.anlegen("finanzanalyse")
            self.assertTrue(all(e["auftrag"] is None for e in beispiel.uebersicht()))

    def test_skips_references_and_links_out_of_the_case(self):
        case = self.home / "fall"
        (case / "beispiel_gut").mkdir(parents=True)
        (case / "unter").mkdir()
        for name in ("eval.yaml", "referenz.md", "daten.csv", "beispiel_gut/ergebnis.md", "unter/referenz.md"):
            (case / name).write_text("x", encoding="utf-8")
        spec = {"erwartet": [{"datei": "a.md", "referenz": "referenz.md"}]}
        self.assertEqual([Path("daten.csv")], beispiel._eingaben(case, spec))
        outside = self.home / "geheim.txt"
        outside.write_text("geheim", encoding="utf-8")
        try:
            os.symlink(outside, case / "link.txt")
        except OSError:
            self.skipTest("symbolic links need extra rights here")
        with self.assertRaisesRegex(Fehler, "außerhalb des Beispielordners"):
            beispiel._eingaben(case, spec)

    def test_unwritable_target_is_a_clear_error(self):
        with patch.object(Path, "mkdir", side_effect=PermissionError(13, "Zugriff verweigert")):
            with self.assertRaisesRegex(Fehler, "konnte nicht angelegt werden"):
                beispiel.anlegen("finanzanalyse", ziel=self.home / "gesperrt")

    def test_overview_lists_every_specialist_with_a_task(self):
        entries = beispiel.uebersicht()
        self.assertEqual(spezialisten.ids(), [e["id"] for e in entries])
        for entry in entries:
            self.assertTrue(entry["satz"] and entry["auftrag"], entry["id"])
            self.assertNotIn("{ordner}", entry["auftrag"])


if __name__ == "__main__":
    unittest.main()
