import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import unattended_safety_gate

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
        self.assertTrue(report["status_attestation_wiring_verified"])
        self.assertFalse(report["artifact_upload_enabled"])
        self.assertEqual(report["artifact_status"], "ARTIFACT_NOT_UPLOADED_QUOTA_EXHAUSTED")
        self.assertEqual(report["quota_resolution"], "NOT_VERIFIED")
        self.assertIsNone(report["artifact_retention_days"])
        self.assertEqual(report["future_maximum_artifact_retention_days"], 7)
        self.assertEqual(report["future_maximum_artifact_total_bytes"], 12000000)

    def test_unattended_gate_blocks_upload_and_future_policy_weakening(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for rel in ('config/unattended-safety-contract.json', '.github/workflows/control-plane.yml'):
                dest = root / rel; dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dest)
            contract = root / 'config/unattended-safety-contract.json'
            workflow = root / '.github/workflows/control-plane.yml'
            original_contract, original_workflow = contract.read_text(), workflow.read_text()
            for mode in ('upload', 'size', 'deletion', 'duplicate'):
                with self.subTest(mode=mode):
                    workflow.write_text(original_workflow + ('\n      - uses: actions/upload-artifact@' + 'a' * 40 + '\n' if mode == 'upload' else ''))
                    text = original_contract
                    if mode == 'size': text = text.replace('"future_maximum_artifact_total_bytes": 12000000', '"future_maximum_artifact_total_bytes": 12000001')
                    if mode == 'deletion': text = text.replace('"existing_artifact_deletion_authorized": false', '"existing_artifact_deletion_authorized": true')
                    if mode == 'duplicate': text = text.replace('"artifact_upload_enabled": false,', '"artifact_upload_enabled": true, "artifact_upload_enabled": false,')
                    contract.write_text(text)
                    out = io.StringIO()
                    with patch.object(unattended_safety_gate, 'ROOT', root), patch.object(unattended_safety_gate, 'CONTRACT', contract), contextlib.redirect_stdout(out):
                        result = unattended_safety_gate.main()
                    self.assertEqual(result, 1)
                    report = json.loads(out.getvalue())
                    self.assertFalse(report['ok'])
                    expected = 'no-upload attestation wiring drift' if mode == 'upload' else 'no-upload and future retention/size policy drift'
                    self.assertIn(expected, report['failures'])

    def test_contract_fail_closes_every_unattended_boundary(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        forbidden = " ".join(contract["forbidden_workflow_fragments"]).casefold()
        for fragment in ("contents: write", "${{ secrets.", "git push", "youtube.upload", "rm -rf", "sudo "):
            self.assertIn(fragment.casefold(), forbidden)


if __name__ == "__main__":
    unittest.main()
