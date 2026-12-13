"""Reproducible, local acceptance exercise with synthetic CSV files and known results."""
import argparse
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from agentkit import __version__


def generate(folder):
    folder.mkdir()
    files = {}

    def add(name, text):
        path = folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest()

    header = "satzart;konto;gkonto;belegnr;belegdatum;buchsymbol;buchcode;prozent;steuercode;betrag;steuer;text\n"
    for month in range(1, 13):
        rows = [header]
        for index, (rate, net) in enumerate(((20, 1000), (10, 300), (13, 200), (20, 600))):
            purchase = index == 3
            account = "5000;3300" if purchase else "2000;4000"
            tax = net * month * rate // 100
            rows.append(f"0;{account};T{month}-{index};14.{month:02}.2026;{'ER' if purchase else 'AR'};"
                        f"1;{rate};{2 if purchase else 1};{net * month + tax},00;{tax},00;Testfirma\n")
        add(f"monat-{month:02}.csv", "".join(rows))
    add("doppelt.csv", header + rows[1] * 2)
    add("konto-fehlt.csv", header + rows[1].replace("0;2000;", "0;;"))
    add("steuer-falsch.csv", header + rows[1].replace(";2400,00;", ";2409,99;"))
    add("planung/bank.csv", "konto;datum;kontostand;rahmen\nTest;01.12.2026;5000,00;1000,00\n")
    add("planung/offene_posten.csv", "art;partner;betrag;faellig\ndebitor;A;2000,00;02.12.2026\n"
        "kreditor;B;3000,00;09.12.2026\ndebitor;C;6000,00;23.12.2026\n")
    add("planung/termine.csv", "datum;bezeichnung;gruppe;betrag\n16.12.2026;Gehalt;Personal;6000,00\n")
    return files


def rpc(folder, server, calls):
    requests = [json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                            "params": {"name": name, "arguments": args}})
                for i, (name, args) in enumerate(calls)]
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    env["AGENTKIT_ROOT"] = str(folder)
    result = subprocess.run([sys.executable, *(["-I"] if sys.flags.isolated else []),
                             "-m", "agentkit.mcp", server], env=env,
                            cwd=Path(__file__).resolve().parents[1],
                            input="\n".join(requests) + "\n", text=True, capture_output=True, timeout=60, check=True)
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    if [r["id"] for r in replies] != list(range(len(calls))):
        raise ValueError("Unvollständige Antworten des Werkzeugservers.")
    return [r["result"] for r in replies]


def money(value):
    return Decimal(value.replace(".", "").replace(",", "."))


def exercise(target):
    folder = target / "Testfirma"
    hashes = generate(folder)
    checks = []

    def expect(name, actual, expected):
        checks.append({"fall": name, "soll": expected, "ist": actual, "ok": actual == expected})

    calls = []
    for m in range(1, 13):
        path = str(folder / f"monat-{m:02}.csv")
        calls.extend([("bmd_import_pruefen", {"datei": path}),
                      ("uva_berechnen", {"buchungen": path, "zeitraum": f"{m:02}.2026"})])
    negatives = ["doppelt.csv", "konto-fehlt.csv", "steuer-falsch.csv"]
    for name in negatives:
        calls.append(("bmd_import_pruefen", {"datei": str(folder / name)}))
    outside = target / "zweite-firma.csv"
    outside.write_bytes((folder / "monat-01.csv").read_bytes())
    calls.append(("bmd_import_pruefen", {"datei": str(outside)}))
    rows = iter(rpc(folder, "bmd", calls))
    for m in range(1, 13):
        expect(f"Import {m}", next(rows)["structuredContent"]["passed"], True)
        result = next(rows)["structuredContent"]
        # Independent arithmetic. Output VAT 200 + 30 + 26, input VAT 120 per unit.
        actual = [str(money(result[k])) for k in ("umsatzsteuer", "vorsteuer", "betrag")]
        expect(f"UVA {m}", [*actual, result["ergebnis"], result["vollstaendig"]],
               [f"{256*m}.00", f"{120*m}.00", f"{136*m}.00", "Zahllast", True])
    for name in negatives:
        expect(name, next(rows)["structuredContent"]["passed"], False)
    expect("Mandantengrenze", next(rows)["isError"], True)
    reply, = rpc(folder, "finanzanalyse", [("liquiditaet_berechnen", {
        "ordner": str(folder / "planung"), "unternehmen": "Testfirma", "stichtag": "01.12.2026"})])
    low = reply["structuredContent"]["tiefster_stand"]
    expect("Tiefststand", [low["woche"], str(Decimal(low["ende"]))], [3, "-2000.00"])
    expect("Quelldateien unverändert", all(hashlib.sha256((folder / n).read_bytes()).hexdigest() == value
                                           for n, value in hashes.items()), True)
    report = {"version": __version__, "synthetisch": True, "eingaben": hashes, "pruefungen": checks,
              "bestanden": all(c["ok"] for c in checks)}
    (target / "Abnahme.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description="Lokale Werkzeugabnahme mit einer synthetischen Testfirma.")
    parser.add_argument("--ziel", type=Path, help="Neuer Ordner für Daten und Bericht. Ohne Ziel nur temporär.")
    args = parser.parse_args()
    try:
        if args.ziel:
            args.ziel.mkdir()
            result = exercise(args.ziel.resolve())
            print(args.ziel.resolve() / "Abnahme.json")
        else:
            with tempfile.TemporaryDirectory() as tmp:
                result = exercise(Path(tmp).resolve())
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Abnahme abgebrochen. {exc}\n")
    errors = [c["fall"] for c in result["pruefungen"] if not c["ok"]]
    print(f"{len(result['pruefungen']) - len(errors)}/{len(result['pruefungen'])} Prüfungen bestanden.")
    if errors:
        parser.exit(1, "Abweichungen bei " + ", ".join(errors) + "\n")


if __name__ == "__main__":
    main()
