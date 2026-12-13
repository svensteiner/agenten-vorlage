"""Reproducible, opt-in Python repair benchmark. Run only on an isolated test host."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from time import monotonic

from agentkit import __version__, coding, sandbox
from agentkit.mcp import Fehler, bounded_read, inside

TASK = (
    "Korrigiere den monatlichen Abrechnungstermin. add_months(start, months) verschiebt ein date "
    "um eine ganzzahlige Zahl von Monaten, auch negativ und über Jahresgrenzen. Behalte den Tag "
    "wenn möglich, sonst nimm den letzten Tag des Zielmonats. next_invoice(start, cycle) muss jede "
    "Rechnung vom ursprünglichen Starttag aus bestimmen, ohne schleichende Verschiebung nach Februar. "
    "Negative Rechnungsnummern sind mit ValueError abzulehnen. Erhalte die Signaturen und verwende "
    "nur die Standardbibliothek. Erstelle pytest-Regressionstests mit assert."
)
SOURCE = {
    "periods.py": b"""def add_months(start, months):
    return start.replace(month=start.month + months)
""",
    "invoice.py": b"""from periods import add_months


def next_invoice(start, cycle):
    date = start
    for _ in range(cycle):
        date = add_months(date, 1)
    return date
""",
    "tests/test_existing.py": b"""from datetime import date
from invoice import next_invoice


def test_regular():
    assert next_invoice(date(2026, 1, 15), 2) == date(2026, 3, 15)


def test_same_day():
    start = date(2024, 2, 29)
    assert next_invoice(start, 0) == start
""",
}
# This test module is only written after the model has finished, into a different directory.
HOLDOUT = b"""from datetime import date, timedelta
import pytest
from periods import add_months
from invoice import next_invoice


def ref(start, delta):
    first = start.replace(day=1)
    for _ in range(abs(delta)):
        first = (first + timedelta(days=32 if delta > 0 else -1)).replace(day=1)
    end = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return min(end, first + timedelta(days=start.day-1))


@pytest.mark.parametrize('day', [date(1999,12,31), date(2000,2,29), date(2023,1,30),
                                 date(2024,1,31), date(2099,12,31), date(2100,3,1)])
@pytest.mark.parametrize('shift', [-25,-13,-12,-2,-1,0,1,2,3,11,12,13,14,24,37])
def test_period(day, shift):
    expected = ref(day, shift)
    assert add_months(day, shift) == expected
    if shift >= 0:
        assert next_invoice(day, shift) == expected
    else:
        with pytest.raises(ValueError):
            next_invoice(day, shift)
"""


INTERVAL_TASK = (
    "Korrigiere merge_slots(slots) und occupied_minutes(slots). Eingabe ist eine Liste von "
    "Tupeln (start, end) mit ganzzahligen Minuten, auch negativ. Jedes Intervall umfasst start "
    "bis ausschließlich end. merge_slots liefert eine neue sortierte Liste von Tupeln. Fasse "
    "überlappende und direkt angrenzende Zeiträume zusammen. Ignoriere leere Intervalle. "
    "occupied_minutes liefert die Gesamtzahl belegter Minuten ohne Doppelzählung. Bei end < start "
    "müssen beide Funktionen ValueError melden. Ändere die Eingabeliste nicht. Erhalte die "
    "Signaturen und verwende nur die Standardbibliothek. Erstelle pytest-Regressionstests mit assert."
)
INTERVAL_SOURCE = {
    "slots.py": b"""def merge_slots(slots):
    return sorted(slots)
""",
    "schedule.py": b"""def occupied_minutes(slots):
    return sum(end - start for start, end in slots)
""",
    "tests/test_existing.py": b"""from schedule import occupied_minutes
from slots import merge_slots


def test_separate():
    slots = [(5, 10), (1, 3)]
    assert merge_slots(slots) == [(1, 3), (5, 10)]
    assert occupied_minutes(slots) == 7


def test_empty():
    assert merge_slots([]) == []
    assert occupied_minutes([]) == 0
""",
}
# Independent minute-by-minute oracle on bounded examples.
INTERVAL_HOLDOUT = b"""import pytest
from slots import merge_slots
from schedule import occupied_minutes


@pytest.mark.parametrize('mask', range(64))
def test_slots(mask):
    options = [(3, 5), (1, 3), (-4, -1), (-2, 2), (0, 0), (1, 7)]
    original = [slot for i, slot in enumerate(options) if mask & (1 << i)]
    minutes = {m for start, end in original for m in range(start, end)}
    starts = sorted(m for m in minutes if m - 1 not in minutes)
    ends = sorted(m + 1 for m in minutes if m + 1 not in minutes)
    slots = list(original)
    result = merge_slots(slots)
    assert result is not slots and result == list(zip(starts, ends))
    assert slots == original
    assert occupied_minutes(slots) == len(minutes)
    assert slots == original


@pytest.mark.parametrize('bad', [[(4, 3)], [(2, 6), (5, 4)], [(-2, -4), (0, 1)]])
def test_bad(bad):
    for fn in (merge_slots, occupied_minutes):
        slots = list(bad)
        with pytest.raises(ValueError):
            fn(slots)
        assert slots == bad


def test_duplicate():
    assert merge_slots([(3, 9), (3, 9)]) == [(3, 9)]
    assert occupied_minutes([(3, 9), (3, 9)]) == 6
"""


@dataclass(frozen=True)
class Case:
    name: str
    task: str
    source: dict[str, bytes]
    regression: str
    holdout: bytes
    count: int

    @property
    def modules(self):
        return [path for path in self.source if not path.startswith("tests/")]

    @property
    def allowed(self):
        return [*self.modules, self.regression]

    @property
    def assignment(self):
        return (f"{self.task}\nNur diese Dateien ändern: {', '.join(sorted(self.allowed))}. "
                f"Erstelle {self.regression} mit pytest und assert. Bestehende Tests in tests sind geschützt. "
                "Der Test muss am alten Stand durch eine fehlgeschlagene Assertion scheitern. "
                "Wirft der Altcode unerwartet eine Ausnahme, fange nur diesen Typ ab und vergleiche "
                "das Ergebnis per assert mit dem fachlichen Sollwert. "
                "Die Tests startet AgentKit separat.\n").encode()


CALENDAR = Case("kalender-v1", TASK, SOURCE, "tests/test_dates.py", HOLDOUT, 90)
INTERVALS = Case("intervalle-v1", INTERVAL_TASK, INTERVAL_SOURCE, "tests/test_slots.py", INTERVAL_HOLDOUT, 68)
CASES = {case.name: case for case in (CALENDAR, INTERVALS)}


def digest(files):
    fingerprints = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    return hashlib.sha256(json.dumps(fingerprints, sort_keys=True).encode()).hexdigest()


def export(folder, cases):
    folder.mkdir()
    for case in cases:
        coding._write(folder / case.name, case.source)
        (folder / f"{case.name}.txt").write_bytes(case.assignment)


def evaluate(case, files):
    """Use exactly the same submission checks for external files and agent patches."""
    result = {"loesung_sha256": digest(files), "bestanden": 0, "erfolg": False}
    if set(files) != set(case.source) | {case.regression} or any(
        files.get(path) != data for path, data in case.source.items() if path not in case.modules
    ):
        return {**result, "befund": "Bestandstests geändert oder Dateien unvollständig."}
    baseline = coding._test(case.source, "tests")
    rc, _ = baseline
    if rc or baseline.failed or baseline.passed != 2:
        raise Fehler("Ausgangsstand konnte nicht bestätigt werden.")
    log = {}
    problem = coding._check(case.source, files, set(case.allowed), case.regression, "tests", log, baseline=baseline)
    if any(item["status"] == 2 for item in log.get("tests", {}).values()):
        return {**result, "befund": "Ungültiger Testlauf im Container. Testcode und Sandbox prüfen."}
    if problem:
        return {**result, "befund": "Änderung oder Regressionstest unzureichend."}
    # Neither the generated regression nor the visible tests can influence this run.
    isolated = {path: files[path] for path in case.modules}
    check = coding._test({**isolated, "test_holdout.py": case.holdout}, "test_holdout.py")
    rc, _ = check
    if rc not in (0, 1) or check.passed + check.failed != case.count or bool(rc) != bool(check.failed):
        return {**result, "befund": "Unvollständige oder ungültige unabhängige Prüfung."}
    return {**result, "bestanden": check.passed, "erfolg": rc == 0,
            "befund": "OK" if rc == 0 else "Unabhängige Prüfung fehlgeschlagen."}


def candidate(case, model):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        coding._write(root, case.source)
        coding._git(root, "init", "--quiet")
        coding._git(root, "add", ".")
        coding._git(root, "-c", "user.name=AgentKit", "-c", "user.email=demo@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-m", "Synthetic " + case.name)
        result = coding.vorschlag(root, case.task, ",".join(case.allowed), "tests", model)
        if coding._snapshot(root) != case.source:
            raise Fehler("Original verändert")
        coding._git(root, "apply", str(result["patch"]))
        files = coding._capture(root, [*case.source, case.regression])
        return files, {"runden": result["runden"], "protokoll": str(result["bericht"])}


def benchmark(model: str | None, case: Case = CALENDAR, folder: Path | None = None) -> dict:
    if bool(model) == (folder is not None):
        raise Fehler("Genau eine Quelle für die Lösung wählen.")
    start = monotonic()
    report = {"fall": case.name, "modell": model, "erwartet": case.count,
              "eingabe_sha256": digest({**case.source, "auftrag": case.assignment}),
              "pruefung_sha256": hashlib.sha256(case.holdout).hexdigest()}
    failure = "AgentKit konnte die Aufgabe nicht abschließen. Auftragsprotokoll prüfen."
    try:
        if folder is not None:
            failure = "Auftragsdatei fehlt oder weicht vom Export ab. Originalexport wiederherstellen."
            assignment = inside(folder, folder / f"{case.name}.txt")
            if bounded_read(assignment, len(case.assignment)) != case.assignment:
                raise Fehler("Auftrag stimmt nicht mit dem Export überein.")
            failure = f"Regressionstest {case.regression} fehlt oder ist nicht lesbar."
            base = inside(folder, folder / case.name)
            if not inside(base, base / case.regression).is_file():
                raise Fehler("Regressionstest fehlt.")
            for name in case.source:
                failure = f"Projektdatei {name} fehlt oder ist nicht lesbar."
                if not inside(base, base / name).is_file():
                    raise Fehler("Projektdatei fehlt.")
            failure = "Projektdateien fehlen oder sind ungültig. Export und Dateigrößen prüfen."
            files = coding._capture(base, [*case.source, case.regression])
        else:
            files, meta = candidate(case, model)
            report.update(meta)
        verification = monotonic()
        failure = "Containerprüfung abgebrochen. Docker und AgentKit-Sandbox prüfen."
        report.update(evaluate(case, files))
        report["pruefsekunden"] = round(monotonic() - verification, 2)
    except (Fehler, OSError, subprocess.SubprocessError):
        report.update(erfolg=False, bestanden=0, befund=failure)
    report["sekunden"] = round(monotonic() - start, 2)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Python-Lösungen im isolierten Testcontainer vergleichen.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", type=Path, help="Aufträge ohne Referenztests in einem neuen Ordner anlegen.")
    mode.add_argument("--vergleich", type=Path, help="Lokale Lösungen ohne Modellaufruf prüfen.")
    mode.add_argument("--modell", help="AgentKit-Lösung erzeugen. Modellaufrufe können Geld kosten.")
    parser.add_argument("--fall", choices=[*CASES, "alle"], help="Standard bei Modellaufrufen ist kalender-v1.")
    parser.add_argument("--testcode-ausfuehren", action="store_true", help="Testcode im Container ausführen.")
    args = parser.parse_args(argv)
    selection = args.fall or ("kalender-v1" if args.modell is not None else "alle")
    cases = list(CASES.values()) if selection == "alle" else [CASES[selection]]
    if args.export is not None:
        try:
            export(args.export, cases)
        except OSError:
            parser.error("Einen neuen, beschreibbaren Zielordner wählen.")
        print(json.dumps({"export": [case.name for case in cases]}))
        return 0
    if not args.testcode_ausfuehren or args.modell == "":
        parser.error("Prüfung erfordert --testcode-ausfuehren und eine gültige Lösungsquelle.")
    rows = [benchmark(args.modell, case, args.vergleich) for case in cases]
    passed = sum(row["erfolg"] for row in rows)
    print(json.dumps({"schema": 1, "agentkit": __version__, "image": sandbox.IMAGE,
                      "aufgaben": len(rows), "geloest": passed, "ergebnisse": rows}))
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
