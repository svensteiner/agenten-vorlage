"""The specialist catalog, its OpenWorker bundles and the MCP registration."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import pruefung, spezialisten
from agentkit.mcp import SERVERS, Fehler

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_TOOLS = {"code_files", "files", "git", "search", "shell", "todo"}


class CatalogTests(unittest.TestCase):
    def test_every_specialist_is_complete(self):
        ids = spezialisten.ids()
        self.assertGreaterEqual(len(ids), 5)
        for name in ids:
            with self.subTest(spezialist=name):
                meta = spezialisten.manifest(name)
                self.assertTrue(set(meta["tools"]) <= ALLOWED_TOOLS, meta["tools"])
                self.assertTrue(meta["models"] and all(m.startswith("anthropic:claude-") for m in meta["models"]))
                self.assertTrue(meta["description"] and meta["tagline"])
                cases = pruefung.faelle(name)
                self.assertTrue(cases, "mindestens ein Prüffall")
                for case in cases:
                    pruefung.fall(case)

    def test_every_skill_is_used_and_well_formed(self):
        used = {s for name in spezialisten.ids() for s in spezialisten.manifest(name).get("skills", [])}
        pool = {p.name for p in spezialisten.SKILLS.iterdir() if p.is_dir()}
        self.assertEqual(pool, used, "ungenutzte Skills löschen")
        for skill in pool:
            text = (spezialisten.SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=skill):
                self.assertTrue(text.startswith("---\n"))
                self.assertIn(f"name: {skill}", text)

    def test_broken_manifests_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "kaputt"
            folder.mkdir()
            with self.assertRaisesRegex(Fehler, "Unbekannter Spezialist"):
                spezialisten.manifest(folder)
            cases = {"ohne front matter": "x", "andere id": "---\nid: x\n---\nPrompt\n",
                     "ohne prompt": "---\nid: kaputt\n---\n\n",
                     "fehlender skill": "---\nid: kaputt\nskills: [gibtsnicht]\n---\nP\n",
                     "unbekannter server": "---\nid: kaputt\nmcp: [agentkit-nix]\n---\nP\n"}
            (folder / "manifest.md").write_text("---\nid: kaputt\nmcp: [github, agentkit-bmd]\n---\nP\n",
                                                encoding="utf-8")
            self.assertEqual(["github", "agentkit-bmd"], spezialisten.manifest(folder)["mcp"])
            for label, text in cases.items():
                (folder / "manifest.md").write_text(text, encoding="utf-8")
                with self.subTest(label), self.assertRaises(Fehler):
                    spezialisten.manifest(folder)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_bundle_holds_manifest_and_its_skills_only(self):
        bundle = spezialisten.export("bmd-buchungsvorschlag", self.base)
        self.assertEqual(["manifest.md", "skills"], sorted(p.name for p in bundle.iterdir()))
        self.assertEqual({"belegeingang", "bmd-import", "ekr-kontenrahmen", "bookkeeping-review"},
                         {p.name for p in (bundle / "skills").iterdir()})
        spezialisten.export("bmd-buchungsvorschlag", self.base)  # a second export replaces the bundle
        (self.base / "fremd" / "linkedin-post").mkdir(parents=True)
        with self.assertRaises(Fehler):
            spezialisten.export("linkedin-post", self.base / "fremd")

    def test_register_keeps_foreign_servers_and_drops_the_old_entry(self):
        config = self.base / "mcp.json"
        config.write_text(json.dumps({"mcpServers": {
            "github": {"url": "https://x"},
            "finanzanalyse": {"command": "python", "args": ["-m", "agentkit.finanz_mcp"]}}, "andere": 1}),
            encoding="utf-8")
        spezialisten.register(["finanzanalyse", "bmd"], config, root=self.base)
        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual({"github", "agentkit-finanzanalyse", "agentkit-bmd"}, set(data["mcpServers"]))
        self.assertEqual(1, data["andere"])
        entry = data["mcpServers"]["agentkit-bmd"]
        self.assertEqual(["-m", "agentkit.mcp", "bmd"], entry["args"])
        self.assertEqual(["bmd_import_pruefen", "kontoauszug_lesen", "iban_pruefen"], entry["include_tools"])
        self.assertEqual(str(self.base.resolve()), entry["env"]["AGENTKIT_ROOT"])
        self.assertEqual(str(ROOT), entry["env"]["PYTHONPATH"])  # this copy, not another install
        done = subprocess.run([entry["command"], *entry["args"]], input='{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
                              cwd=self.base, env={**os.environ, **entry["env"]}, capture_output=True, text=True,
                              timeout=60, check=True)
        self.assertEqual({"jsonrpc": "2.0", "id": 1, "result": {}}, json.loads(done.stdout))
        for broken in ("{kaputt", '{"mcpServers": []}'):
            config.write_text(broken, encoding="utf-8")
            with self.subTest(broken=broken), self.assertRaises(Fehler):
                spezialisten.register(["bmd"], config)
            self.assertEqual(broken, config.read_text(encoding="utf-8"))

    def test_einrichten_installs_through_a_running_openworker(self):
        calls = []

        def fake(method, route, body=None):
            calls.append((method, route, body))
            return {"ok": True}

        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}), \
                patch.object(spezialisten, "_openworker", fake):
            done = spezialisten.einrichten(["finanzanalyse", "linkedin-post"])
        self.assertEqual(["finanzanalyse", "linkedin-post"], done["installiert"])
        self.assertTrue(done["openworker_laeuft"])
        self.assertFalse((self.base / "personas.json").exists())  # the running app owns that file
        self.assertEqual({"agentkit-finanzanalyse"},
                         set(json.loads((self.base / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]))
        self.assertEqual(("GET", "/v1/personas", None), calls[0])
        self.assertEqual(("POST", "/v1/personas/install"), calls[1][:2])
        self.assertTrue(calls[1][2]["dir"].endswith("agentkit-spezialisten/finanzanalyse"))
        self.assertEqual(("POST", "/v1/personas/finanzanalyse", {"enabled": True}), calls[2])

    def test_einrichten_without_openworker_installs_for_the_next_start(self):
        (self.base / "personas.json").write_text(json.dumps(
            {"enabled": {"cowork": True}, "surfaced": {}, "default": "cowork"}), encoding="utf-8")
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}):
            done = spezialisten.einrichten()
        self.assertEqual(spezialisten.ids(), done["installiert"])
        self.assertFalse(done["openworker_laeuft"])
        self.assertEqual({"agentkit-" + s for s in SERVERS},
                         set(json.loads((self.base / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]))
        state = json.loads((self.base / "personas.json").read_text(encoding="utf-8"))
        self.assertEqual("cowork", state["default"])
        for name in spezialisten.ids():
            with self.subTest(spezialist=name):
                self.assertTrue(state["enabled"][name] and state["surfaced"][name])
                self.assertEqual(str(spezialisten.manifest(name)["version"]),
                                 state["installed_meta"][name]["version"])
                self.assertTrue((self.base / "personas-installed" / name / "manifest.md").is_file())
                for skill in spezialisten.manifest(name)["skills"]:  # unattended runs read these
                    self.assertTrue((self.base / "skills" / skill / "SKILL.md").is_file(), skill)
        (self.base / "personas.json").write_text("{kaputt", encoding="utf-8")
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}), self.assertRaises(Fehler):
            spezialisten.einrichten(["linkedin-post"])

    def test_state_dir_follows_openworker(self):
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}):
            self.assertEqual(self.base, spezialisten.state_dir())
        expected = self.base / "coworker" if os.name == "nt" else Path.home() / ".config" / "coworker"
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": "", "APPDATA": str(self.base)}):
            self.assertEqual(expected, spezialisten.state_dir())

    def test_openworker_call_is_none_when_not_running(self):
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}):
            self.assertIsNone(spezialisten._openworker("GET", "/v1/personas"))
            (self.base / "sidecar-8765.token").write_text("t", encoding="utf-8")
            with patch.object(spezialisten.urllib.request, "urlopen", side_effect=OSError("refused")):
                self.assertIsNone(spezialisten._openworker("GET", "/v1/personas"))


class NewSpecialistTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        catalog = Path(self._tmp.name) / "spezialisten"
        shutil.copytree(spezialisten.CATALOG / "linkedin-post", catalog / "linkedin-post")
        patcher = patch.object(spezialisten, "CATALOG", catalog)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_new_specialist_is_valid_and_testable(self):
        folder = spezialisten.neu("angebot-pruefen", "Angebot prüfen", "Prüft Angebote gegen die Anfrage")
        self.assertEqual("Angebot prüfen", spezialisten.manifest("angebot-pruefen")["name"])
        self.assertEqual(["beispiel"], [c.name for c in pruefung.faelle("angebot-pruefen")])
        self.assertTrue((folder / "evals" / "beispiel" / "eingabe.md").is_file())
        for bad in ("angebot-pruefen", "Gross", "x", "../weg"):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                spezialisten.neu(bad, "N", "B")


if __name__ == "__main__":
    unittest.main()
