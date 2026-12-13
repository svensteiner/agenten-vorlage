"""The specialist catalog, its OpenWorker bundles and the MCP registration."""

import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from agentkit import pruefung, spezialisten
from agentkit.mcp import SERVERS, Fehler

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_TOOLS = {"code_files", "files", "git", "search", "shell", "todo"}
VALID = "---\nid: kaputt\ntools: [files, todo]\n---\nPrompt\n"
# Run inside OpenWorker's own Python: compares the mirrored rule sets and parses every bundle.
DRIFT_SCRIPT = """
import json, sys
from pathlib import Path
from coworker.personas import manifest as m
from coworker.catalog import CATALOG
for bundle in sys.argv[1:]:
    m.parse_manifest((Path(bundle) / "manifest.md").read_text(encoding="utf-8"), source=bundle)
print(json.dumps({"tools": sorted(CATALOG), "modes": sorted(m.VALID_MODES), "groups": sorted(m.VALID_GROUPS),
                  "team": sorted(m.VALID_TEAM), "tiers": sorted(m.VALID_REC_TIERS),
                  "coverage": sorted(m.VALID_COVERAGE)}))
"""


# OpenWorker calls an MCP tool ``mcp__<server>__<tool>`` (coworker/mcp/tools.py::tool_name).
FULL_TOOL_NAME = re.compile(r"mcp__([A-Za-z0-9-]+)__([A-Za-z0-9_]+)")
SNAKE_WORD = re.compile(r"(?<![\w-])[a-z0-9]+(?:_[a-z0-9]+)+(?![\w-])")


def server_tools() -> dict[str, set[str]]:
    """Every AgentKit tool by the server name a manifest lists, e.g. agentkit-bmd."""
    return {spezialisten.SERVER_PREFIX + name: {tool["name"] for tool in import_module(module).TOOLS}
            for name, module in SERVERS.items()}


def tool_mention_problems(text: str, mcp: list[str]) -> list[str]:
    """Tool names in a prompt or skill that no listed server offers: typos, wrong server, missing mcp entry."""
    tools = server_tools()
    known = {tool: server for server, names in tools.items() for tool in names}
    problems = []
    for server, tool in FULL_TOOL_NAME.findall(text):
        if tool not in tools.get(server, set()):
            problems.append(f"mcp__{server}__{tool}: kein Werkzeug von {server}")
        elif server not in mcp:
            problems.append(f"mcp__{server}__{tool}: {server} fehlt unter mcp:")
    for word in set(SNAKE_WORD.findall(FULL_TOOL_NAME.sub(" ", text))):
        if word in known:
            if known[word] not in mcp:
                problems.append(f"{word}: {known[word]} fehlt unter mcp:")
        elif difflib.get_close_matches(word, known, n=1, cutoff=0.8):
            problems.append(f"{word}: Tippfehler? gemeint ist wohl {difflib.get_close_matches(word, known, n=1)[0]}")
    return sorted(problems)


def openworker_python() -> Path | None:
    """Python of an OpenWorker checkout: OPENWORKER_SOURCE, else ../openworker beside this repo."""
    source = Path(os.environ.get("OPENWORKER_SOURCE") or ROOT.parent / "openworker")
    for candidate in (source / ".venv" / "Scripts" / "python.exe", source / ".venv" / "bin" / "python"):
        if candidate.is_file():
            return candidate
    return None


class CatalogTests(unittest.TestCase):
    def test_every_specialist_is_complete(self):
        ids = spezialisten.ids()
        self.assertGreaterEqual(len(ids), 5)
        for name in ids:
            with self.subTest(spezialist=name):
                meta = spezialisten.manifest(name)
                self.assertTrue(set(meta["tools"]) <= ALLOWED_TOOLS, meta["tools"])
                self.assertTrue(meta["models"] and all(m.startswith(("anthropic:claude-", "openai:gpt-")) for m in meta["models"]))
                self.assertTrue(meta["description"] and meta["tagline"])
                self.assertIsInstance(meta["version"], str)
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

    def test_openworker_rules_fail_in_german(self):
        """Every value OpenWorker rejects at start is rejected here first, naming field and file."""
        cases = {
            "tools: [files, finance]": "Werkzeug 'finance' kennt OpenWorker nicht",
            "group: finance": "group 'finance' kennt OpenWorker nicht; erlaubt: engineering, general, security",
            "default_permission_mode: yolo": "default_permission_mode 'yolo' kennt OpenWorker nicht",
            "team: boss": "team 'boss' kennt OpenWorker nicht",
            "tools: files": "tools muss eine Liste",
            "version: 2": "version muss in Anführungszeichen",
            "approval_guidance: " + "x" * 2401: "höchstens 2400 Zeichen",
            "connectors: all": "connectors muss eine Liste sein",
            "recommends: [{mcp: agentkit-bmd}]": "recommends nennt MCP-Server 'agentkit-bmd', der unter mcp: fehlt",
            "recommends: [{reason: x}]": "braucht mcp: oder connector:",
            "recommends: [{connector: gmail, tier: must}]": "recommends.tier 'must'",
            "recommends: gmail": "recommends muss eine Liste",
            "recommends: [{connector: gmail}]": "recommends nennt Connector 'gmail', der unter connectors: fehlt",
            "coverage: [code, finance]": "coverage 'finance' kennt OpenWorker nicht",
        }
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "kaputt"
            folder.mkdir()
            for line, message in cases.items():
                (folder / "manifest.md").write_text(f"---\nid: kaputt\n{line}\n---\nPrompt\n", encoding="utf-8")
                with self.subTest(line), self.assertRaisesRegex(Fehler, re.escape(message)):
                    spezialisten.manifest(folder)

    def test_openworker_rules_accept_what_openworker_accepts(self):
        """Rules, not a fixed list: new specialists and new AgentKit servers pass."""
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(spezialisten.SERVERS, {"dokumente": "agentkit.dokumente"}):
            folder = Path(tmp) / "liquiditaetsvorschau"
            folder.mkdir()
            (folder / "manifest.md").write_text(
                "---\nid: liquiditaetsvorschau\ngroup: Engineering\nteam: worker\nversion: \"2\"\n"
                "default_permission_mode: Auto-Approve\ntools: [files, todo, code_files, git, search, shell]\n"
                "mcp: [agentkit-dokumente, github]\nconnectors: [gmail]\napproval_guidance: Normale Arbeit.\n"
                "coverage: [code, deps]\nrecommends: [{mcp: agentkit-dokumente, tier: core}, {connector: gmail}]\n---\nPrompt\n",
                encoding="utf-8")
            self.assertEqual(["agentkit-dokumente", "github"], spezialisten.manifest(folder)["mcp"])
            (folder / "manifest.md").write_text(VALID.replace("kaputt", "liquiditaetsvorschau"), encoding="utf-8")
            self.assertEqual(["files", "todo"], spezialisten.manifest(folder)["tools"])

    def test_every_prompt_shows_progress_and_links_the_result(self):
        for name in spezialisten.ids():
            meta = spezialisten.manifest(name)
            with self.subTest(spezialist=name):
                self.assertIn(spezialisten.PROMPT_FORTSCHRITT, meta["prompt"])
                self.assertIn(spezialisten.PROMPT_ERGEBNIS, meta["prompt"])
                self.assertTrue(meta["approval_guidance"])
                for part in ("Was Sie in den Ordner legen", "Was Sie bekommen", "Was er nie tut"):
                    self.assertIn(part, meta["description"])
        self.assertNotIn("recommends", spezialisten.manifest("finanzanalyse"))

    def test_every_tool_mention_names_a_tool_the_specialist_has(self):
        for name in spezialisten.ids():
            meta = spezialisten.manifest(name)
            texts = {"manifest.md": (meta["ordner"] / "manifest.md").read_text(encoding="utf-8")}
            texts.update({f"skills/{skill}": (spezialisten.SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
                          for skill in meta.get("skills", [])})
            for source, text in texts.items():
                with self.subTest(spezialist=name, datei=source):
                    self.assertEqual([], tool_mention_problems(text, meta.get("mcp", [])))

    def test_tool_mention_check_catches_typos_and_wrong_servers(self):
        mcp = ["agentkit-bmd"]
        self.assertEqual([], tool_mention_problems("`iban_pruefen`, `mcp__agentkit-bmd__uva_berechnen`, "
                                                   "offene_posten, todo_write", mcp))
        self.assertEqual(["iban_prufen: Tippfehler? gemeint ist wohl iban_pruefen"],
                         tool_mention_problems("`iban_prufen`", mcp))
        self.assertEqual(["mcp__agentkit-bmd__dokument_lesen: kein Werkzeug von agentkit-bmd"],
                         tool_mention_problems("mcp__agentkit-bmd__dokument_lesen", mcp))
        self.assertEqual(["mcp__agentkit-dokumente__dokument_lesen: agentkit-dokumente fehlt unter mcp:"],
                         tool_mention_problems("`mcp__agentkit-dokumente__dokument_lesen`", mcp))
        self.assertEqual(["dokument_lesen: agentkit-dokumente fehlt unter mcp:"],
                         tool_mention_problems("mit dokument_lesen lesen", mcp))

    def test_media_holds_small_images_only(self):
        for name in spezialisten.ids():
            media = spezialisten.CATALOG / name / "media"
            for item in (p for p in media.rglob("*") if p.is_file()) if media.is_dir() else ():
                with self.subTest(datei=str(item)):
                    self.assertIn(item.suffix.lower(), spezialisten.MEDIA_TYPES)
                    self.assertLess(item.stat().st_size, spezialisten.MAX_MEDIA_BYTES)

    @unittest.skipUnless(openworker_python(), "kein OpenWorker-Checkout mit .venv neben diesem Repository")
    def test_openworker_parses_every_bundle(self):
        """Drift guard: OpenWorker's own parser accepts every bundle, and its rule sets match ours."""
        with tempfile.TemporaryDirectory() as tmp:
            bundles = [str(spezialisten.export(name, Path(tmp))) for name in spezialisten.ids()]
            source = openworker_python().parents[2]
            done = subprocess.run([str(openworker_python()), "-c", DRIFT_SCRIPT, *bundles], cwd=source,
                                  capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        upstream = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(sorted(spezialisten.TOOL_IDS), upstream["tools"])
        self.assertEqual(sorted(spezialisten.VALID_MODES), upstream["modes"])
        self.assertEqual(sorted(spezialisten.VALID_GROUPS), upstream["groups"])
        self.assertEqual(sorted(spezialisten.VALID_TEAM), upstream["team"])
        self.assertEqual(sorted(spezialisten.VALID_REC_TIERS), upstream["tiers"])
        self.assertEqual(sorted(spezialisten.VALID_COVERAGE), upstream["coverage"])


class SetupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_bundle_holds_manifest_and_its_skills_only(self):
        bundle = spezialisten.export("bmd-buchungsvorschlag", self.base)
        self.assertEqual(["manifest.md", "skills"], sorted(p.name for p in bundle.iterdir()))
        self.assertEqual({"belegeingang", "bmd-import", "ekr-kontenrahmen", "bookkeeping-review", "bankabstimmung",
                          "zahlungsvorschlag", "mahnwesen", "reisekosten"},
                         {p.name for p in (bundle / "skills").iterdir()})
        spezialisten.export("bmd-buchungsvorschlag", self.base)  # a second export replaces the bundle
        self.assertFalse((bundle / "media").exists())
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
        self.assertEqual(["bmd_import_pruefen", "kontoauszug_lesen", "iban_pruefen", "bank_abgleichen",
                          "uva_berechnen", "zahlungsvorschlag", "mahnvorschlag", "reisekosten_berechnen"],
                         entry["include_tools"])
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
        # Skills stay in the bundles; global copies would appear in every coworker, OpenWorker's own too.
        self.assertFalse((self.base / "skills").exists())
        (self.base / "personas.json").write_text("{kaputt", encoding="utf-8")
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}), self.assertRaises(Fehler):
            spezialisten.einrichten(["linkedin-post"])

    def test_einrichten_running_writes_no_global_skills(self):
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}), \
                patch.object(spezialisten, "_openworker", lambda *a, **k: {"ok": True}):
            spezialisten.einrichten(["linkedin-post"])
        self.assertFalse((self.base / "skills").exists())

    def test_broken_bundle_is_removed_and_reported(self):
        (self.base / "personas.json").write_text(json.dumps({"enabled": {"recherche-brief": True}}),
                                                 encoding="utf-8")
        real = spezialisten.manifest

        def strict(spezialist):
            if isinstance(spezialist, Path) and spezialist.name == "recherche-brief":
                raise Fehler("group 'finance' kennt OpenWorker nicht")
            return real(spezialist)

        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}), \
                patch.object(spezialisten, "manifest", strict), \
                self.assertRaisesRegex(Fehler, "recherche-brief wurde nicht installiert: group 'finance'"):
            spezialisten.einrichten(["linkedin-post", "recherche-brief", "finanzanalyse"])
        installed = self.base / "personas-installed"
        self.assertEqual(["linkedin-post"], sorted(p.name for p in installed.iterdir()))
        state = json.loads((self.base / "personas.json").read_text(encoding="utf-8"))
        self.assertEqual({"linkedin-post": True}, state["enabled"])
        self.assertEqual(["linkedin-post"], list(state["installed_meta"]))

    def test_export_copies_media_and_rejects_other_files(self):
        catalog = self.base / "katalog"
        shutil.copytree(spezialisten.CATALOG / "linkedin-post", catalog / "linkedin-post")
        media = catalog / "linkedin-post" / "media"
        media.mkdir()
        (media / "karte.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
        with patch.object(spezialisten, "CATALOG", catalog):
            bundle = spezialisten.export("linkedin-post", self.base / "ziel")
            self.assertEqual(["karte.png"], [p.name for p in (bundle / "media").iterdir()])
            for name, size in (("notiz.txt", 10), ("riesig.png", spezialisten.MAX_MEDIA_BYTES),
                               ("bild.svg", 10), (".versteckt.png", 10), ("unter/bild.png", 10)):
                (media / name).parent.mkdir(exist_ok=True)
                (media / name).write_bytes(b"0" * size)
                with self.subTest(name), self.assertRaisesRegex(Fehler, "nur Bilder"):
                    spezialisten.export("linkedin-post", self.base / "ziel")
                # Checked before writing: the earlier bundle stays whole.
                self.assertEqual(["karte.png"], [p.name for p in (bundle / "media").iterdir()])
                (media / name).unlink()
                if (media / name).parent != media:
                    (media / name).parent.rmdir()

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
        self.assertIn(spezialisten.PROMPT_FORTSCHRITT, spezialisten.manifest("angebot-pruefen")["prompt"])
        self.assertTrue((folder / "evals" / "beispiel" / "eingabe.md").is_file())
        for bad in ("angebot-pruefen", "Gross", "x", "../weg"):
            with self.subTest(bad=bad), self.assertRaises(Fehler):
                spezialisten.neu(bad, "N", "B")


if __name__ == "__main__":
    unittest.main()
