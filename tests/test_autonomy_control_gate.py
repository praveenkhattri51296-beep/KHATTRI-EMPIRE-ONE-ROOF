import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.autonomy_control_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]


class AutonomyControlGateTests(unittest.TestCase):
    def test_current_controls_are_proven_and_deferrals_remain_honest(self):
        report, failures = evaluate(ROOT)
        self.assertFalse(failures)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["adopted"]), 6)
        self.assertEqual(len(report["deferred"]), 5)
        self.assertEqual(report["queue_controls"]["maximum_total_seconds"], 240)
        self.assertEqual(report["queue_controls"]["maximum_seconds_per_task"], 35)
        self.assertEqual(report["queue_controls"]["retries_per_task"], 0)
        self.assertTrue(report["queue_controls"]["same_run_quarantine"])
        self.assertFalse(report["queue_controls"]["cross_run_quarantine_claimed"])
        self.assertTrue(all(value is False for value in report["boundaries"].values()))
        self.assertIn("does not provide durable cross-run quarantine", report["truth"])

    def test_budget_or_cross_run_claim_drift_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for relative in (
                "config/autonomy-engineering.json",
                "config/safe-improvement-queue.json",
                "config/ultimate-extreme-god-tier.json",
                ".github/workflows/control-plane.yml",
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, target)
            queue_path = root / "config/safe-improvement-queue.json"
            queue = json.loads(queue_path.read_text(encoding="utf-8"))
            queue["limits"]["maximum_total_seconds"] = 241
            queue_path.write_text(json.dumps(queue), encoding="utf-8")
            report, failures = evaluate(root)
            self.assertIn("bounded queue evidence does not prove adopted controls", failures)
            self.assertFalse(report["ok"])

            queue["limits"]["maximum_total_seconds"] = 240
            queue_path.write_text(json.dumps(queue), encoding="utf-8")
            engineering_path = root / "config/autonomy-engineering.json"
            engineering = json.loads(engineering_path.read_text(encoding="utf-8"))
            engineering["adopted"]["three_failure_quarantine"] = {
                "reason": "unsupported",
                "proof": "none",
            }
            engineering_path.write_text(json.dumps(engineering), encoding="utf-8")
            report, failures = evaluate(root)
            self.assertIn("adopted autonomy control set drift", failures)
            self.assertIn("autonomy control cannot be both adopted and deferred", failures)


if __name__ == "__main__":
    unittest.main()
