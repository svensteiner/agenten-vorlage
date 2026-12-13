"""agentkit selbsttest against a faked OpenWorker state: green, a missing specialist, a broken server."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import pruefung, selbsttest, spezialisten
from agentkit.mcp import Fehler

SECRET = "sk-ant-geheim-0123456789"


def clean_env(state: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in selbsttest.KEY_VARIABLES}
    return {**env, "COWORKER_STATE_DIR": str(state), **extra}


def by_name(punkte, name):
    return next(p for p in punkte if p.name == name)


class SelbsttestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._master = tempfile.TemporaryDirectory()
        cls.master = Path(cls._master.name) / "state"
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(cls.master)}):
            spezialisten.einrichten(root=cls.master.parent)
        (cls.master / selbsttest.OPENWORKER_SPUR).write_bytes(b"")  # OpenWorker has run once

    @classmethod
    def tearDownClass(cls):
        cls._master.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        shutil.copytree(self.master, self.state)
        found = patch.object(pruefung, "openworker", return_value=Path(sys.executable))
        found.start()
        self.addCleanup(found.stop)

    def check(self, **kwargs):
        env = clean_env(self.state, **kwargs.pop("env", {}))
        with patch.dict(os.environ, env, clear=True):
            return selbsttest.pruefen(**kwargs)

    def edit(self, name: str, change) -> None:
        path = self.state / name
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_hints_name_the_start_command_of_this_machine(self):
        (self.state / "personas.json").unlink()
        with patch.object(selbsttest, "befehl", return_value="py -3 -m agentkit"), \
                patch.object(pruefung, "openworker", side_effect=Fehler("fehlt")):
            report = selbsttest.bericht(self.check())
        self.assertIn("-> AgentKit-installieren.cmd erneut doppelklicken (oder im Terminal "
                      "'py -3 -m agentkit einrichten').", report)
        self.assertIn("Für 'py -3 -m agentkit lauf' OpenWorker installieren", report)
        self.assertNotIn("python -m agentkit", report)

    def test_installed_state_is_green_and_never_shows_the_key(self):
        punkte = self.check(env={"ANTHROPIC_API_KEY": SECRET})
        self.assertEqual([], [p for p in punkte if p.ampel != selbsttest.GRUEN])
        self.assertTrue(selbsttest.bestanden(punkte))
        servers = [p for p in punkte if p.name.startswith("Werkzeug-Server agentkit-")]
        self.assertEqual(len(spezialisten.servers(spezialisten.ids())), len(servers))
        self.assertIn("bmd_import_pruefen", by_name(punkte, "Werkzeug-Server agentkit-bmd").text)
        report = selbsttest.bericht(punkte)
        self.assertIn("ANTHROPIC_API_KEY", report)
        self.assertNotIn(SECRET, report)
        self.assertTrue(report.endswith("Alles bereit."))

    def test_missing_key_and_program_are_yellow_and_still_pass(self):
        with patch.object(pruefung, "openworker", side_effect=Fehler("weg")):
            punkte = self.check()
        self.assertEqual(selbsttest.GELB, by_name(punkte, "Modellschlüssel").ampel)
        self.assertEqual(selbsttest.GELB, by_name(punkte, "OpenWorker-Programm").ampel)
        self.assertTrue(selbsttest.bestanden(punkte))
        self.assertIn("-> In OpenWorker unter Einstellungen", selbsttest.bericht(punkte))
        self.assertIn("(dokument_lesen, erechnung_lesen)", by_name(punkte, "Werkzeug-Server agentkit-dokumente").text)

    def test_key_from_openworker_settings_counts_only_when_it_resolves(self):
        (self.state / "secrets.json").write_text(json.dumps(
            {"provider:anthropic": {"api_key": "${MEIN_KEY}"}, "provider:openai": {"api_key": ""},
             "mcp:x": {"api_key": SECRET}}), encoding="utf-8")
        self.assertEqual(selbsttest.GELB, by_name(self.check(), "Modellschlüssel").ampel)
        (self.state / ".env").write_text("# Kommentar\nMEIN_KEY='abc'\n", encoding="utf-8")
        punkt = by_name(self.check(), "Modellschlüssel")
        self.assertEqual((selbsttest.GRUEN, "vorhanden: provider:anthropic"), (punkt.ampel, punkt.text))
        (self.state / "secrets.json").write_text(json.dumps({"provider:anthropic": {"api_key": SECRET}}),
                                                 encoding="utf-8")
        self.assertNotIn(SECRET, selbsttest.bericht(self.check()))

    def test_embedded_reference_must_resolve_too(self):
        (self.state / "secrets.json").write_text(json.dumps(
            {"provider:anthropic": {"api_key": "sk-${TEIL}"}}), encoding="utf-8")
        self.assertEqual(selbsttest.GELB, by_name(self.check(), "Modellschlüssel").ampel)
        self.assertEqual(selbsttest.GRUEN, by_name(self.check(env={"TEIL": "x"}), "Modellschlüssel").ampel)

    def test_missing_or_disabled_specialist_is_red_with_an_action(self):
        self.edit("personas.json", lambda d: d["enabled"].update({"linkedin-post": False}))
        shutil.rmtree(self.state / "personas-installed" / "finanzanalyse" / "skills")
        punkte = self.check(env={"ANTHROPIC_API_KEY": SECRET})
        punkt = by_name(punkte, "Spezialisten")
        self.assertEqual(selbsttest.ROT, punkt.ampel)
        self.assertIn("linkedin-post nicht freigegeben", punkt.text)
        self.assertIn("finanzanalyse: Skills fehlen", punkt.text)
        self.assertIn("agentkit einrichten", punkt.aktion)
        self.assertFalse(selbsttest.bestanden(punkte))
        self.edit("personas.json", lambda d: d["enabled"].update({"linkedin-post": True}))
        shutil.rmtree(self.state / "personas-installed" / "linkedin-post")
        self.assertIn("linkedin-post nicht installiert", by_name(self.check(), "Spezialisten").text)
        (self.state / "personas-installed" / "finanzanalyse" / "manifest.md").write_text("kaputt", encoding="utf-8")
        self.assertIn("finanzanalyse ist beschädigt", by_name(self.check(), "Spezialisten").text)
        for broken in (b"---\nid: [\n---\nPrompt\n", b"\xff\xfe kein UTF-8"):
            (self.state / "personas-installed" / "finanzanalyse" / "manifest.md").write_bytes(broken)
            self.assertIn("finanzanalyse ist beschädigt", by_name(self.check(), "Spezialisten").text)

    def test_broken_server_is_red(self):
        def breaks(data):
            servers = data["mcpServers"]
            servers["agentkit-bmd"]["args"] = ["-m", "agentkit.gibt_es_nicht"]
            servers["agentkit-dokumente"]["command"] = str(self.state / "fehlt.exe")
            del servers["agentkit-finanzanalyse"]
        self.edit("mcp.json", breaks)
        punkte = self.check()
        bmd = by_name(punkte, "Werkzeug-Server agentkit-bmd")
        self.assertEqual(selbsttest.ROT, bmd.ampel)
        self.assertIn("listet keine Werkzeuge", bmd.text)
        self.assertIn("fehlt.exe", by_name(punkte, "Werkzeug-Server agentkit-dokumente").text)
        self.assertIn("nicht in mcp.json", by_name(punkte, "Werkzeug-Server agentkit-finanzanalyse").text)
        self.assertFalse(selbsttest.bestanden(punkte))

    def test_server_that_hangs_or_lists_nothing_is_red(self):
        def hangs(data):
            data["mcpServers"]["agentkit-bmd"]["args"] = ["-c", "import time; time.sleep(10)"]
            data["mcpServers"]["agentkit-dokumente"]["args"] = [
                "-c", "import sys; sys.stdin.read(); print('{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"tools\":[]}}')"]
        self.edit("mcp.json", hangs)
        with patch.object(selbsttest, "SERVER_TIMEOUT", 1):
            punkte = self.check()
        self.assertIn("antwortet nicht", by_name(punkte, "Werkzeug-Server agentkit-bmd").text)
        self.assertEqual("listet keine Werkzeuge", by_name(punkte, "Werkzeug-Server agentkit-dokumente").text)
        with patch("agentkit.selbsttest.subprocess.run", side_effect=PermissionError(13, "Zugriff verweigert")):
            punkte = self.check()
        self.assertIn("startet nicht (Zugriff verweigert)", by_name(punkte, "Werkzeug-Server agentkit-bmd").text)

    def test_missing_state_is_red_everywhere_it_matters(self):
        shutil.rmtree(self.state)
        punkte = self.check()
        for name in ("OpenWorker-Einstellungen", "Spezialisten", "Werkzeug-Server"):
            self.assertEqual(selbsttest.ROT, by_name(punkte, name).ampel, name)
        self.assertIn("OpenWorker einmal starten", by_name(punkte, "OpenWorker-Einstellungen").aktion)

    def test_openworker_never_started_is_red_and_says_what_to_do(self):
        (self.state / selbsttest.OPENWORKER_SPUR).unlink()  # einrichten ran, OpenWorker never did
        punkt = by_name(self.check(), "OpenWorker-Einstellungen")
        self.assertEqual(selbsttest.ROT, punkt.ampel)
        self.assertIn("noch nie gestartet", punkt.text)
        self.assertIn("OpenWorker installieren", punkt.aktion)
        self.assertEqual(selbsttest.GRUEN, by_name(self.check(), "Spezialisten").ampel)

    def test_missing_scope_is_red_and_an_update_preserves_the_scope(self):
        config = self.state / "mcp.json"
        config.unlink()
        spezialisten.register(["bmd"], config)
        point = by_name(self.check(), "Werkzeug-Server agentkit-bmd")
        self.assertEqual(selbsttest.ROT, point.ampel)
        self.assertIn("--ordner", point.aktion)
        spezialisten.register(["bmd"], config, self.state)
        spezialisten.register(["bmd"], config)
        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(str(self.state.resolve()), data["mcpServers"]["agentkit-bmd"]["env"]["AGENTKIT_ROOT"])

    def test_old_python_is_red(self):
        with patch.object(selbsttest.sys, "version_info", (3, 10, 4)):
            punkt = selbsttest._python()
        self.assertEqual((selbsttest.ROT, "Python 3.10.4 ist zu alt"), (punkt.ampel, punkt.text))
        self.assertEqual(selbsttest.GRUEN, selbsttest._python().ampel)

    def test_mit_modell_runs_the_mini_case_in_a_temporary_folder(self):
        seen = {}

        def fake_lauf(name, ordner, auftrag, *, modell):
            seen.update(name=name, ordner=ordner, modell=modell)
            (ordner / "post.md").write_text("Monatsbericht in einer Stunde. #Controlling", encoding="utf-8")
            return {"ergebnis": "completed", "sekunden": 12, "kosten_usd": 0.0123, "protokoll": "p"}

        with patch.object(pruefung, "_freigegebener_lauf", side_effect=fake_lauf):
            punkt = self.check(mit_modell=True, modell="m")[-1]
        self.assertEqual((selbsttest.GRUEN, "erledigt in 12 s, 0.012 USD"), (punkt.ampel, punkt.text))
        self.assertEqual(("linkedin-post", "m"), (seen["name"], seen["modell"]))
        self.assertFalse(seen["ordner"].exists())

    def test_mit_modell_failures_are_red(self):
        with patch.object(pruefung, "_freigegebener_lauf", return_value={"ergebnis": "completed", "protokoll": "p1"}):
            punkt = self.check(mit_modell=True)[-1]
        self.assertEqual(selbsttest.ROT, punkt.ampel)
        self.assertIn("post.md", punkt.text)
        self.assertIn("Kosten unbekannt", punkt.text)
        self.assertIn("p1", punkt.aktion)
        with patch.object(pruefung, "_freigegebener_lauf", return_value={"ergebnis": "failed", "fehler": "kein Schlüssel"}):
            self.assertIn("kein Schlüssel", self.check(mit_modell=True)[-1].text)
        with patch.object(pruefung, "_freigegebener_lauf", side_effect=ValueError("summary.json kaputt")):
            self.assertIn("summary.json kaputt", self.check(mit_modell=True)[-1].text)
        with patch.object(pruefung, "_freigegebener_lauf", side_effect=Fehler("OpenWorker nicht gefunden")):
            punkt = self.check(mit_modell=True)[-1]
        self.assertEqual(selbsttest.ROT, punkt.ampel)
        self.assertIn("Lauf nicht möglich: OpenWorker nicht gefunden", punkt.text)

    def test_copy_case_skips_eval_and_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            case, workspace = Path(tmp) / "fall", Path(tmp) / "ws"
            for name in ("eval.yaml", "daten.csv", "beispiel_gut/post.md", "unterlagen/a.txt"):
                (case / name).parent.mkdir(parents=True, exist_ok=True)
                (case / name).write_text("x", encoding="utf-8")
            workspace.mkdir()
            selbsttest._copy_case(case, workspace)
            found = sorted(p.relative_to(workspace).as_posix() for p in workspace.rglob("*") if p.is_file())
        self.assertEqual(["daten.csv", "unterlagen/a.txt"], found)

    def test_the_mini_case_exists_and_loads(self):
        name, fall = selbsttest.MODELL_FALL
        spec = pruefung.fall(spezialisten.CATALOG / name / "evals" / fall)
        self.assertTrue(spec["auftrag"])

    def test_installer_runs_the_selftest_without_a_model_and_ignores_its_exit_code(self):
        script = (Path(__file__).resolve().parents[1] / "installieren.ps1").read_text(encoding="utf-8")
        self.assertIn("-m agentkit selbsttest" + chr(10), script.replace(chr(13), ""))
        self.assertNotIn("--mit-modell", script)
        self.assertIn("$global:LASTEXITCODE = 0", script)

    def test_installer_ends_with_the_start_command_the_selftest_uses(self):
        script = (Path(__file__).resolve().parents[1] / "installieren.ps1").read_text(encoding="utf-8")
        self.assertIn("-m agentkit.startbefehl", script)
        self.assertLess(script.index("-m agentkit selbsttest"), script.index("-m agentkit.startbefehl"))
        self.assertIn('"AgentKit im Terminal starten mit: "', script)
        self.assertIn("-m agentkit.startbefehl beispiel finanzanalyse", script)

    def test_installer_texts_survive_windows_powershell(self):
        # A saved .ps1 without BOM is read in the ANSI code page: umlauts would turn into garbage.
        texts = {name: (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
                 for name in ("installieren.ps1", "AgentKit-installieren.cmd")}
        for name, text in texts.items():
            self.assertTrue(text.isascii(), name)
        self.assertIn("Fertig. Weiter in OpenWorker", texts["installieren.ps1"])
        self.assertIn("rote Punkte", texts["installieren.ps1"])  # no "Fertig" after a red self test

    def test_installer_explains_the_usual_failures_in_german(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "installieren.ps1").read_text(encoding="utf-8")
        # pip's own long path hint is English; the customer gets the fix as one line to paste.
        self.assertIn('"Long Path|WinError 206', script)
        self.assertIn("LongPathsEnabled 1", script)
        self.assertIn("AgentKit braucht Python 3.11 oder neuer", script)
        self.assertIn("Get-Command winget", script)  # no winget: a German hint, not a PowerShell error
        self.assertIn("Technische Details", script)
        # a probe writing to stderr ("py -3" without Python) must not end the installer under "Stop"
        for function in ("Find-Python", "Find-OldPython"):
            body = script.split(f"function {function} {{", 1)[1].split("foreach", 1)[0]
            self.assertIn('$ErrorActionPreference = "Continue"', body, function)
        cmd = (root / "AgentKit-installieren.cmd").read_text(encoding="utf-8")
        self.assertIn(r'-File "%~dp0installieren.ps1"', cmd)
        self.assertIn("$source = $PSScriptRoot", script)
        for text in (cmd, script):
            self.assertNotIn("raw.githubusercontent.com", text)
            self.assertNotIn("| iex", text.lower())
        self.assertIn("if errorlevel 1 echo", cmd)


if __name__ == "__main__":
    unittest.main()
