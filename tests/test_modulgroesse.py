"""Module size: every Python file in agentkit stays small enough to change safely."""
import unittest
from pathlib import Path

import agentkit

PACKAGE = Path(agentkit.__file__).parent
MAX_LINES = 600
# Still too large, but changed in parallel by other work packages; each must be split next and
# then leave this list. They may not grow beyond the hard project limit meanwhile.
PENDING_SPLIT = {"erechnung.py": 800, "zahlungen.py": 800}


def line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


class ModuleSizeTests(unittest.TestCase):
    def test_every_module_stays_below_the_limit(self):
        modules = sorted(PACKAGE.rglob("*.py"))
        self.assertTrue(modules)
        for path in modules:
            limit = PENDING_SPLIT.get(path.name, MAX_LINES) if path.parent == PACKAGE else MAX_LINES
            with self.subTest(modul=str(path.relative_to(PACKAGE))):
                self.assertLess(line_count(path), limit)

    def test_pending_split_list_holds_only_large_modules(self):
        for name in PENDING_SPLIT:
            with self.subTest(modul=name):
                self.assertGreaterEqual(line_count(PACKAGE / name), MAX_LINES,
                                        f"{name} ist klein genug: aus PENDING_SPLIT streichen")


if __name__ == "__main__":
    unittest.main()
