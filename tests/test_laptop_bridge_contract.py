import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/laptop-owner-approval-bridge-contract.json"
GATE = ROOT / "scripts/laptop_bridge_contract_gate.py"


class LaptopBridgeContractTests(unittest.TestCase):
    def test_gate_passes_without_claiming_remote_access(self):
        result = subprocess.run(
            ["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["contract_process_completion"], 100)
        self.assertEqual(report["live_bridge_readiness"], 0)
        self.assertFalse(report["remote_laptop_access_available"])

    def test_contract_forbids_backdoor_secrets_and_automatic_wipe(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        connection = contract["connection_model"]
        self.assertTrue(connection["device_initiated_outbound_only"])
        self.assertFalse(connection["inbound_listener"])
        self.assertFalse(connection["arbitrary_remote_shell"])
        self.assertFalse(connection["unattended_permanent_session"])
        self.assertFalse(connection["owner_passphrase_collected_by_chat_or_cloud"])
        self.assertFalse(contract["mutation_gate"]["automatic_permanent_deletion"])
        self.assertFalse(contract["mutation_gate"]["ambiguous_or_unique_file_deletion"])
        self.assertIn("trading and finance material", contract["always_excluded"])

    def test_v4_and_policy_bypass_paths_remain_retired(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["superseded_paths"].values()))
        self.assertFalse(contract["readiness"]["device_agent_installed"])
        self.assertEqual(contract["default_capability"]["mode"], "READ_ONLY_METADATA")


if __name__ == "__main__":
    unittest.main()
