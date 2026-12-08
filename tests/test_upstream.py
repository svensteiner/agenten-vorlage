"""Adapted skills keep their license and a well-formed origin record next to them."""

import json
import re
import unittest

from agentkit import spezialisten

PERMISSIVE = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "CC-BY-4.0", "CC0-1.0"}
LICENSE_MARKERS = {"MIT": "MIT License", "Apache-2.0": "Apache License"}
COMMIT = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")


def adapted_skills() -> list:
    return sorted(p for p in spezialisten.SKILLS.iterdir()
                  if (p / "UPSTREAM.json").is_file() or (p / "LICENSE.txt").is_file())


def sources(record: dict) -> list[dict]:
    """One flat record or a list under ``sources``; both shapes are in use."""
    return record["sources"] if "sources" in record else [record]


class UpstreamTests(unittest.TestCase):
    def test_license_and_origin_come_together(self):
        for skill in adapted_skills():
            with self.subTest(skill=skill.name):
                self.assertTrue((skill / "LICENSE.txt").is_file())
                self.assertTrue((skill / "UPSTREAM.json").is_file())

    def test_every_source_is_pinned_and_permissive(self):
        for skill in adapted_skills():
            record = json.loads((skill / "UPSTREAM.json").read_text(encoding="utf-8"))
            license_text = (skill / "LICENSE.txt").read_text(encoding="utf-8")
            for source in sources(record):
                with self.subTest(skill=skill.name, source=source.get("source")):
                    self.assertTrue(source["repository"].startswith("https://github.com/"))
                    self.assertRegex(source["commit"], COMMIT)
                    self.assertTrue(source.get("modified") or record.get("modified"))
                    hashes = source["sha256"]
                    for digest in hashes.values() if isinstance(hashes, dict) else [hashes]:
                        self.assertRegex(digest, SHA256)
                    self.assertIn(source["license"], PERMISSIVE)
                    self.assertIn(LICENSE_MARKERS.get(source["license"], ""), license_text)

    def test_bmd_import_reference_is_bundled_with_its_skill(self):
        skill = spezialisten.SKILLS / "bmd-import"
        self.assertIn("ntcs-import.md", (skill / "SKILL.md").read_text(encoding="utf-8"))
        reference = (skill / "ntcs-import.md").read_text(encoding="utf-8")
        self.assertIn("Checkliste", reference)
        self.assertIn("apaleo-bmd-export", reference)


if __name__ == "__main__":
    unittest.main()
