"""Intake guard for .claude/skills (owner-shared reel → free-tools pipeline).

Every skill folder must carry a parseable SKILL.md frontmatter; every
third-party skill (one that ships a SOURCE.md) must retain its upstream
LICENSE; and no skill text may contain outbound exfiltration patterns.
Standard library only, so it runs everywhere the suite runs.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude" / "skills"

# Third-party skills integrated from the owner's shared reels (see SOURCE.md).
THIRD_PARTY = ("humanizer", "hallmark", "impeccable", "ponytail")

EXFIL_PATTERNS = (
    r"curl\s+https?://(?!localhost|127\.0\.0\.1|github\.com|raw\.githubusercontent\.com)",
    r"wget\s+https?://",
    r"webhook\.site",
    r"pastebin\.com",
    r"ngrok\.io",
    r"requestbin",
)


def _frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    return text[3:end] if end != -1 else ""


class ClaudeSkillsIntakeTests(unittest.TestCase):
    def setUp(self):
        # .claude/skills/ is gitignored agent content (see .gitignore:70), so a
        # fresh clone has no skills to validate; skip instead of failing there.
        if not SKILLS.is_dir():
            self.skipTest(".claude/skills/ absent in this checkout (gitignored)")

    def test_skills_directory_exists_with_expected_members(self):
        self.assertTrue(SKILLS.is_dir())
        names = sorted(p.name for p in SKILLS.iterdir() if p.is_dir())
        # The original13 IG skills must survive every intake.
        for ig in ("ig-audit", "ig-caption", "ig-carousel", "ig-comment", "ig-dm",
                   "ig-human", "ig-plan", "ig-profile", "ig-reel", "ig-reply",
                   "ig-repurpose", "ig-story", "ig-viral"):
            self.assertIn(ig, names, f"pre-existing skill {ig} disappeared")
        for new in THIRD_PARTY:
            self.assertIn(new, names, f"reel-integrated skill {new} missing")

    def test_every_skill_has_named_frontmatter(self):
        for skill_dir in sorted(SKILLS.iterdir()):
            if not skill_dir.is_dir():
                continue
            with self.subTest(skill=skill_dir.name):
                skill_md = skill_dir / "SKILL.md"
                self.assertTrue(skill_md.is_file(), f"{skill_dir.name}/SKILL.md missing")
                fm = _frontmatter(skill_md.read_text(encoding="utf-8"))
                self.assertTrue(fm, f"{skill_dir.name}: frontmatter block missing")
                self.assertRegex(fm, r"(?m)^name:\s*\S",
                                 f"{skill_dir.name}: frontmatter name missing")
                self.assertRegex(fm, r"(?m)^description:\s*\S",
                                 f"{skill_dir.name}: frontmatter description missing")

    def test_third_party_skills_retain_license_and_source(self):
        for name in THIRD_PARTY:
            with self.subTest(skill=name):
                folder = SKILLS / name
                self.assertTrue((folder / "LICENSE").is_file(),
                                f"{name}: upstream LICENSE not retained")
                source = folder / "SOURCE.md"
                self.assertTrue(source.is_file(), f"{name}: SOURCE.md missing")
                text = source.read_text(encoding="utf-8")
                self.assertIn("github.com", text)
                self.assertRegex(text, r"Commit: [0-9a-f]{40}")
                self.assertRegex(text, r"License: \S")

    def test_no_skill_text_carries_exfiltration_patterns(self):
        for md in SKILLS.rglob("*.md"):
            text = md.read_text(encoding="utf-8", errors="replace")
            for pattern in EXFIL_PATTERNS:
                with self.subTest(file=str(md.relative_to(ROOT)), pattern=pattern):
                    self.assertIsNone(re.search(pattern, text, re.IGNORECASE),
                                      f"{md.name}: matched {pattern!r}")

    def test_integrated_skill_licenses_are_permissive(self):
        allowed = ("MIT", "Apache", "BSD")
        for name in THIRD_PARTY:
            with self.subTest(skill=name):
                license_text = (SKILLS / name / "LICENSE").read_text(
                    encoding="utf-8", errors="replace")
                self.assertTrue(any(tag in license_text for tag in allowed),
                                f"{name}: LICENSE is not MIT/Apache/BSD")


if __name__ == "__main__":
    unittest.main()
