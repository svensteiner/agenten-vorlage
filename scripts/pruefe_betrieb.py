"""Offline exercise of the review path. All changes stay inside a new temporary directory."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from time import monotonic

from agentkit import __version__, bmd, pilot
from agentkit.mcp import Fehler, bounded_read, inside
from scripts import bmd_stapel


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def denied(action, expected):
    try:
        action()
    except Fehler as exc:
        require(expected in str(exc), f"Unerwarteter Sperrgrund. Erwartet wurde {expected!r}.")
    else:
        raise RuntimeError(f"Sperre fehlt ({expected})")


def sample(i):
    return (";".join(bmd.REQUIRED) + f"\n0;7600;3300;M-{i};14.10.2026;ER;1;20;2;288,00;48,00;Muster\n").encode()


def hashes(folder):
    return {f.relative_to(folder): hashlib.sha256(f.read_bytes()).digest()
            for f in folder.rglob("*") if f.is_file()}


def register(folder):
    with closing(sqlite3.connect((folder / "pruefung.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Register beschädigt")
        return db.execute("SELECT case_id,digest,state,reviewer FROM cases ORDER BY case_id").fetchall()


def _record(path):
    return bmd_stapel.erfassen(path.parent.parent, "demo", Path(path.name))


def exercise(source=None, *, processes=False):
    if source is not None:
        source = source.absolute()
        content = bounded_read(inside(source.parent, source), bmd.MAX_IMPORT_BYTES)
        require(all(code in content for code in (b"ER-17", b"AR-5", b"BA-3")) and b"Q-4" not in content,
                "Nur synthetische Oktober-Ausgabe zulässig.")
    else:
        content = sample(288)
    with tempfile.TemporaryDirectory(prefix="agentkit-betrieb-") as tmp:
        base = Path(tmp).resolve()
        primary, restored = base / "primary", base / "restored"
        inbox = primary / "eingang"
        inbox.mkdir(parents=True)
        proposal = inbox / "vorschlag.csv"
        proposal.write_bytes(content)
        case = pilot.erfassen(primary, "demo", proposal)
        require(case["state"] == "wartet_auf_mensch", "Vorschlag wurde nicht als offen erkannt.")
        denied(lambda: pilot.erfassen(primary, "fremd", proposal), "anderen Mandanten")
        proposal.write_bytes(content + b"\n")
        denied(lambda: pilot.entscheiden(primary, "demo", proposal, case["case_id"], case["digest"],
                                         "test", "abgelehnt"), "geändert")
        proposal.write_bytes(content)
        pilot.entscheiden(primary, "demo", proposal, case["case_id"], case["digest"], "test", "abgelehnt")
        broken = inbox / "fehler.csv"
        broken.write_bytes(sample(289).replace(b";7600;", b";;"))
        require(pilot.erfassen(primary, "demo", broken)["state"] == "gesperrt", "Leeres Konto nicht gesperrt")
        paths = []
        for n in range(100):
            path = inbox / f"muster-{n}.csv"
            path.write_bytes(sample(1000 + n))
            paths.append(path)
        start = monotonic()
        backend = ProcessPoolExecutor if processes else ThreadPoolExecutor
        with backend(max_workers=8) as pool:
            result = list(pool.map(_record, paths * 3))
        elapsed = round(monotonic() - start, 2)
        require(all(r["state"] == "wartet_auf_mensch" for r in result), "Statusfehler unter Last")
        require(len({r["case_id"] for r in result}) == 100 and sum(r["bereits_erfasst"] for r in result) == 200,
                "Wiederholungen nicht eindeutig")
        (primary / "STOP").touch()
        denied(lambda: pilot.erfassen(primary, "demo", proposal), "gestoppt")
        before = register(primary)
        require(len(before) == 102, "Falsche Anzahl Prüffälle")
        shutil.copytree(primary, restored)
        require(hashes(primary) == hashes(restored), "Wiederherstellung nicht bytegleich")
        require(before == register(restored), "Prüfstatus nach Wiederherstellung verändert")
        recovered = restored / "eingang" / proposal.name
        denied(lambda: pilot.erfassen(restored, "demo", recovered), "gestoppt")
        (restored / "STOP").unlink()
        done = subprocess.run([sys.executable, "-X", "utf8", "-m", "agentkit", "pilot", "erfassen",
                               "--ordner", str(restored), "--mandant", "demo", proposal.name],
                              capture_output=True, timeout=30, check=True)
        row = json.loads(done.stdout)
        require(row["state"] == "abgelehnt" and row["case_id"] == case["case_id"] and row["bereits_erfasst"],
                "Entscheidung nach Neustart verloren")
        denied(lambda: pilot.entscheiden(restored, "demo", recovered, row["case_id"], row["digest"],
                                         "test2", "geprueft"), "nicht offen")
        denied(lambda: pilot.erfassen(restored, "fremd", recovered), "anderen Mandanten")
        require(before == register(restored), "Register nach Neustart verändert")
        return {"version": __version__, "quelle": "oktober" if source else "M-288", "aufrufe": len(result),
                "parallel": 8, "technik": backend.__name__, "sekunden": elapsed, "dubletten": 200, "faelle": len(before),
                "mandantentrennung": True, "stopp": True, "wiederanlauf": True, "import": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Wiederanlauf mit temporären Testdaten prüfen")
    parser.add_argument("--oktober", type=Path, help="Nur buchungen.csv aus dem synthetischen Modellfall Oktober")
    parser.add_argument("--prozesse", action="store_true", help="Acht separate Prozesse statt Threads starten")
    args = parser.parse_args()
    print(json.dumps(exercise(args.oktober, processes=args.prozesse), ensure_ascii=False))
