import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/owner_intervention_gate.py"
POLICY = ROOT / "config/owner-intervention-budget.json"


class OwnerInterventionGateTests(unittest.TestCase):
    def test_all_lines_automate_routine_work_and_ch2_stays_last(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["project"], "ULTIMATE EXTREME GOD-TIER")
        self.assertEqual(report["lines_covered"], 7)
        self.assertEqual(report["routine_lines_automatic"], 7)
        self.assertTrue(report["ch2_last"])
        self.assertFalse(report["manual_routine_work_allowed"])
        self.assertFalse(report["repeated_prompting"])
        self.assertFalse(report["secret_collection_allowed"])

    def test_owner_is_only_interrupted_for_non_automatable_approval_classes(self):
        policy = json.loads(POLICY.read_text(encoding="utf-8"))
        self.assertTrue(all(row["approval_only"] for row in policy["approval_classes"].values()))
        self.assertEqual(policy["lines"][1]["owner_intervention"], [])
        self.assertEqual(policy["lines"][3]["owner_intervention"], [])
        self.assertIn("passphrase", policy["forbidden_owner_requests"])
        self.assertIn("manual_test_execution", policy["forbidden_owner_requests"])
        self.assertIn("human_creative_judgment", policy["lines"][-1]["owner_intervention"])


if __name__ == "__main__":
    unittest.main()
