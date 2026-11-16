import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import laptop_wipe_readiness_gate as gate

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

    def evaluate_temp(self, root):
        output = io.StringIO()
        with patch.object(gate, 'ROOT', root), patch.object(gate, 'CONTRACT', root / 'config/laptop-wipe-readiness-contract.json'), contextlib.redirect_stdout(output):
            result = gate.main()
        return result, json.loads(output.getvalue())

    def test_fifteen_boolean_assertions_do_not_create_wipe_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'config').mkdir(); (root / 'state').mkdir()
            shutil.copy2(CONTRACT, root / 'config/laptop-wipe-readiness-contract.json')
            evidence = {'evidence': {name: {'verified': True} for name in gate.REQUIRED_EVIDENCE}, 'trading_finance_touched': False, 'raw_personal_data_uploaded_to_arena': False, 'disk_map_unchanged': True}
            path = root / gate.EVIDENCE_PATH; path.write_text(json.dumps(evidence)); before = path.read_bytes()
            result, report = self.evaluate_temp(root)
            self.assertEqual(result, 0); self.assertEqual(report['state'], 'BLOCKED_EVIDENCE_INCOMPLETE')
            self.assertEqual(report['requirements_verified'], 0); self.assertEqual(report['requirements_asserted_unverified'], 15)
            self.assertFalse(report['wipe_authorized']); self.assertFalse(report['wipe_capability_present'])
            self.assertIsNone(report['trading_finance_excluded']); self.assertEqual(path.read_bytes(), before)
            self.assertIn('physical_device_availability', report['additional_required_unverified'])

    def test_ambiguous_evidence_missing_policy_and_traversal_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'config').mkdir(); (root / 'state').mkdir()
            cp = root / 'config/laptop-wipe-readiness-contract.json'; original = json.loads(CONTRACT.read_text())
            path = root / gate.EVIDENCE_PATH
            variants = []
            x = json.loads(json.dumps(original)); x['required_evidence'] = []; variants.append(x)
            x = json.loads(json.dumps(original)); x['required_drives'] = ['C:', 'E:', 'F:', 'G:']; variants.append(x)
            x = json.loads(json.dumps(original)); x['required_drives'].append('H:'); variants.append(x)
            x = json.loads(json.dumps(original)); x['evidence_path'] = '../outside'; variants.append(x)
            x = json.loads(json.dumps(original)); x['restore_policy'] = {}; variants.append(x)
            x = json.loads(json.dumps(original)); x['owner_approval_policy'] = {}; variants.append(x)
            x = json.loads(json.dumps(original)); x['boundaries'].pop('automatic_delete'); variants.append(x)
            for variant in variants:
                with self.subTest(variant=variant):
                    cp.write_text(json.dumps(variant)); result, report = self.evaluate_temp(root)
                    self.assertEqual(result, 1); self.assertEqual(report['state'], 'BLOCKED_EVIDENCE_INCOMPLETE'); self.assertFalse(report['wipe_authorized'])
            cp.write_text(json.dumps(original))
            for raw in ('{"evidence":{},"evidence":{}}', '[]', '{'):
                path.write_text(raw); before = path.read_bytes(); result, report = self.evaluate_temp(root)
                self.assertEqual(result, 1); self.assertEqual(report['state'], 'BLOCKED_EVIDENCE_INCOMPLETE'); self.assertEqual(before, path.read_bytes())

    def test_symlinked_evidence_or_parent_is_rejected_without_reading_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'repo'; root.mkdir(); (root / 'config').mkdir(); (root / 'state').mkdir()
            shutil.copy2(CONTRACT, root / 'config/laptop-wipe-readiness-contract.json')
            target = Path(temp) / 'outside.json'; target.write_text('{"private":true}'); before = target.read_bytes()
            (root / gate.EVIDENCE_PATH).symlink_to(target)
            result, report = self.evaluate_temp(root)
            self.assertEqual(result, 1); self.assertEqual(report['state'], 'BLOCKED_EVIDENCE_INCOMPLETE'); self.assertFalse(report['evidence_present'])
            (root / gate.EVIDENCE_PATH).unlink(); (root / 'state').rmdir()
            outside = Path(temp) / 'outside'; outside.mkdir()
            (outside / 'laptop-wipe-readiness-evidence.json').write_text('{"private":true}')
            (root / 'state').symlink_to(outside, target_is_directory=True)
            result, report = self.evaluate_temp(root)
            self.assertEqual(result, 1); self.assertFalse(report['evidence_present']); self.assertFalse(report['wipe_authorized'])
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual((outside / 'laptop-wipe-readiness-evidence.json').read_text(), '{"private":true}')

    def test_contract_requires_two_independent_encrypted_backups_and_restore(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertEqual(contract["required_drives"], ["C:", "D:", "E:", "F:", "G:"])
        self.assertEqual(contract["backup_policy"]["minimum_independent_copies"], 2)
        self.assertTrue(contract["backup_policy"]["same_physical_disk_does_not_count_as_independent"])
        self.assertFalse(contract["backup_policy"]["plaintext_cloud_backup_allowed"])
        self.assertTrue(all(contract["restore_policy"].values()))
        self.assertTrue(all(contract["owner_approval_policy"].values()))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        self.assertIn("trading and finance content", contract["permanent_exclusions"])


if __name__ == "__main__":
    unittest.main()
