"""agentkit: set up, test and run the specialists in OpenWorker."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, bmd, finanzanalyse, pruefung, selbsttest, spezialisten
from .mcp import Fehler

ALLE = "*"  # --verlauf without an id: every specialist, or the one named before it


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
    results = [r for name in names for r in pruefung.kalibrieren(name, args.fall)]
    for r in results:
        expected = "bestehen" if r["soll_bestehen"] else "durchfallen"
        print(f"{'OK    ' if r['stimmt'] else 'FEHLER'} {r['spezialist']}/{r['fall']}/{r['beispiel']}  "
              f"soll {expected}, {_cost(r['kosten_usd'])}")
        for line in r["probleme"] + r["nicht_bewertet"]:
            print(f"       - {line}")
    agreed = sum(r["stimmt"] for r in results)
    print(f"Richter stimmt bei {agreed} von {len(results)} Beispielen.")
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


def _run(args) -> int:
    result = pruefung.lauf(args.spezialist, args.ordner, args.auftrag, modell=args.modell)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ergebnis"] == "completed" else 1


def _new(args) -> int:
    folder = spezialisten.neu(args.spezialist, args.name, args.beschreibung)
    print(f"Angelegt: {folder}\nPrompt in manifest.md schreiben, Prüffall in evals/beispiel anpassen, dann:\n"
          f"  agentkit pruefen {args.spezialist}")
    return 0


def _ratios(args) -> int:
    _, table = finanzanalyse.compute(args.ordner.resolve(), args.unternehmen, args.jahr)
    print(table)
    return 0


def _bmd(args) -> int:
    result = bmd.call("bmd_import_pruefen", {"datei": str(args.datei.resolve())})
    print(f"{result['rows']} Zeilen, Summe brutto {result['betrag_summe']}")
    for problem in result["problems"]:
        print(f"- {problem}")
    print("Importierbar." if result["passed"] else "Nicht importierbar.")
    return 0 if result["passed"] else 1


def _selftest(args) -> int:
    punkte = selbsttest.pruefen(mit_modell=args.mit_modell, modell=args.modell)
    print(selbsttest.bericht(punkte))
    return 0 if selbsttest.bestanden(punkte) else 1


def _positive(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError("ganze Zahl ab 1 angeben")
    return int(value)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentkit", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    p.set_defaults(func=_setup)  # plain "agentkit" sets everything up
    sub = p.add_subparsers(dest="befehl")
    sub.add_parser("spezialisten", help="vorhandene Spezialisten anzeigen").set_defaults(func=_list)

    s = sub.add_parser("einrichten", help="Spezialisten in OpenWorker installieren und MCP-Server eintragen")
    s.add_argument("spezialisten", nargs="*", help="Kennungen (Standard: alle)")
    s.add_argument("--ordner", type=Path, help="Werkzeuge der MCP-Server nur in diesem Ordner erlauben")
    s.set_defaults(func=_setup)

    s = sub.add_parser("pruefen", help="Prüffälle autonom in OpenWorker laufen lassen und bewerten")
    s.add_argument("spezialist", nargs="?", help="Kennung (Standard: alle)")
    s.add_argument("--fall", help="nur diesen Prüffall")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL)
    s.add_argument("--wiederholungen", type=_positive, default=1, metavar="N",
                   help="jeden Fall N-mal laufen lassen (bis zu 3 gleichzeitig); bestanden nur bei N/N")
    s.add_argument("--verlauf", nargs="?", const=ALLE, metavar="ID",
                   help="frühere Prüfungen anzeigen, mit REGRESSION und NEU markiert")
    s.add_argument("--kalibrieren", action="store_true",
                   help="nur den Rubrik-Richter auf beispiel_gut und beispiel_schlecht laufen lassen")
    s.set_defaults(func=_test)

    s = sub.add_parser("lauf", help="einen Auftrag autonom auf echten Daten ausführen")
    s.add_argument("spezialist")
    s.add_argument("--ordner", type=Path, required=True, help="Arbeitsordner mit den Unterlagen")
    s.add_argument("--auftrag", required=True)
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL)
    s.set_defaults(func=_run)

    s = sub.add_parser("neu", help="neuen Spezialisten mit Prüffall anlegen")
    s.add_argument("spezialist", help="Kennung, z. B. angebot-pruefen")
    s.add_argument("--name", required=True)
    s.add_argument("--beschreibung", required=True)
    s.set_defaults(func=_new)

    s = sub.add_parser("kennzahlen", help="Kennzahlentabelle aus zahlen.csv eines Ordners")
    s.add_argument("ordner", type=Path)
    s.add_argument("--unternehmen", required=True)
    s.add_argument("--jahr", required=True)
    s.set_defaults(func=_ratios)

    s = sub.add_parser("selbsttest", help="prüfen, ob OpenWorker, Spezialisten und MCP-Server bereit sind")
    s.add_argument("--mit-modell", action="store_true",
                   help="zusätzlich einen Mini-Auftrag mit dem Modell laufen lassen (kostet wenige Cent)")
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL)
    s.set_defaults(func=_selftest)

    s = sub.add_parser("bmd-pruefen", help="BMD-NTCS-Importdatei prüfen")
    s.add_argument("datei", type=Path)
    s.set_defaults(func=_bmd)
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
