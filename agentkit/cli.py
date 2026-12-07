"""agentkit: set up, test and run the specialists in OpenWorker."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, bmd, finanzanalyse, pilot, pruefung, spezialisten
from .mcp import Fehler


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


def _test(args) -> int:
    names = [args.spezialist] if args.spezialist else spezialisten.ids()
    results = [r for name in names for r in pruefung.pruefen(name, args.fall, modell=args.modell)]
    for r in results:
        cost = f"{r['kosten_usd']:.3f} USD" if r["kosten_usd"] is not None else "Kosten unbekannt"
        print(f"{'OK    ' if r['bestanden'] else 'FEHLER'} {r['spezialist']}/{r['fall']}  "
              f"{r['sekunden']} s, {cost}")
        for problem in r["probleme"]:
            print(f"       - {problem}")
        if not r["bestanden"]:
            print(f"       Protokoll: {r['ordner']}")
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


def _pilot(args) -> int:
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
    result = bmd.call("bmd_import_pruefen", {"datei": str(args.datei.resolve())})
    print(f"{result['rows']} Zeilen, Summe brutto {result['betrag_summe']}")
    for problem in result["problems"]:
        print(f"- {problem}")
    print("Formal geprüft. Fachliche Prüfung vor dem Import nötig." if result["passed"] else "Nicht importierbar.")
    return 0 if result["passed"] else 1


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
    s.set_defaults(func=_test)

    s = sub.add_parser("lauf", help="alter Einstieg, unbeaufsichtigte Echtläufe sind gesperrt")
    s.add_argument("spezialist")
    s.add_argument("--ordner", type=Path, required=True, help="Arbeitsordner mit den Unterlagen")
    s.add_argument("--auftrag", required=True)
    s.add_argument("--modell", default=pruefung.STANDARD_MODELL)
    s.set_defaults(func=_run)

    s = sub.add_parser("pilot", help="BMD-CSV lokal prüfen und menschliche Entscheidung dokumentieren")
    steps = s.add_subparsers(dest="schritt", required=True)
    check = steps.add_parser("erfassen")
    review = steps.add_parser("entscheiden")
    for step in (check, review):
        step.add_argument("--ordner", type=Path, required=True, help="fester Pilotordner eines Mandanten")
        step.add_argument("--mandant", required=True)
        step.add_argument("datei", type=Path, help="Datei unter eingang/")
        step.set_defaults(func=_pilot)
    review.add_argument("--fall", required=True)
    review.add_argument("--sha256", required=True)
    review.add_argument("--pruefer", required=True, help="interne Prüferkennung")
    review.add_argument("--entscheidung", choices=("geprueft", "abgelehnt"), required=True)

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
    except (OSError, RuntimeError):
        print("Fehler: Arbeitsordner oder Datei nicht verfügbar.", file=sys.stderr)
        return 2
