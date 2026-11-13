import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/control-plane-coverage-contract.json"
GATE = ROOT / "scripts/control_plane_coverage_gate.py"


class ControlPlaneCoverageGateTests(unittest.TestCase):
    def test_meta_gate_verifies_workflow_and_all_queue_commands(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["queue_tasks_verified"], 37)
        self.assertEqual(report["queue_retries"], 0)
        self.assertGreaterEqual(report["workflow_action_pins"], 3)

    def test_contract_is_read_only_and_forbids_dangerous_command_classes(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        forbidden = " ".join(contract["forbidden_command_fragments"]).lower()
        for value in ("powershell", "executionpolicy", "sudo", "rm -rf", "git push", "youtube.upload", "empty_trash"):
            self.assertIn(value, forbidden)
        self.assertIn("control_plane_coverage", contract["queue"]["required_task_ids"])


if __name__ == "__main__":
    unittest.main()
