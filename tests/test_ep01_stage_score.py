import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EP01StageScoreTests(unittest.TestCase):
    def test_exact_candidate_scores_verify_and_stop_at_real_blocker(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/ep01_stage_score.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["page_scores"]["script_100"], 84)
        self.assertEqual(report["page_scores"]["dialogue_comedy_language_100"], 82)
        self.assertEqual(report["page_scores"]["khattri_dignity_and_aura_100"], 84)
        self.assertEqual(report["current_stage"], 3)
        self.assertTrue(report["current_stage_status"].startswith("BLOCKED_"))
        self.assertFalse(report["release_ready"])


if __name__ == "__main__":
    unittest.main()
