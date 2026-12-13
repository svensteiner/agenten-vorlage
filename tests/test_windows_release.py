"""The offline starter refuses inconsistent files and never caches API credentials."""
from base64 import urlsafe_b64encode
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts import check_wheel, windows_release
from scripts import windows_start as start


class StarterTests(unittest.TestCase):
    def test_benchmark_model_argument_forms(self):
        self.assertTrue(start.benchmark_model(["benchmark", "--modell", "anthropic:foo"]))
        self.assertTrue(start.benchmark_model(["benchmark", "--modell=anthropic:foo"]))
        self.assertFalse(start.benchmark_model(["benchmark", "--vergleich", "Beispiel"]))
        self.assertFalse(start.benchmark_model(["testdaten", "--modell=anthropic:foo"]))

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

    def test_offline_commands_ignore_broken_openworker_settings(self):
        settings = self.root / "runtime.json"
        for data in ("{", json.dumps({"openworker": str(self.root / "missing" / "openworker.exe")})):
            settings.write_text(data)
            for args in (["pilot", "demo"], ["spezialisten"], ["abnahme"], ["pruefen", "--verlauf"]):
                start.environment(settings, None, args)
            for command in ("code", "lauf", "pruefen", "selbsttest"):
                with self.assertRaisesRegex(ValueError, "openworker-vergessen"):
                    start.environment(settings, None, [command])

    def test_key_only_enters_child_environment_outside_workspace(self):
        settings = self.root / "runtime" / "runtime.json"
        key = self.root / "private.txt"
        token = "sk-ant-" + "x" * 24
        key.write_text(token, encoding="utf-8-sig")
        with patch.object(start, "ROOT", self.root / "package"), patch.dict(os.environ, {}, clear=True):
            env = start.environment(settings, str(key), ["code", "--tests", "tests", str(self.root / "repo")])
            self.assertEqual(env["ANTHROPIC_API_KEY"], token)
            self.assertNotIn("ANTHROPIC_API_KEY", os.environ)
            self.assertFalse(settings.exists())

    def test_key_in_project_or_package_is_rejected_before_reading(self):
        settings = self.root / "runtime" / "runtime.json"
        key = self.root / "private.txt"
        key.touch()
        with patch.object(Path, "open", side_effect=AssertionError("unexpected file access")):
            with self.assertRaisesRegex(ValueError, "Arbeitsordnern"):
                start.environment(settings, str(key), ["selbsttest"])
            with patch.object(start, "ROOT", self.root / "package"):
                for args in (["code", str(self.root)], ["code", "--auftrag", "test", str(self.root)],
                             ["lauf", "finanzanalyse", "--ordner=" + str(self.root)]):
                    with self.assertRaisesRegex(ValueError, "Arbeitsordnern"):
                        start.environment(settings, str(key), args)
                with patch.dict(os.environ, {"AGENTKIT_LAUFORDNER": str(self.root)}):
                    with self.assertRaisesRegex(ValueError, "Arbeitsordnern"):
                        start.environment(settings, str(key), ["selbsttest"])

    def test_reject_network_key_before_resolving(self):
        with patch.object(Path, "resolve", side_effect=AssertionError("unexpected network lookup")):
            with self.assertRaises(ValueError):
                start.read_key(r"\\server\share\key.txt", self.root / "runtime.json", ["selbsttest"])


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(check_wheel, "ROOT", self.root))
        (self.root / "agentkit").mkdir()
        (self.root / "agentkit" / "cli.py").write_bytes(b"pass\n")
        (self.root / "pyproject.toml").write_text(
            '[project]\nname="company-agentkit"\nversion="2.1.0"\n[project.scripts]\nagentkit="agentkit.cli:main"\n')
        self.wheel = self.root / "company_agentkit-2.1.0-py3-none-any.whl"
        self.prefix = "company_agentkit-2.1.0.dist-info/"
        self.files = {
            "agentkit/cli.py": b"pass\n",
            self.prefix + "METADATA": b"Name: company-agentkit\r\nVersion: 2.1.0\r\n",
            self.prefix + "WHEEL": b"Root-Is-Purelib: true\nTag: py3-none-any\n",
            self.prefix + "entry_points.txt": b"[console_scripts]\nagentkit = agentkit.cli:main\n",
            self.prefix + "top_level.txt": b"agentkit\n",
        }

    def write_wheel(self):
        with ZipFile(self.wheel, "w") as archive:
            record = self.prefix + "RECORD"
            rows = [f"{record},,"]
            for name, data in self.files.items():
                archive.writestr(name, data)
                digest = urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
                rows.append(f"{name},sha256={digest},{len(data)}")
            archive.writestr(record, "\n".join(rows))

    def test_allow_only_project_files_and_exact_distribution_metadata(self):
        self.write_wheel()
        self.assertEqual(self.wheel.read_bytes(), check_wheel.check(self.wheel))
        for name in ("extra.py", "docs/random.txt", self.prefix + "other", "other.dist-info/METADATA"):
            self.files[name] = b"unexpected"
            self.write_wheel()
            with self.assertRaisesRegex(ValueError, "Quellstand"):
                check_wheel.check(self.wheel)
            del self.files[name]

    def test_wrong_version_rejected_even_with_matching_record(self):
        self.files[self.prefix + "METADATA"] = b"Name: company-agentkit\nVersion: 2.0.0\n"
        self.write_wheel()
        with self.assertRaisesRegex(ValueError, "Version"):
            check_wheel.check(self.wheel)

    def test_head_matches_text_line_endings_but_not_uncommitted_inputs(self):
        snapshot = io.BytesIO()
        with ZipFile(snapshot, "w") as archive:
            archive.writestr("agentkit/cli.py", b"pass\n")
            archive.writestr("docs/AgentKit.pdf", b"%PDF-1.6\n")
        with patch.object(windows_release.subprocess, "check_output", return_value=snapshot.getvalue()):
            inputs = {"agentkit/cli.py": b"pass\r\n", "docs/AgentKit.pdf": b"%PDF-1.6\n"}
            windows_release.verify_head("HEAD", inputs)
            for changes in ({"agentkit/cli.py": b"pass # edit"}, {"docs/AgentKit.pdf": b"%PDF-1.6\r\n"},
                            {"other": b"missing"}, {"agentkit/new.py": b"extra"}):
                with self.assertRaisesRegex(ValueError, "Git-Commit"):
                    windows_release.verify_head("HEAD", {**inputs, **changes})

    def test_foreign_pdf_is_refused_before_packaging(self):
        self.write_wheel()
        pdf = self.root / "other.pdf"
        pdf.write_bytes(b"%PDF-1.6\nforeign file")
        output = self.root / "release.zip"
        with patch.object(windows_release.subprocess, "check_output", return_value="0" * 40), \
                self.assertRaisesRegex(ValueError, "Produktunterlage"):
            windows_release.build(self.wheel, self.root, pdf, output)
        self.assertFalse(output.exists())
