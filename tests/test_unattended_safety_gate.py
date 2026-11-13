import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/unattended_safety_gate.py"
CONTRACT = ROOT / "config/unattended-safety-contract.json"


class UnattendedSafetyGateTests(unittest.TestCase):
    def test_scheduled_automation_has_no_mutation_or_secret_authority(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["mode"], "UNATTENDED_READ_ONLY_VERIFICATION")
        self.assertFalse(report["repository_write_authority"])
        self.assertFalse(report["secrets_available"])
        self.assertFalse(report["laptop_access"])
        self.assertFalse(report["external_publish_or_delete"])
        self.assertEqual(report["artifact_retention_days"], 30)

    def test_contract_fail_closes_every_unattended_boundary(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        forbidden = " ".join(contract["forbidden_workflow_fragments"]).casefold()
        for fragment in ("contents: write", "${{ secrets.", "git push", "youtube.upload", "rm -rf", "sudo "):
            self.assertIn(fragment.casefold(), forbidden)


if __name__ == "__main__":
    unittest.main()
