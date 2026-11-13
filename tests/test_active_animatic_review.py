import hashlib
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"


class ActiveAnimaticReviewTests(unittest.TestCase):
    def test_dashboard_review_uses_selected_version_b_active_plan(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/build_active_animatic_review.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        page = (ROOT / "dashboard/animatic-review.html").read_text(encoding="utf-8")
        expected = hashlib.sha256((EPISODE / "active-animatic-plan.json").read_bytes()).hexdigest()
        actual = re.search(r'name="source-plan-sha256" content="([a-f0-9]{64})"', page)
        self.assertIsNotNone(actual)
        self.assertEqual(actual.group(1), expected)
        self.assertIn("510 sec · 42 shots · 47 cues · 63 required assets", page)
        self.assertIn("/ 08:30", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)


if __name__ == "__main__":
    unittest.main()
