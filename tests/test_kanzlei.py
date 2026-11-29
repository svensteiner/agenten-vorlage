"""Kanzlei-Edition: receipts folder in, checked BMD import file out."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from agentkit import kanzlei
from agentkit.contracts import ContractError

from tests.test_bmd import GOOD


def text_pdf(text: str) -> bytes:
    """Smallest valid one-page PDF with an extractable text line."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


class FakeEngine:
    """Stands in for the model run: writes what a worker would write."""

    content = GOOD
    tasks: list[str] = []
    agents: list[Path] = []

    def __init__(self, agent, workspace, backend, **kwargs):
        self.workspace, self.kwargs = Path(workspace), kwargs
        FakeEngine.agents.append(Path(agent))

    def run(self, task):
        FakeEngine.tasks.append(task)
        assert self.kwargs["require_approvals"] is False
        assert sorted(self.kwargs["write_policy"].paths) == ["buchungen.csv", "pruefliste.md"]
        (self.workspace / "buchungen.csv").write_text(self.content, encoding="utf-8")
        (self.workspace / "pruefliste.md").write_text("# Prüfliste\n", encoding="utf-8")
        return {"status": "completed"}


class KanzleiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.mandant = Path(self._tmp.name) / "Tischlerei Huber"
        self.belege = self.mandant / "Belege"
        self.belege.mkdir(parents=True)
        (self.belege / "er-17.txt").write_text("Rechnung ER-17\nGesamt 120,00 EUR", encoding="utf-8")
        (self.mandant / "kanzleivorgaben.md").write_text("7600 Büromaterial", encoding="utf-8")

    def workspace(self):
        return Path(tempfile.mkdtemp(dir=self._tmp.name))

    def test_last_month_rolls_over_the_year(self):
        self.assertEqual("2026-10", kanzlei.last_month(date(2026, 11, 29)))
        self.assertEqual("2025-12", kanzlei.last_month(date(2026, 1, 5)))

    def test_text_and_pdf_receipts_become_text_files(self):
        (self.belege / "ar-5.pdf").write_bytes(text_pdf("Rechnung AR-5 Beratung 2400,00 EUR"))
        workspace = self.workspace()
        prepared = kanzlei.prepare(self.mandant, workspace)
        self.assertEqual(["ar-5.pdf", "er-17.txt"], prepared["gelesen"])
        self.assertIn("AR-5", (workspace / "belege" / "ar-5.pdf.md").read_text(encoding="utf-8"))
        self.assertTrue((workspace / "belege" / "er-17.txt.md").read_text(encoding="utf-8").startswith("Quelle: er-17.txt"))
        self.assertEqual("7600 Büromaterial", (workspace / "kanzleivorgaben.md").read_text(encoding="utf-8"))
        self.assertFalse((workspace / kanzlei.UNREADABLE).exists())

    def test_same_stem_does_not_overwrite_and_odd_bytes_do_not_abort(self):
        (self.belege / "er-17.md").write_bytes(b"Rechnung " + bytes([0x81, 0x8D]) + b" ER-17b")
        workspace = self.workspace()
        prepared = kanzlei.prepare(self.mandant, workspace)
        self.assertEqual(["er-17.md", "er-17.txt"], prepared["gelesen"])
        self.assertEqual(2, len(list((workspace / "belege").iterdir())))

    def test_unreadable_receipts_are_listed_not_guessed(self):
        (self.belege / "scan.pdf").write_bytes(b"%PDF-1.4 kaputt")
        (self.belege / "tabelle.xlsx").write_bytes(b"PK")
        workspace = self.workspace()
        prepared = kanzlei.prepare(self.mandant, workspace)
        self.assertEqual(["er-17.txt"], prepared["gelesen"])
        self.assertEqual({"scan.pdf", "tabelle.xlsx"}, {item["datei"] for item in prepared["nicht_lesbar"]})
        listed = (workspace / kanzlei.UNREADABLE).read_text(encoding="utf-8")
        self.assertIn("scan.pdf: kein lesbarer Text", listed)
        self.assertNotIn("scan", " ".join(p.name for p in (workspace / "belege").iterdir()))

    def test_missing_or_empty_receipt_folder_is_refused(self):
        (self.belege / "er-17.txt").unlink()
        with self.assertRaisesRegex(ContractError, "Keine Belege"):
            kanzlei.prepare(self.mandant, self.workspace())
        self.belege.rmdir()
        with self.assertRaisesRegex(ContractError, "Ordner fehlt"):
            kanzlei.prepare(self.mandant, self.workspace())

    def run_with(self, content):
        FakeEngine.content, FakeEngine.tasks, FakeEngine.agents = content, [], []
        with patch("agentkit.engine.Engine", FakeEngine):
            return kanzlei.run(self.mandant, "Tischlerei Huber e.U.", "2026-10", backend=None,
                               now=datetime(2026, 11, 29, 9, 30))

    def test_run_writes_into_a_fresh_result_folder_and_checks_the_import(self):
        report = self.run_with(GOOD)
        self.assertEqual(str(self.mandant.resolve() / "Ergebnis" / "2026-10_20261129-093000"), report["ordner"])
        self.assertTrue(report["importdatei"]["bestanden"])
        self.assertEqual(3, report["importdatei"]["rows"])
        self.assertIn("Tischlerei Huber e.U.", FakeEngine.tasks[0])
        self.assertEqual(self.mandant.resolve() / "Ergebnis" / ".protokoll", FakeEngine.agents[0])
        self.assertIn("3 Buchungen, Summe brutto 2532,50 EUR", kanzlei.summary(report))

    def test_failed_check_tells_the_user_not_to_import(self):
        report = self.run_with(GOOD.replace("120,00;20,00", "120,00;24,00"))
        self.assertFalse(report["importdatei"]["bestanden"])
        self.assertIn("NICHT importieren", kanzlei.summary(report))

    def test_bad_period_and_empty_client_are_refused_before_any_run(self):
        for bad in ("10/2026", "2026-13", "2026-00", "2026-1²"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ContractError, "JJJJ-MM"):
                kanzlei.run(self.mandant, "Huber", bad, backend=None)
        with self.assertRaisesRegex(ContractError, "Mandant fehlt"):
            kanzlei.run(self.mandant, " ", "2026-10", backend=None)
        self.assertFalse((self.mandant / "Ergebnis").exists())


if __name__ == "__main__":
    unittest.main()
