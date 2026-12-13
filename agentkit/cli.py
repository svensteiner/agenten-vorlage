"""agentkit: set up, test and run the specialists in OpenWorker."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import __version__, beispiel, bmd, coding, finanzanalyse, pilot, pruefung, selbsttest, spezialisten
from .startbefehl import befehl
from .mcp import Fehler

ALLE = "*"  # --verlauf without an id: every specialist, or the one named before it
BESCHREIBUNG = "AgentKit: Spezialisten für OpenWorker einrichten, prüfen und laufen lassen."
PROG = "python -m agentkit"  # stable usage line; hints use befehl(), the command that works here
# argparse writes its own messages in English; these are the ones a customer can trigger.
_FEHLERTEXTE = (("the following arguments are required", "diese Angaben fehlen"),
                ("unrecognized arguments", "unbekannte Angaben"),
                ("invalid choice", "unbekannter Befehl"),
                ("choose from", "möglich sind"),
                ("expected one argument", "Wert fehlt"),
                ("ambiguous option", "mehrdeutige Angabe"),
                ("could match", "passt zu"),
                ("argument ", "Angabe "))


class _Formatter(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(usage, actions, groups, "Aufruf: " if prefix is None else prefix)


class _Parser(argparse.ArgumentParser):
    """argparse with German headings, help option and error messages."""

    def __init__(self, *args, **kwargs):
        kwargs.update(add_help=False, formatter_class=_Formatter)
        super().__init__(*args, **kwargs)
        self._positionals.title = "Angaben"
        self._optionals.title = "Optionen"
        self.add_argument("-h", "--help", action="help", help="diese Hilfe anzeigen")

    def error(self, message):
        for english, german in _FEHLERTEXTE:
            message = message.replace(english, german)
        self.print_usage(sys.stderr)
        self.exit(2, f"Fehler: {message}\n")


def _list(_args) -> int:
    for name in spezialisten.ids():
        meta = spezialisten.manifest(name)
        print(f"{name:28} {meta.get('tagline', '')}")
    return 0


def _setup(args) -> int:
    chosen = getattr(args, "spezialisten", None) or spezialisten.ids()
    done = spezialisten.einrichten(chosen, root=getattr(args, "ordner", None))
    print(f"{len(done['installiert'])} Spezialisten eingerichtet:")
    for name in done["installiert"]:
        print(f"  - {spezialisten.manifest(name)['name']}")
    missing = [name for name in chosen if name not in done["installiert"]]
    if missing:
        print(f"Nicht eingerichtet: {', '.join(missing)}. Bitte OpenWorker schließen und erneut ausführen.")
        return 1
    if getattr(args, "ordner", None) is None:
        print(f"Vor dem ersten Werkzeugaufruf einen Ordner freigeben: {befehl()} einrichten --ordner <Ordner>")
    step = "OpenWorker neu laden" if done["openworker_laeuft"] else "OpenWorker starten"
    print(f"\nSo geht es weiter: {step}, links unter Coworker einen Spezialisten wählen,\n"
          "Ordner mit den Unterlagen öffnen und den Auftrag in eigenen Worten schreiben.")
    return 0


def _cost(value) -> str:
    return f"{value:.3f} USD" if value is not None else "Kosten unbekannt"


def _headline(r: dict) -> str:
    n = r.get("laeufe", 1)
    status = ("OK    " if r["bestanden"] else "FEHLER") if n == 1 else f"{r['status']} {r['bestanden_laeufe']}/{n}"
    line = f"{status} {r['spezialist']}/{r['fall']}  {r['sekunden']} s, {_cost(r['kosten_usd'])}"
    if r.get("fehlaufrufe") is not None or r.get("abgelehnt") is not None:
        line += f", Werkzeugaufrufe: {r.get('fehlaufrufe') or 0} Fehler, {r.get('abgelehnt') or 0} abgelehnt"
    return line


def _rate(value) -> str:
    return "–" if value is None else f"{value:.2f}"


def _print_result(r: dict) -> None:
    print(_headline(r))
    for problem in r["probleme"]:
        print(f"       - {problem}")
    for reason in r.get("nicht_bewertet", []):
        print(f"       - {reason}")
    n = r.get("laeufe", 1)
    if n > 1:
        print(f"       pass^1 {_rate(r['pass_hoch_k'][1])}, pass^{n} {_rate(r['pass_hoch_k'][n])}, "
              f"pass@{n} {_rate(r['pass_at_k'][n])}")
    if not r["bestanden"]:
        print(f"       Protokoll: {r['ordner']}")


def _history(args) -> int:
    name = args.spezialist if args.verlauf == ALLE else args.verlauf
    report = pruefung.verlauf_auswerten(pruefung.verlauf_lesen(name))
    if not report:
        print(f"Noch kein Verlauf in {pruefung.verlauf_datei()}.")
        return 0
    for r in report:
        marks = f"  {', '.join(r['markierungen'])}" if r["markierungen"] else ""
        print(f"{r['spezialist']}/{r['fall']}  {r['zeit']}  {r['bestanden_laeufe']}/{r['laeufe']} bestanden  "
              f"{r['modell']}  {r['fingerabdruck']}{marks}")
    return 1 if any("REGRESSION" in r["markierungen"] for r in report) else 0


def _calibrate(args) -> int:
    names = [args.spezialist] if args.spezialist else [n for n in spezialisten.ids() if pruefung.kalibrierbar(n)]
    results = [r for name in names for r in pruefung.kalibrieren(name, args.fall, modell=args.modell)]
    for r in results:
        expected = "bestehen" if r["soll_bestehen"] else "durchfallen"
        print(f"{'OK    ' if r['stimmt'] else 'FEHLER'} {r['spezialist']}/{r['fall']}/{r['beispiel']}  "
              f"soll {expected}, {_cost(r['kosten_usd'])}")
        for line in r["probleme"] + r["nicht_bewertet"]:
            print(f"       - {line}")
    agreed = sum(r["stimmt"] for r in results)
    print(f"Bewertungsmodell stimmt bei {agreed} von {len(results)} Beispielen.")
    return 0 if results and agreed == len(results) else 1


def _test(args) -> int:
    if args.verlauf is not None:
        return _history(args)
    if args.kalibrieren:
        return _calibrate(args)
    names = [args.spezialist] if args.spezialist else spezialisten.ids()
    results = [r for name in names
               for r in pruefung.pruefen(name, args.fall, modell=args.modell, wiederholungen=args.wiederholungen)]
    for r in results:
        _print_result(r)
    passed = sum(r["bestanden"] for r in results)
    print(f"{passed} von {len(results)} Prüffällen bestanden.")
    return 0 if passed == len(results) else 1


ERGEBNISSE = {"completed": "erledigt", pruefung.ABGEBROCHEN: "abgebrochen", "interrupted": "abgebrochen",
              "timeout": "Zeitlimit erreicht"}
FEHLER_LAENGE = 200  # characters of the error sentence in the summary


def _duration_and_cost(result: dict) -> str:
    seconds, cost = result.get("sekunden"), result.get("kosten_usd")
    duration = "Dauer unbekannt" if seconds is None else f"Dauer: {round(float(seconds), 1):g} s"
    return f"{duration}, {'Kosten unbekannt' if cost is None else 'Kosten: ' + _cost(cost)}"


# Words before a dot that never end a sentence; besides these, every word of one or two letters
# ("z. B.", "u. a.", "d. h.") counts as an abbreviation.
ABKUERZUNGEN = {"bzw", "ca", "etc", "evtl", "ggf", "inkl", "usw", "vgl", "zzgl"}
_SATZENDE = re.compile(r"(\S*)\.\s+(?=[A-ZÄÖÜ])")


def _first_sentence(line: str) -> str:
    for match in _SATZENDE.finditer(line):
        word = match.group(1).lstrip("([\"'„").lower()
        if not (word.isalpha() and (len(word) <= 2 or word in ABKUERZUNGEN)):
            return line[:match.start() + len(match.group(1)) + 1]
    return line


def _sentence(error: str) -> str:
    """The first sentence of the first line, cut to FEHLER_LAENGE characters."""
    first = _first_sentence((error.strip().splitlines() or [""])[0]).strip()
    first = first if first.endswith((".", "!", "?")) else first + "."
    return first if len(first) <= FEHLER_LAENGE else first[:FEHLER_LAENGE - 1] + "…"


def _file_list_note(beobachtung: pruefung.Beobachtung) -> list[str]:
    if beobachtung.unterbrochen:  # a second Ctrl+C after an aborted run must not claim the run had finished
        fertig = beobachtung.ergebnis.get("ergebnis") != pruefung.ABGEBROCHEN
        return [f"Dateiliste nach Strg+C unvollständig{' (der Lauf selbst war fertig)' if fertig else ''}."]
    if not beobachtung.ergebnis.get(pruefung.VOLLSTAENDIG, True):
        return [f"Dateiliste unvollständig (mehr als {pruefung.MAX_DATEIEN} Dateien im Ordner)."]
    return []


def _summary(beobachtung: pruefung.Beobachtung) -> list[str]:
    """The run in a few German lines: outcome, duration and cost, files written, error, log folder."""
    result, written = beobachtung.ergebnis, beobachtung.geschrieben
    outcome = result.get("ergebnis")
    lines = [f"Ergebnis: {ERGEBNISSE.get(outcome, f'nicht erledigt ({outcome})')}", _duration_and_cost(result)]
    lines += ["Geschriebene Dateien:", *(f"  {p}" for p in written)] if written else ["Geschriebene Dateien: keine"]
    lines += _file_list_note(beobachtung)
    if result.get("fehler"):
        lines.append(f"Fehler: {_sentence(str(result['fehler']))}")
    return [*lines, f"Protokoll: {result.get('protokoll') or 'keines'}"]


def _run(args) -> int:
    beobachtung = pruefung.lauf_beobachten(args.spezialist, args.ordner, args.auftrag, modell=args.modell)
    result = beobachtung.ergebnis
    if args.json:  # the raw result plus one field, for schedules and scripts
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for line in _summary(beobachtung):
            print(line)
    return 0 if result["ergebnis"] == "completed" else 1


def _new(args) -> int:
    folder = spezialisten.neu(args.spezialist, args.name, args.beschreibung)
    print(f"Angelegt: {folder}\nPrompt in manifest.md schreiben, Prüffall in evals/beispiel anpassen, dann:\n"
          f"  {befehl()} pruefen {args.spezialist}")
    return 0


def _sandbox(args) -> int:
    from . import sandbox
    sandbox.prepare()
    print("Docker-Prüfung bestanden. Testumgebung bereit.")
    return 0


def _code(args) -> int:
    result = coding.vorschlag(args.repo, args.auftrag, args.dateien, args.tests, args.modell, args.runden)
    print(f"Geprüfter Patch nach {result['runden']} Runde(n): {result['patch']}")
    print("Testprotokoll:", result["bericht"])
    return 0


def _abnahme(args) -> int:
    report = pruefung.modellabnahme(args.modell)
    ok = [r for r in report if r["status"] == "OK"]
    for row in report:
        print(f"{row['spezialist']}/{row['fall']}  {row['status']}")
    print(f"Modellabnahme {args.modell} – {len(ok)} von {len(report)} Fällen bestanden.")
    return 0 if report and len(ok) == len(report) else 1


def _risiko(args) -> int:
    from . import risiko
    root = args.ordner.resolve(strict=True)
    if not root.is_dir() or not args.datei.is_absolute():
        raise Fehler("Freigegebenen Ordner und absoluten Dateipfad angeben.")
    previous = os.environ.get("AGENTKIT_ROOT")
    if previous and root != Path(previous).resolve():
        raise Fehler("Der Prüfauftrag liegt außerhalb der Freigabe.")
    os.environ["AGENTKIT_ROOT"] = str(root)
    try:
        result = risiko.call(args.art + "_pruefen", {"datei": str(args.datei)})
    finally:
        if previous is None:
            del os.environ["AGENTKIT_ROOT"]
        else:
            os.environ["AGENTKIT_ROOT"] = previous
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"gesperrt": 3, "offen": 2, "zur_pruefung": 0}[result["status"]]


def _pilot(args) -> int:
    if args.schritt == "demo":
        result = pilot.demo()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["bestanden"] else 1
    if args.schritt == "erfassen":
        result = pilot.erfassen(args.ordner, args.mandant, args.datei)
    else:
        result = pilot.entscheiden(args.ordner, args.mandant, args.datei, args.fall, args.sha256,
                                   args.pruefer, args.entscheidung)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["state"] == "gesperrt" else 0


def _ratios(args) -> int:
    _, table = finanzanalyse.compute(args.ordner.resolve(), args.unternehmen, args.jahr)
    print(table)
    return 0


def _bmd(args) -> int:
    arguments = {"datei": str(args.datei.resolve())}
    if args.zuordnung is not None:
        arguments["zuordnung"] = str(args.zuordnung.resolve())
    result = bmd.call("bmd_import_pruefen", arguments)
    print(f"{result['rows']} Zeilen, Summe der Buchungsbeträge {result['betrag_summe']}")
    print(f"Zuordnung: {result['zuordnung']}")
    for problem in result["problems"]:
        print(f"- {problem}")
    for warning in result["warnungen"]:
        print(f"- Hinweis: {warning}")
    print("Formal geprüft. Fachliche Prüfung vor dem Import nötig." if result["passed"] else "Nicht importierbar.")
    return 0 if result["passed"] else 1


def _selftest(args) -> int:
    punkte = selbsttest.pruefen(mit_modell=args.mit_modell, modell=args.modell)
    print(selbsttest.bericht(punkte))
    return 0 if selbsttest.bestanden(punkte) else 1


def _examples_overview() -> int:
    for entry in beispiel.uebersicht():
        print(entry["id"])
        print(f"  {entry['satz']}")
        if entry["auftrag"]:
            print(f"  Beispielauftrag: {entry['auftrag']}")
    print(f"\nBeispielordner anlegen, z. B.: {befehl()} beispiel finanzanalyse")
    return 0


def _example(args) -> int:
    if not args.spezialist:
        return _examples_overview()
    done = beispiel.anlegen(args.spezialist, args.fall, args.ziel)
    print(f'Beispielordner für die Werkzeuge freigeben: {befehl()} einrichten --ordner "{done["ordner"]}"')
    steps = beispiel.schritte(done["name"], f"Diesen Auftrag einfügen (steht auch in {beispiel.LIESMICH}):")
    print(f"Beispielunterlagen für {done['name']} liegen in:", f"  {done['ordner']}", "",
          "So probieren Sie es aus:", *steps, "", done["auftrag"], "",
          f"Fehlt der Spezialist in OpenWorker, zuerst ausführen: {befehl()} einrichten", sep="\n")
    return 0


def _positive(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,6}", value) or int(value) < 1:
        raise argparse.ArgumentTypeError("ganze Zahl ab 1 angeben")
    return int(value)


def parser() -> argparse.ArgumentParser:
    p = _Parser(prog=PROG, description=BESCHREIBUNG,
                epilog="Ohne Befehl werden alle Spezialisten eingerichtet (wie 'einrichten').")
    p.add_argument("--version", action="version", version=f"AgentKit {__version__}",
                   help="Versionsnummer anzeigen")
    p.set_defaults(func=_setup)  # plain "agentkit" sets everything up
    sub = p.add_subparsers(dest="befehl", title="Befehle", metavar="BEFEHL")
    sub.add_parser("spezialisten", help="vorhandene Spezialisten anzeigen").set_defaults(func=_list)

    s = sub.add_parser("einrichten", help="Spezialisten in OpenWorker installieren und Werkzeug-Server eintragen")
    s.add_argument("spezialisten", nargs="*", metavar="SPEZIALIST", help="Kennung, z. B. finanzanalyse (Standard: alle)")
    s.add_argument("--ordner", type=Path, help="die Werkzeuge dürfen nur in diesem Ordner arbeiten")
    s.set_defaults(func=_setup)

    s = sub.add_parser("beispiel", help="Beispielunterlagen zum Ausprobieren in einen neuen Ordner legen")
    s.add_argument("spezialist", nargs="?", metavar="SPEZIALIST",
                   help="Kennung, z. B. finanzanalyse (ohne Angabe: alle Spezialisten mit Beispielauftrag)")
    s.add_argument("--fall", help="ein bestimmtes Beispiel statt des ersten")
    s.add_argument("--ziel", type=Path, metavar="ORDNER",
                   help="neuer Ordner für die Unterlagen (Standard: Dokumente/AgentKit-Beispiele/SPEZIALIST)")
    s.set_defaults(func=_example)

    s = sub.add_parser("sandbox", help="Docker-Testumgebung für Python-Aufträge einrichten und prüfen")
    s.set_defaults(func=_sandbox)

    s = sub.add_parser("code", help="Python-Patch mit Regressionstest in separater Kopie prüfen",
                       description="Nur vertrauenswürdige Projekte. Führt Tests mit lokalem Docker aus. "
                                   "Alle versionierten Python-Dateien im Projekt können ans Modell gehen.")
    s.add_argument("repo", type=Path, help="Stammordner eines sauberen Git-Projekts")
    s.add_argument("--auftrag", required=True, help="Fehler und erwartetes Verhalten")
    s.add_argument("--dateien", required=True, help="Quellpfade und eine neue test_*.py, durch Kommas getrennt")
    s.add_argument("--tests", required=True, help="pytest-Ordner, z. B. tests. Erfordert die Docker-Testumgebung.")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL, help="Modell mit Anbieterpräfix")
    s.add_argument("--runden", type=int, choices=range(1, 6), default=3, help="Maximale Korrekturrunden")
    s.set_defaults(func=_code)

    s = sub.add_parser("lauf", help="ohne Rückfragen im freigegebenen AGENTKIT_LAUFORDNER arbeiten")
    s.add_argument("spezialist", help="Kennung, z. B. bmd-buchungsvorschlag")
    s.add_argument("--ordner", type=Path, required=True, help="Ordner mit den Unterlagen")
    s.add_argument("--auftrag", required=True, help="der Auftrag in eigenen Worten")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL, help="Modell (Standard: %(default)s)")
    s.add_argument("--json", action="store_true",
                   help="Ergebnis als JSON ausgeben (für Zeitpläne und Skripte)")
    s.set_defaults(func=_run)

    s = sub.add_parser("selbsttest", help="prüfen, ob OpenWorker, Spezialisten und Werkzeug-Server bereit sind")
    s.add_argument("--mit-modell", action="store_true",
                   help="zusätzlich einen Mini-Auftrag mit dem Modell laufen lassen (kostet wenige Cent)")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL, help="Modell (Standard: %(default)s)")
    s.set_defaults(func=_selftest)

    s = sub.add_parser("kennzahlen", help="Kennzahlentabelle aus zahlen.csv, ohne KI")
    s.add_argument("ordner", type=Path, help="Ordner mit zahlen.csv")
    s.add_argument("--unternehmen", required=True, help="Name des Unternehmens")
    s.add_argument("--jahr", required=True, help="Geschäftsjahr, z. B. 2026")
    s.set_defaults(func=_ratios)

    s = sub.add_parser("bmd-pruefen", help="BMD-NTCS-Importdatei prüfen, ohne KI")
    s.add_argument("datei", type=Path, help="die Importdatei, z. B. buchungen.csv")
    s.add_argument("--zuordnung", type=Path, metavar="DATEI",
                   help="Kanzleivorgabe der Steuercodes als CSV, z. B. zuordnung.csv (Standard: Standardzuordnung)")
    s.set_defaults(func=_bmd)

    s = sub.add_parser("pruefen", help="Prüffälle ohne Aufsicht in OpenWorker laufen lassen und bewerten")
    s.add_argument("spezialist", nargs="?", help="Kennung (Standard: alle)")
    s.add_argument("--fall", help="nur diesen Prüffall")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL, help="Modell (Standard: %(default)s)")
    s.add_argument("--wiederholungen", type=_positive, default=1, metavar="N",
                   help="jeden Fall N-mal laufen lassen (bis zu 3 gleichzeitig); bestanden nur bei N/N")
    s.add_argument("--verlauf", nargs="?", const=ALLE, metavar="SPEZIALIST",
                   help="frühere Prüfungen anzeigen, mit REGRESSION und NEU markiert")
    s.add_argument("--kalibrieren", action="store_true",
                   help="nur das Bewertungsmodell an beispiel_gut und beispiel_schlecht prüfen")
    s.set_defaults(func=_test)

    s = sub.add_parser("abnahme", help="Modellnachweise aller Spezialisten prüfen, ohne neue Modellaufrufe")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL, help="geprüftes Modell (Standard: %(default)s)")
    s.set_defaults(func=_abnahme)

    from .risiko import tageslauf
    tageslauf.register(sub)
    s = sub.add_parser("risiko", help="Eingangsrechnung oder B2B-Anfrage ohne Modell vorprüfen")
    s.add_argument("art", choices=("eingang", "auftrag"), help="Art der Vorprüfung")
    s.add_argument("--ordner", required=True, type=Path, help="Freigegebener Mandantenordner")
    s.add_argument("--datei", required=True, type=Path, help="Vollständiger Pfad zur XML-Rechnung oder JSON-Anfrage")
    s.set_defaults(func=_risiko)

    s = sub.add_parser("pilot", help="BMD-CSV lokal prüfen und menschliche Entscheidung dokumentieren")
    steps = s.add_subparsers(dest="schritt", required=True, help="Datei erfassen oder Entscheidung festhalten")
    steps.add_parser("demo", help="die drei Musterfälle von AI Studio testen").set_defaults(func=_pilot)
    check = steps.add_parser("erfassen", help="CSV prüfen und Fall anlegen")
    review = steps.add_parser("entscheiden", help="Entscheidung zu einem offenen Fall speichern")
    for step in (check, review):
        step.add_argument("--ordner", type=Path, required=True, help="fester Pilotordner eines Mandanten")
        step.add_argument("--mandant", required=True, help="interne Mandantenkennung")
        step.add_argument("datei", type=Path, help="Datei unter eingang/")
        step.set_defaults(func=_pilot)
    review.add_argument("--fall", required=True, help="Fall-ID aus der Erfassung")
    review.add_argument("--sha256", required=True, help="Prüfsumme der erfassten Datei")
    review.add_argument("--pruefer", required=True, help="interne Prüferkennung")
    review.add_argument("--entscheidung", choices=("geprueft", "abgelehnt"), required=True,
                                help="Ergebnis der fachlichen Prüfung")

    s = sub.add_parser("neu", help="neuen Spezialisten mit Prüffall anlegen")
    s.add_argument("spezialist", help="Kennung, z. B. angebot-pruefen")
    s.add_argument("--name", required=True, help="Anzeigename, z. B. \"Angebot prüfen\"")
    s.add_argument("--beschreibung", required=True, help="ein Satz: was der Spezialist tut")
    s.set_defaults(func=_new)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except Fehler as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:  # a locked or missing file: one German sentence instead of a traceback
        print(f"Fehler: {_os_error(exc)}", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print("Fehler: Zeitlimit für OpenWorker überschritten.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Abgebrochen.", file=sys.stderr)
        return ABGEBROCHEN_CODE


ABGEBROCHEN_CODE = 130  # the usual exit code after Ctrl+C


def _os_error(exc: OSError) -> str:
    where = f"{exc.filename}: " if exc.filename else ""
    if isinstance(exc, FileNotFoundError):
        return f"{where}Datei oder Ordner nicht gefunden. Bitte den Pfad prüfen."
    reason = exc.strerror or str(exc)
    return (f"{where}Datei oder Ordner nicht zugänglich ({reason}). "
            "Ist die Datei in einem anderen Programm geöffnet? Dieses schließen und erneut versuchen.")
