"""Module size: every Python file in agentkit stays small enough to change safely."""
import inspect
import unittest
from pathlib import Path

import agentkit

PACKAGE = Path(agentkit.__file__).parent
MAX_LINES = 600


def line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


class ModuleSizeTests(unittest.TestCase):
    def test_every_module_stays_below_the_limit(self):
        modules = sorted(PACKAGE.rglob("*.py"))
        self.assertTrue(modules)
        for path in modules:
            with self.subTest(modul=str(path.relative_to(PACKAGE))):
                self.assertLess(line_count(path), MAX_LINES)

    def test_split_modules_keep_every_name_in_the_old_module(self):
        from agentkit import erechnung, erechnung_xml, zahlungen, zahlungen_pain

        for old, new in ((erechnung, erechnung_xml), (zahlungen, zahlungen_pain)):
            own = [name for name, value in vars(new).items()
                   if not name.startswith("__") and not inspect.ismodule(value)
                   and not ((inspect.isclass(value) or inspect.isroutine(value)) and value.__module__ != new.__name__)
                   and name not in ("annotations", "TYPE_CHECKING")]
            self.assertTrue(own)
            for name in own:
                with self.subTest(modul=old.__name__, name=name):
                    self.assertIs(getattr(new, name), getattr(old, name))


if __name__ == "__main__":
    unittest.main()
