import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PresentationConfusionScanTests(unittest.TestCase):
    def test_active_surfaces_are_clear_and_lock_screen_is_complete(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/presentation_confusion_scan.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertIn("CH1 Line 1 is active", report["truth"])
        self.assertIn("CH2 is preserved and pending last", report["truth"])
        self.assertNotIn("CH2 is the active internal", report["truth"])
        self.assertEqual(report["active_ch2_mentions"], 0)
        self.assertGreaterEqual(report["dashboard_markers_verified"], 12)
        self.assertFalse(report["protected_folder_contents_read"])
        self.assertFalse(report["protected_folder_mutation_performed"])
        self.assertTrue(report["protected_folder_historical_mutation_recorded"])

    def test_presentation_has_mobile_navigation_and_honest_score_scope(self):
        page = (ROOT / "dashboard/index.html").read_text(encoding="utf-8")
        self.assertIn('aria-label="Control plane sections"', page)
        self.assertIn('id="missionFocus"', page)
        self.assertIn("Evidence gate 3 of 10", page)
        self.assertIn("Page score ≠ final quality", page)
        self.assertIn("@media(max-width:650px)", page)


if __name__ == "__main__":
    unittest.main()
