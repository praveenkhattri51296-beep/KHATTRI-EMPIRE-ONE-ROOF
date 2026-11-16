import contextlib
import copy
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import laptop_bridge_contract_gate as gate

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

    def test_owner_reported_drives_are_candidates_not_observed_evidence(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        default = contract["default_capability"]
        self.assertEqual(default["candidate_drives"], ["C:", "D:", "E:", "F:", "G:"])
        self.assertIs(default["drive_presence_must_be_observed"], True)
        self.assertIs(contract["current_evidence"]["laptop_c_e_f_g_inventory_observed"], False)
        self.assertIs(contract["current_evidence"]["laptop_c_d_e_f_g_inventory_observed"], False)
        self.assertFalse(default["reads_file_contents"])
        self.assertFalse(default["opens_encrypted_vaults"])

    def test_drive_scope_presence_and_unobserved_claims_fail_closed(self):
        original = json.loads(CONTRACT.read_text(encoding="utf-8"))
        cases = []
        for drives in (["C:", "E:", "F:", "G:"], ["C:", "D:", "E:", "F:", "G:", "H:"]):
            variant = copy.deepcopy(original)
            variant["default_capability"]["candidate_drives"] = drives
            cases.append(variant)
        for value in (False, None, "true"):
            variant = copy.deepcopy(original)
            variant["default_capability"]["drive_presence_must_be_observed"] = value
            cases.append(variant)
        for key in ("laptop_c_e_f_g_inventory_observed", "laptop_c_d_e_f_g_inventory_observed"):
            variant = copy.deepcopy(original)
            variant["current_evidence"][key] = True
            cases.append(variant)
        with tempfile.TemporaryDirectory(prefix="laptop-bridge-contract-fixture-") as directory:
            path = Path(directory) / "contract.json"
            for variant in cases:
                with self.subTest(variant=variant):
                    path.write_text(json.dumps(variant), encoding="utf-8")
                    output = io.StringIO()
                    with patch.object(gate, "PATH", path), contextlib.redirect_stdout(output):
                        result = gate.main()
                    self.assertEqual(result, 1)
                    report = json.loads(output.getvalue())
                    self.assertFalse(report["ok"])
                    self.assertFalse(report["remote_laptop_access_available"])


if __name__ == "__main__":
    unittest.main()
