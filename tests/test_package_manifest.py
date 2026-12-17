"""Validation tests for the OMP package manifest, rule, skills, and agent references."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("plan-preflight", "parallel-fanout", "adversarial-review")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)


def parse_frontmatter(text):
    """Extract raw YAML frontmatter block and body from markdown text."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return None, text
    return match.group(1), text[match.end():]


class PackageManifestTest(unittest.TestCase):
    """Validates package.json, rule frontmatter, skill frontmatter, and agent refs."""

    def test_package_json(self):
        pkg_path = ROOT / "package.json"
        self.assertTrue(pkg_path.is_file(), "package.json must exist at repository root")
        data = json.loads(pkg_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("name"), "omp-swarm")
        self.assertIs(data.get("private"), True)
        self.assertIsInstance(data.get("version"), str)
        self.assertTrue(data["version"])
        self.assertIsInstance(data.get("description"), str)
        self.assertTrue(data["description"])
        self.assertIsInstance(data.get("omp"), dict)

    def test_rule_frontmatter(self):
        rule_path = ROOT / "rules" / "omp-swarm.md"
        frontmatter, _ = parse_frontmatter(rule_path.read_text(encoding="utf-8"))
        self.assertIsNotNone(frontmatter, "rules/omp-swarm.md must start with YAML frontmatter")
        self.assertRegex(frontmatter, r"(?m)^description:\s+\S+")
        self.assertRegex(frontmatter, r"(?m)^alwaysApply:\s+true\s*$")
        self.assertRegex(frontmatter, r"(?m)^agents:\s+main\s*$")

    def test_skill_frontmatter(self):
        for skill in SKILLS:
            with self.subTest(skill=skill):
                skill_md = ROOT / "skills" / skill / "SKILL.md"
                self.assertTrue(skill_md.is_file(), f"Missing {skill_md}")
                frontmatter, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
                self.assertIsNotNone(frontmatter, f"{skill_md} missing YAML frontmatter")
                self.assertRegex(frontmatter, rf"(?m)^name:\s+{re.escape(skill)}\s*$")
                self.assertRegex(frontmatter, r"(?m)^description:\s+\S+")

    def test_synth_and_reviewer_references(self):
        synth_path = ROOT / "agents" / "synth.md"
        reviewer_path = ROOT / "skills" / "adversarial-review" / "reviewer.md"
        preflight_script = ROOT / "skills" / "plan-preflight" / "preflight.py"
        self.assertTrue(synth_path.is_file())
        self.assertTrue(reviewer_path.is_file())
        self.assertTrue(preflight_script.is_file())

        synth_fm, _ = parse_frontmatter(synth_path.read_text(encoding="utf-8"))
        self.assertIsNotNone(synth_fm)
        self.assertRegex(synth_fm, r"(?m)^name:\s+synth\s*$")
        self.assertRegex(synth_fm, r"(?m)^structured:\s+true\s*$")
        for key in ("edits", "lines", "planDeviations", "checks", "specConflict"):
            self.assertRegex(synth_fm, rf"\b{key}\b")

        reviewer_text = reviewer_path.read_text(encoding="utf-8")
        self.assertIn("adversarial-reviewer", reviewer_text)
        self.assertIn("adversarial-reviewer-alt", reviewer_text)
        self.assertIn("Handoff:", reviewer_text)


if __name__ == "__main__":
    unittest.main()
