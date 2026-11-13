import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/laptop-wipe-readiness-contract.json"
GATE = ROOT / "scripts/laptop_wipe_readiness_gate.py"


class LaptopWipeReadinessGateTests(unittest.TestCase):
    def test_current_state_is_safely_blocked_without_wipe_capability(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["state"], "BLOCKED_EVIDENCE_INCOMPLETE")
        self.assertFalse(report["wipe_capability_present"])
        self.assertFalse(report["wipe_authorized"])
        self.assertFalse(report["evidence_present"])
        self.assertEqual(report["requirements_verified"], 0)
        self.assertEqual(report["requirements_total"], 15)

    def test_contract_requires_two_independent_encrypted_backups_and_restore(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertEqual(contract["required_drives"], ["C:", "E:", "F:", "G:"])
        self.assertEqual(contract["backup_policy"]["minimum_independent_copies"], 2)
        self.assertTrue(contract["backup_policy"]["same_physical_disk_does_not_count_as_independent"])
        self.assertFalse(contract["backup_policy"]["plaintext_cloud_backup_allowed"])
        self.assertTrue(all(contract["restore_policy"].values()))
        self.assertTrue(all(contract["owner_approval_policy"].values()))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        self.assertIn("trading and finance content", contract["permanent_exclusions"])


if __name__ == "__main__":
    unittest.main()
