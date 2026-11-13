import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ToonbaaziTruthTests(unittest.TestCase):
    def test_one_source_truth_verifies_in_under_one_second(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/toonbaazi_truth.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertLess(report["elapsed_seconds"], 1.0)
        self.assertEqual(report["source_of_truth"], "repository")
        self.assertEqual(report["series_blueprint"], "Series Canon")
        self.assertEqual(report["active_script"], "Selected Version B")
        self.assertIsNone(report["active_revision_score"])
        self.assertEqual(report["active_revision_page_score"], 84)
        self.assertFalse(report["proven"])
        self.assertFalse(report["release_ready"])
        self.assertEqual(report["freeze"], "OPEN")

    def test_truth_has_one_active_script_and_commands_for_every_score(self):
        truth = json.loads((ROOT / "toonbaazi/truth.json").read_text())
        self.assertTrue((ROOT / truth["active_episode"]["script_path"]).is_file())
        self.assertFalse((ROOT / truth["forbidden_duplicate_active_script"]).exists())
        self.assertTrue(all(row.get("command") for row in truth["scores"]))
        self.assertEqual(truth["active_episode"]["creative_identity"], "Selected Version B")
        self.assertIsNone(truth["active_episode"]["active_revision_quality_score"])


if __name__ == "__main__":
    unittest.main()
