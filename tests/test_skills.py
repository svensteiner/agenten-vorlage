"""Skill references in skills and manifests must point to skills that exist."""

import re
import unittest

from agentkit import spezialisten
from agentkit.mcp import SERVERS

# A skill name in backticks: lower-case words joined by hyphens (`bmd-import`). Field names,
# file names and tool names (`satzart`, `buchungen.csv`, `bmd_import_pruefen`) do not match.
_REFERENCE = re.compile(r"`([a-z0-9]+(?:-[a-z0-9]+)+)`")


def references(text: str) -> set[str]:
    return set(_REFERENCE.findall(text))


class SkillReferenceTests(unittest.TestCase):
    def test_pattern_finds_skill_names_only(self):
        self.assertEqual({"bmd-import", "x-y-z"},
                         references("`bmd-import`, `satzart`, `buchungen.csv`, `a_b`, `x-y-z`, `7600 Büro - x`"))

    def test_no_dead_skill_reference(self):
        skills = {p.name for p in spezialisten.SKILLS.iterdir() if (p / "SKILL.md").is_file()}
        servers = {spezialisten.SERVER_PREFIX + name for name in SERVERS}
        known = skills | set(spezialisten.ids()) | servers
        sources = [p / "SKILL.md" for p in spezialisten.SKILLS.iterdir() if (p / "SKILL.md").is_file()]
        sources += [spezialisten.CATALOG / i / "manifest.md" for i in spezialisten.ids()]
        for source in sources:
            with self.subTest(datei=f"{source.parent.name}/{source.name}"):
                self.assertEqual(set(), references(source.read_text(encoding="utf-8")) - known)


if __name__ == "__main__":
    unittest.main()
