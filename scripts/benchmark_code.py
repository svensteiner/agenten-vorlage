"""Reproducible, opt-in Python repair benchmark. Run only on an isolated test host."""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from time import monotonic

from agentkit import coding, pruefung
from agentkit.mcp import Fehler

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


def benchmark(model: str) -> dict:
    start = monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        coding._write(root, SOURCE)
        coding._git(root, "init", "--quiet")
        coding._git(root, "add", ".")
        coding._git(root, "-c", "user.name=AgentKit", "-c", "user.email=demo@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-m", "Synthetic calendar example")
        result = coding.vorschlag(root, TASK, "periods.py,invoice.py,tests/test_dates.py", "tests", model)
        if coding._snapshot(root) != SOURCE:
            raise Fehler("Original verändert")
        coding._git(root, "apply", str(result["patch"]))
        files = coding._capture(root, [*SOURCE, "tests/test_dates.py"])
        # Exclude generated tests here. Only the implementation and independent oracle participate.
        status, output = coding._test({"periods.py": files["periods.py"], "invoice.py": files["invoice.py"],
                                       "test_holdout.py": HOLDOUT}, "test_holdout.py")
        if status or "90 passed" not in output:
            raise Fehler("Unabhängige Prüfung fehlgeschlagen.\n" + output)
        return {"fall": "kalender-v1", "modell": model, "bestanden": 90, "runden": result["runden"],
                "sekunden": round(monotonic() - start, 1), "protokoll": str(result["bericht"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Kostenpflichtiger Test mit lokal ausgeführtem Modellcode.")
    parser.add_argument("--modell", default=pruefung.STANDARD_MODELL)
    parser.add_argument("--testcode-ausfuehren", required=True, action="store_true",
                        help="Lokal auch generierte Tests ausführen. Nur auf isoliertem Testsystem.")
    args = parser.parse_args()
    print(json.dumps(benchmark(args.modell), ensure_ascii=False))
