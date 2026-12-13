"""The offline starter refuses inconsistent files and never caches API credentials."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts import windows_start as start


class StarterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.object(start, "ROOT", self.root))
        self.wheel = self.root / "example.whl"
        self.wheel.write_bytes(b"abc")
        self.listing = self.root / "SHA256SUMS.txt"
        self.listing.write_text("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad  example.whl\n")

    def test_digest_required_before_install(self):
        start.verify([self.wheel])
        self.wheel.write_bytes(b"other")
        with self.assertRaises(ValueError):
            start.verify([self.wheel])

    def test_installed_payload_must_still_match_verified_wheel(self):
        target = self.root / "Lib" / "site-packages" / "agentkit" / "cli.py"
        target.parent.mkdir(parents=True)
        with ZipFile(self.wheel, "w") as archive:
            archive.writestr("agentkit/cli.py", b"one")
        with self.assertRaises(ValueError):
            start.verify_installation(self.root, [self.wheel])
        target.write_bytes(b"one")
        start.verify_installation(self.root, [self.wheel])
        target.write_bytes(b"two")
        with self.assertRaises(ValueError):
            start.verify_installation(self.root, [self.wheel])

    def test_missing_or_duplicate_pin_is_refused(self):
        self.listing.write_bytes(self.listing.read_bytes() * 2)
        with self.assertRaises(ValueError):
            start.verify([self.wheel])
        self.listing.write_text("")
        with self.assertRaises(ValueError):
            start.verify([self.wheel])

    def test_openworker_path_persists_but_only_when_explicit(self):
        exe = self.root / "openworker.exe"
        exe.touch()
        settings = self.root / "runtime.json"
        start.remember(settings, str(exe))
        self.assertEqual({"openworker": str(exe)}, json.loads(settings.read_text(encoding="utf-8")))
        start.remember(settings, None)
        self.assertEqual(str(exe), start.environment(settings, None)["OPENWORKER_EXE"])
        with self.assertRaises(ValueError):
            start.remember(settings, "missing.exe")
        self.assertEqual({"openworker": str(exe)}, json.loads(settings.read_text(encoding="utf-8")))

    def test_no_secret_in_error_or_configuration(self):
        key = self.root / "key.txt"
        key.write_text("private-input-must-not-be-printed")
        with self.assertRaises(ValueError) as error:
            start.environment(self.root / "settings.json", str(key))
        self.assertNotIn("private-input", str(error.exception))
        self.assertFalse((self.root / "settings.json").exists())
