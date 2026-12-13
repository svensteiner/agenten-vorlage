"""Run every installed persona through a real OpenWorker process with scripted model turns.

No key, provider requests or eval history. This verifies tool wiring, not model quality.
"""
import json
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agentkit import beispiel, pruefung, spezialisten
from agentkit.mcp import Fehler

CASES = {
    "eingangsrechnung": ("standard", "agentkit-risiko/eingang_pruefen",
                          {"datei": "{ordner}/eingang.xml"}, "uid_register"),
    "forderungsagent": ("tagesliste", "agentkit-risiko/forderungen_pruefen",
                        {"datei": "{ordner}/posten.csv", "stichtag": "2026-12-10"}, "nachfassen"),
    "auftragspruefung": ("rahmen", "agentkit-risiko/auftrag_pruefen",
                         {"datei": "{ordner}/auftrag.json"}, "ueberschreitung"),
    "coding-agent": ("rabatt", "read_file", {"path": "modul.py"}, "def rabatt"),
    "bmd-buchungsvorschlag": ("bankabstimmung", "agentkit-bmd/kontoauszug_lesen",
                              {"datei": "{ordner}/kontoauszug-2026-11.xml"}, "saldenpruefung"),
    "controlling-monatsbericht": ("oktober", "agentkit-dokumente/dokument_lesen",
                                  {"datei": "{ordner}/ist.csv"}, "Zeile 1"),
    "finanzanalyse": ("musterbau", "agentkit-finanzanalyse/kennzahlen_berechnen",
                      {"ordner": "{ordner}", "unternehmen": "Musterbau GmbH", "jahr": "2026"}, "EBITDA"),
    "linkedin-post": ("pilotkunde", "read_file", {"path": "fakten.md"}, "Pilot"),
    "liquiditaetsvorschau": ("gehalt-engpass", "agentkit-finanzanalyse/liquiditaet_berechnen",
                             {"ordner": "{ordner}", "unternehmen": "Gruber GmbH"}, "tabelle_md"),
    "monatsabschluss": ("vorauszahlung-versicherung", "agentkit-abschluss/abgrenzungen_berechnen",
                        {"ordner": "{ordner}", "unternehmen": "Fuchs KG", "monat": "03.2026"}, "310,00"),
    "recherche-brief": ("tool-auswahl", "write_file", {"path": "entwurf.md", "content": "Prüfmuster"}, ""),
    "uva-vorbereitung": ("maerz-standardzuordnung", "agentkit-bmd/uva_berechnen",
                         {"buchungen": "{ordner}/buchungen.csv", "zeitraum": "03.2026"}, "standardzuordnung"),
}


def exercise(name: str) -> None:
    case, tool, parameters, expected = CASES[name]
    with tempfile.TemporaryDirectory(prefix="ak-") as tmp:
        base = Path(tmp).resolve()
        work, out = base / "workspace", base / "out"
        out.mkdir()
        beispiel.anlegen(name, case, work)
        pruefung._seed(name, out)
        config = pruefung._mcp_config(name, out, work)
        args = {k: v.replace("{ordner}", work.as_posix()) for k, v in parameters.items()}
        call = {"name": pruefung.werkzeugname(tool), "arguments": args}
        script = base / "turns.json"
        script.write_text(json.dumps([{"text": "Test", "tool_calls": [call]}, {"text": "Fertig."}]), encoding="utf-8")
        command = [str(pruefung.openworker()), "run", "--workspace", str(work), "--coworker", name,
                   "--model", pruefung.STANDARD_MODELL, "--isolated", "--approval-mode", "bypass-approvals",
                   "--no-web-tools", "--out", str(out), "--prompt", "Prüfe das Beispiel.", "--scripted", str(script)]
        if config:
            command += ["--mcp-config", str(config)]
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG", "TMPDIR"}}
        done = subprocess.run(command, cwd=base, capture_output=True, timeout=120, encoding="utf-8",
                              errors="replace", env={**env, "PYTHONUTF8": "1"}, stdin=subprocess.DEVNULL)
        if done.returncode:
            raise AssertionError(f"{name}: {done.stderr[-400:]}")
        summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        trace = (out / "trajectory.json").read_text(encoding="utf-8")
        calls = pruefung.werkzeugaufrufe(out)
        problems = pruefung.werkzeug_probleme({"werkzeuge": [call["name"]], "keine_fehlaufrufe": True}, calls)
        if summary["outcome"] != "completed" or problems or expected.lower() not in trace.lower():
            observations = [step["observation"] for step in json.loads(trace)["steps"] if step.get("observation")]
            raise AssertionError(f"{name}: {problems} {str(observations)[:400]}")
        if tool == "write_file" and (work / "entwurf.md").read_text(encoding="utf-8").strip() != "Prüfmuster":
            raise AssertionError(f"{name}: falscher Dateiinhalt")


class OpenWorkerTests(unittest.TestCase):
    def test_every_specialist_uses_a_real_tool(self):
        self.assertEqual(set(spezialisten.ids()), set(CASES))
        try:
            pruefung.openworker()
        except Fehler as exc:
            self.skipTest(str(exc))
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {name: pool.submit(exercise, name) for name in CASES}
            for name, job in jobs.items():
                with self.subTest(spezialist=name):
                    job.result()
