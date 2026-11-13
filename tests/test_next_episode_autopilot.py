import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NextEpisodeAutopilotTests(unittest.TestCase):
    def test_contract_verifies_without_claiming_missing_evidence(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/next_episode_autopilot.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["stages"], 10)
        self.assertEqual(report["registered_roles"], 22)
        self.assertGreaterEqual(report["recovered_named_references"], 6)
        self.assertGreaterEqual(report["team_discovery_seeds"], 12)
        self.assertTrue(report["automatic_routing"])
        self.assertTrue(report["automatic_truthful_blocking"])
        self.assertFalse(report["automatic_publish_authority"])
        self.assertFalse(report["youtube_analytics_connected"])

    def test_reference_evidence_labels_prevent_owner_claim_invention(self):
        registry = json.loads(
            (ROOT / "toonbaazi/reference-registry.json").read_text(encoding="utf-8")
        )
        verified = {row["name"] for row in registry["owner_named_repository_verified"]}
        seeds = {row["name"] for row in registry["team_discovery_seeds_not_owner_claims"]}
        self.assertIn("HardToonz", verified)
        self.assertIn("Hows Hardy", verified)
        self.assertIn("NOT YOUR TYPE", verified)
        self.assertNotIn("Amitabh Bachchan", verified)
        self.assertIn("Amitabh Bachchan", seeds)
        self.assertTrue(registry["owner_reference_name_unrecovered"])


if __name__ == "__main__":
    unittest.main()
