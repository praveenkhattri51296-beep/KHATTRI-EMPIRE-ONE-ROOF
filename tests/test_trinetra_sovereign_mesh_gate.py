import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/trinetra_sovereign_mesh_gate.py"
CONTRACT = ROOT / "config/trinetra-sovereign-mesh-contract.json"


class TrinetraSovereignMeshGateTests(unittest.TestCase):
    def test_vajra_architecture_is_strong_but_not_falsely_deployed(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["state"], "DESIGNED_NOT_DEPLOYED")
        self.assertEqual(report["trust_roots"], 3)
        self.assertEqual(report["backup_standard"], "3-2-1-1-0")
        self.assertEqual(report["active_project_line"], 1)
        self.assertFalse(report["remote_access_live"])
        self.assertFalse(report["wipe_capability"])

    def test_no_single_device_or_cloud_storage_becomes_owner_authority(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["activation_prerequisites"].values()))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        self.assertFalse(contract["trust_roots"]["eye_1_phone"]["exports_private_key"])
        self.assertFalse(contract["trust_roots"]["eye_2_laptop"]["exports_private_key"])
        self.assertIn("cloud storage is never an authorization root", contract["authorization_matrix"]["recovery"])
        self.assertFalse(contract["command_envelope"]["dangerous_offline_queueing"])
        self.assertIn("Drive command mailbox", contract["forbidden"])
        self.assertIn("remote-only wipe", contract["forbidden"])


if __name__ == "__main__":
    unittest.main()
