"""The agentkit command line."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit import __version__
from agentkit import cli, pruefung, selbsttest, spezialisten

from tests.test_bmd import GOOD
from tests.test_pruefung import OFFICE_MAPPING, REVERSE_CHARGE
from tests.test_kennzahlen import MUSTER

ROOT = Path(__file__).resolve().parents[1]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.enterContext(patch.dict(os.environ, {"AGENTKIT_LAUFORDNER": str(self.base)}))

    def test_list(self):
        code, out, _ = run("spezialisten")
        self.assertEqual(0, code)
        self.assertIn("finanzanalyse", out)
        self.assertIn("bmd-buchungsvorschlag", out)

    def test_ratios_and_bmd_check(self):
        (self.base / "zahlen.csv").write_text(MUSTER, encoding="utf-8")
        code, out, _ = run("kennzahlen", str(self.base), "--unternehmen", "Musterbau GmbH", "--jahr", "2026")
        self.assertEqual(0, code)
        self.assertIn("EBITDA", out)
        (self.base / "buchungen.csv").write_text(GOOD, encoding="utf-8")
        self.assertEqual(0, run("bmd-pruefen", str(self.base / "buchungen.csv"))[0])
        (self.base / "kaputt.csv").write_text(GOOD.replace("120,00", "abc"), encoding="utf-8")
        code, out, _ = run("bmd-pruefen", str(self.base / "kaputt.csv"))
        self.assertEqual(1, code)
        self.assertIn("Nicht importierbar.", out)

    def test_pilot_demo_and_import_agree_on_exact_amounts(self):
        code, out, _ = run("pilot", "demo")
        self.assertEqual(0, code)
        self.assertTrue(json.loads(out)["bestanden"])
        source = self.base / "buchungen.csv"
        source.write_text(GOOD.replace(";20,00;", ";19,99;"), encoding="utf-8")
        code, out, _ = run("bmd-pruefen", str(source))
        self.assertEqual(1, code)
        self.assertIn("centgenau", out)

    def test_bmd_check_with_office_mapping(self):
        (self.base / "buchungen.csv").write_text(REVERSE_CHARGE, encoding="utf-8")
        code, out, _ = run("bmd-pruefen", str(self.base / "buchungen.csv"))
        self.assertEqual(1, code)
        self.assertIn("Zuordnung: Standardzuordnung", out)
        (self.base / "zuordnung.csv").write_text(OFFICE_MAPPING, encoding="utf-8")
        code, out, _ = run("bmd-pruefen", str(self.base / "buchungen.csv"),
                           "--zuordnung", str(self.base / "zuordnung.csv"))
        self.assertEqual(0, code, out)
        self.assertIn("Zuordnung: Kanzleivorgabe zuordnung.csv", out)
        self.assertIn("Formal geprüft.", out)
        code, _, err = run("bmd-pruefen", str(self.base / "buchungen.csv"), "--zuordnung", str(self.base / "fehlt.csv"))
        self.assertEqual(2, code)
        self.assertIn("Fehler: Keine CSV-Datei", err)

    def test_errors_are_short_german_messages(self):
        code, _, err = run("kennzahlen", str(self.base), "--unternehmen", "X", "--jahr", "2026")
        self.assertEqual(2, code)
        self.assertIn("Fehler: zahlen.csv fehlt", err)

    def test_plain_agentkit_sets_everything_up_and_says_what_next(self):
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}):
            code, out, _ = run()
        self.assertEqual(0, code)
        self.assertIn(f"{len(spezialisten.ids())} Spezialisten eingerichtet", out)
        self.assertIn("OpenWorker starten", out)
        self.assertIn("Linkedin-Post", out.title())
        with patch.dict(os.environ, {"COWORKER_STATE_DIR": str(self.base)}),                 patch("agentkit.spezialisten._openworker", return_value={"ok": True}):
            code, out, _ = run("einrichten", "linkedin-post")
        self.assertEqual(0, code)
        self.assertIn("1 Spezialisten eingerichtet", out)
        self.assertIn("OpenWorker neu laden", out)

    def test_pruefen_prints_results_and_fails_on_a_failed_case(self):
        results = [{"spezialist": "a", "fall": "x", "bestanden": True, "probleme": [], "sekunden": 3,
                    "kosten_usd": 0.01, "ordner": "o"},
                   {"spezialist": "a", "fall": "y", "bestanden": False, "probleme": ["post.md: fehlt"],
                    "sekunden": 4, "kosten_usd": None, "ordner": "o2"}]
        with patch.object(pruefung, "pruefen", return_value=results):
            code, out, _ = run("pruefen", "linkedin-post")
        self.assertEqual(1, code)
        self.assertIn("OK     a/x  3 s, 0.010 USD", out)
        self.assertIn("- post.md: fehlt", out)
        self.assertIn("1 von 2 Prüffällen bestanden.", out)

    def test_lauf_prints_a_short_german_summary(self):
        (self.base / "alt.md").write_text("bleibt", encoding="utf-8")

        def writes(name, ordner, auftrag, *, modell):
            (ordner / "Analyse").mkdir()
            (ordner / "Analyse" / "memo.md").write_text("neu", encoding="utf-8")
            (ordner / ".coworker").mkdir()
            (ordner / ".coworker" / "config.toml").write_text("intern", encoding="utf-8")
            return {"ergebnis": "completed", "fehler": None, "protokoll": "P", "sekunden": 12.54,
                    "kosten_usd": 0.0123}

        with patch.object(pruefung, "lauf", side_effect=writes) as lauf:
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")
        self.assertEqual(0, code)
        self.assertEqual(Path(self.base), lauf.call_args.args[1])
        self.assertEqual(["Ergebnis: erledigt", "Dauer: 12.5 s, Kosten: 0.012 USD", "Geschriebene Dateien:",
                          f"  {self.base.resolve() / 'Analyse' / 'memo.md'}", "Protokoll: P"], out.splitlines())

    def test_lauf_names_the_error_in_one_sentence(self):
        failed = {"ergebnis": "timeout", "fehler": "Zeit abgelaufen. Details folgen\nZeile 2", "protokoll": "P",
                  "sekunden": None, "kosten_usd": None}
        with patch.object(pruefung, "lauf", return_value=failed):
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")
        self.assertEqual(1, code)
        for line in ("Ergebnis: Zeitlimit erreicht", "Dauer unbekannt, Kosten unbekannt",
                     "Geschriebene Dateien: keine", "Fehler: Zeit abgelaufen."):
            self.assertIn(line, out.splitlines())
        with patch.object(pruefung, "lauf", return_value={**failed, "ergebnis": "crash", "fehler": "x" * 400}):
            out = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")[1]
        self.assertIn("Ergebnis: nicht erledigt (crash)", out)
        self.assertIn("Fehler: " + "x" * 199 + "…", out)

    def test_error_sentence_is_not_cut_at_german_abbreviations(self):
        for error, sentence in (("Es fehlt z. B. die Datei. Danach Rest", "Es fehlt z. B. die Datei."),
                                ("Konto u. a. gesperrt bzw. Beleg fehlt. Weiter", "Konto u. a. gesperrt bzw. Beleg fehlt."),
                                ("Abbruch. kein Satzende. Hier", "Abbruch. kein Satzende."),
                                ("Version 3. Danach", "Version 3.")):
            self.assertEqual(sentence, cli._sentence(error))

    def test_lauf_marks_a_capped_file_list_as_incomplete(self):
        for i in range(3):
            (self.base / f"{i}.txt").write_text("x", encoding="utf-8")
        result = {"ergebnis": "completed", "fehler": None, "protokoll": "P", "sekunden": 1, "kosten_usd": None}
        with patch.object(pruefung, "MAX_DATEIEN", 2), patch.object(pruefung, "lauf", return_value=result):
            self.assertEqual(2, len(pruefung.dateistand(self.base).dateien))
            self.assertFalse(pruefung.dateistand(self.base).vollstaendig)
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")
            self.assertEqual(0, code)
            self.assertIn("Dateiliste unvollständig (mehr als 2 Dateien im Ordner).", out.splitlines())
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x", "--json")
        self.assertEqual({**result, "dateiliste_vollstaendig": False}, json.loads(out))
        self.assertTrue(pruefung.dateistand(self.base).vollstaendig)

    def test_ctrl_c_before_the_run_starts_nothing(self):
        with patch.object(pruefung, "dateistand", side_effect=KeyboardInterrupt),                 patch.object(pruefung, "lauf") as lauf:
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")
        lauf.assert_not_called()
        self.assertEqual(1, code)
        self.assertEqual(["Ergebnis: abgebrochen", "Dauer unbekannt, Kosten unbekannt", "Geschriebene Dateien: keine",
                          "Fehler: Mit Strg+C abgebrochen.", "Protokoll: keines"], out.splitlines())

    def test_ctrl_c_after_the_run_keeps_the_real_result(self):
        (self.base / "alt.md").write_text("bleibt", encoding="utf-8")
        result = {"ergebnis": "completed", "fehler": None, "protokoll": "P", "sekunden": 2, "kosten_usd": 0.5}

        def writes(name, ordner, auftrag, *, modell):
            for i in range(3):
                (ordner / f"neu{i}.md").write_text("neu", encoding="utf-8")
            return result

        real_stat = Path.stat
        seen = []

        def interrupted_on_second_file(path, *args, **kwargs):
            if path.name.startswith("neu"):
                seen.append(path.name)
                if len(seen) == 2:
                    raise KeyboardInterrupt
            return real_stat(path, *args, **kwargs)

        with patch.object(pruefung, "lauf", side_effect=writes),                 patch.object(Path, "stat", interrupted_on_second_file):
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")
        self.assertEqual(0, code)
        lines = out.splitlines()
        self.assertEqual(["Ergebnis: erledigt", "Dauer: 2 s, Kosten: 0.500 USD", "Geschriebene Dateien:",
                          f"  {self.base.resolve() / seen[0]}",
                          "Dateiliste nach Strg+C unvollständig (der Lauf selbst war fertig).", "Protokoll: P"], lines)
        self.assertNotIn("abgebrochen", out)

    def test_ctrl_c_after_the_run_shows_in_json(self):
        result = {"ergebnis": "completed", "fehler": None, "protokoll": "P", "sekunden": 2, "kosten_usd": 0.5}
        (self.base / "a.md").write_text("x", encoding="utf-8")
        scans = iter([pruefung.Dateistand({}, True)])

        def second_scan_interrupted(folder, stand):
            raise KeyboardInterrupt

        with patch.object(pruefung, "lauf", return_value=result),                 patch.object(pruefung, "dateistand", side_effect=lambda folder: next(scans)),                 patch.object(pruefung, "_erfassen", side_effect=second_scan_interrupted):
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x", "--json")
        self.assertEqual(0, code)
        self.assertEqual({**result, "dateiliste_vollstaendig": False}, json.loads(out))

    def test_second_ctrl_c_after_an_aborted_run_does_not_claim_it_finished(self):
        aborted = pruefung.abgebrochen(protokoll="P")
        with patch.object(pruefung, "lauf", return_value=aborted),                 patch.object(pruefung, "_erfassen", side_effect=[True, KeyboardInterrupt]):
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x")
        self.assertEqual(1, code)
        lines = out.splitlines()
        self.assertIn("Ergebnis: abgebrochen", lines)
        self.assertIn("Dateiliste nach Strg+C unvollständig.", lines)
        self.assertNotIn("fertig", out)

    def test_lauf_json_is_the_raw_result_plus_one_field(self):
        result = {"ergebnis": "completed", "fehler": None, "protokoll": "P", "sekunden": 3, "kosten_usd": None}
        with patch.object(pruefung, "lauf", return_value=result):
            code, out, _ = run("lauf", "linkedin-post", "--ordner", str(self.base), "--auftrag", "x", "--json")
        self.assertEqual(0, code)
        expected = {**result, "dateiliste_vollstaendig": True}
        self.assertEqual(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", out)
        self.assertEqual(list(result), list(json.loads(out))[:-1])  # old fields first, in the old order

    def test_lauf_names_a_missing_folder(self):
        code, _, err = run("lauf", "linkedin-post", "--ordner", str(self.base / "fehlt"), "--auftrag", "x")
        self.assertNotEqual(0, code)
        self.assertIn("Ordner fehlt", err)

    def test_beispiel_without_specialist_lists_tasks(self):
        code, out, _ = run("beispiel")
        self.assertEqual(0, code)
        self.assertIn("finanzanalyse\n  Jahresabschluss rein", out)
        self.assertIn("Beispielauftrag: Erstelle das Memo", out)
        self.assertIn(f"{cli.befehl()} beispiel finanzanalyse", out)

    def test_hints_use_the_start_command_of_this_machine(self):
        with patch.object(cli, "befehl", return_value="py -3 -m agentkit"):
            _, out, _ = run("beispiel", "finanzanalyse", "--ziel", str(self.base / "probe"))
            _, listing, _ = run("beispiel")
            with patch("agentkit.spezialisten.neu", return_value=self.base):
                _, created, _ = run("neu", "angebot", "--name", "Angebot", "--beschreibung", "B")
            help_text = cli.parser().format_help()
        self.assertIn("zuerst ausführen: py -3 -m agentkit einrichten", out)
        self.assertIn("z. B.: py -3 -m agentkit beispiel finanzanalyse", listing)
        self.assertIn("  py -3 -m agentkit pruefen angebot", created)
        self.assertIn("Ohne Befehl werden alle Spezialisten eingerichtet", help_text)
        self.assertIn("Aufruf: python -m agentkit", help_text)  # the usage line stays stable

    def test_building_the_parser_never_probes_the_start_command(self):
        # befehl() may start "py -3"; plain calls such as --version must not wait for it.
        with patch.object(cli, "befehl", side_effect=AssertionError("befehl() beim Parser-Bau")):
            cli.parser().format_help()

    def test_beispiel_creates_a_folder_and_names_the_next_steps(self):
        target = self.base / "probe"
        code, out, _ = run("beispiel", "finanzanalyse", "--ziel", str(target))
        self.assertEqual(0, code)
        self.assertIn(f"liegen in:\n  {target.resolve()}\n", out)
        self.assertIn("Coworker „Finanzanalyse“ wählen", out)
        self.assertIn(f"Der Mandantenordner ist {target.resolve()}.", out)
        self.assertTrue((target / "zahlen.csv").is_file())
        code, _, err = run("beispiel", "finanzanalyse", "--fall", "gibt-es-nicht")
        self.assertEqual(2, code)
        self.assertIn("Fehler: Beispiel 'gibt-es-nicht' gibt es nicht", err)

    def test_neu(self):
        with patch("agentkit.spezialisten.neu", return_value=self.base) as neu:
            code, out, _ = run("neu", "angebot", "--name", "Angebot", "--beschreibung", "B")
        self.assertEqual(0, code)
        neu.assert_called_once_with("angebot", "Angebot", "B")
        self.assertIn("agentkit pruefen angebot", out)

    def test_selbsttest_exit_code_follows_red_items_only(self):
        green = [selbsttest.Punkt("Python", selbsttest.GRUEN, "3.12"),
                 selbsttest.Punkt("Schlüssel", selbsttest.GELB, "fehlt", "eintragen")]
        with patch.object(selbsttest, "pruefen", return_value=green) as checks:
            code, out, _ = run("selbsttest")
        self.assertEqual(0, code)
        self.assertFalse(checks.call_args.kwargs["mit_modell"])
        self.assertIn("[GELB] Schlüssel: fehlt", out)
        self.assertIn("Bereit; gelbe Punkte sind optional.", out)
        red = [*green, selbsttest.Punkt("MCP-Server", selbsttest.ROT, "startet nicht", "neu einrichten")]
        with patch.object(selbsttest, "pruefen", return_value=red) as checks:
            code, out, _ = run("selbsttest", "--mit-modell", "--modell", "m")
        self.assertEqual(1, code)
        self.assertEqual({"mit_modell": True, "modell": "m"}, checks.call_args.kwargs)
        self.assertIn("-> neu einrichten", out)
        self.assertIn("1 Punkt ist rot", out)
        with patch.object(selbsttest, "pruefen", return_value=[*red, red[-1]]):
            self.assertIn("2 Punkte sind rot", run("selbsttest")[1])

    def test_file_errors_and_ctrl_c_are_short_german_messages(self):
        locked = PermissionError(13, "Zugriff verweigert", "C:/Ö Daten/mcp.json")
        with patch.object(spezialisten, "einrichten", side_effect=locked):
            code, out, err = run("einrichten")
        self.assertEqual((2, ""), (code, out))
        self.assertIn("Fehler: C:/Ö Daten/mcp.json: Datei oder Ordner nicht zugänglich (Zugriff verweigert)", err)
        self.assertNotIn("Traceback", err)
        with patch.object(spezialisten, "einrichten", side_effect=OSError("kaputt")):
            self.assertIn("nicht zugänglich (kaputt)", run("einrichten")[2])
        missing = FileNotFoundError(2, "No such file", "C:/Ö Daten/fehlt.csv")
        with patch.object(spezialisten, "einrichten", side_effect=missing):
            err = run("einrichten")[2]
        self.assertIn("C:/Ö Daten/fehlt.csv: Datei oder Ordner nicht gefunden", err)
        self.assertNotIn("anderen Programm", err)
        with patch.object(spezialisten, "einrichten", side_effect=KeyboardInterrupt):
            self.assertEqual((cli.ABGEBROCHEN_CODE, "", "Abgebrochen.\n"), run("einrichten"))

    def test_module_entry_point(self):
        done = subprocess.run([sys.executable, "-m", "agentkit", "--version"], cwd=ROOT, capture_output=True,
                              text=True, timeout=60, check=True)
        self.assertEqual(f"AgentKit {__version__}", done.stdout.strip())

    def test_help_and_argument_errors_are_german(self):
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["lauf", "--help"])
        self.assertEqual(0, stop.exception.code)
        text = out.getvalue()
        for part in ("Aufruf: python -m agentkit lauf", "Optionen:", "diese Hilfe anzeigen",
                     "der Auftrag in eigenen Worten"):
            self.assertIn(part, text)
        self.assertNotIn("show this help", text)
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()) as err:
            cli.main(["lauf", "linkedin-post"])
        self.assertEqual(2, stop.exception.code)
        self.assertIn("Fehler: diese Angaben fehlen: --ordner, --auftrag", err.getvalue())
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            cli.main(["gibtsnicht"])
        self.assertIn("unbekannter Befehl: 'gibtsnicht'", err.getvalue())
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            cli.main(["selbsttest", "--m"])
        self.assertIn("mehrdeutige Angabe: --m passt zu", err.getvalue())

    def test_every_option_explains_itself(self):
        subparsers = next(a for a in cli.parser()._actions if isinstance(a, cli.argparse._SubParsersAction))
        for name, sub in subparsers.choices.items():
            for action in sub._actions:
                self.assertTrue(action.help, f"{name} {action.dest}")


if __name__ == "__main__":
    unittest.main()
