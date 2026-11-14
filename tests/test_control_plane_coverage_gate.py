import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import control_plane_coverage_gate

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/control-plane-coverage-contract.json"
GATE = ROOT / "scripts/control_plane_coverage_gate.py"


class ControlPlaneCoverageGateTests(unittest.TestCase):
    def test_meta_gate_verifies_workflow_and_all_queue_commands(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["queue_tasks_verified"], 42)
        self.assertEqual(report["queue_retries"], 0)
        self.assertEqual(report["workflow_action_pins"], 2)
        self.assertTrue(report["status_attestation_wiring_verified"])

    def test_meta_gate_blocks_unreviewed_and_ambiguous_queue_before_claiming_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for rel in ("config/control-plane-coverage-contract.json", "config/safe-improvement-queue.json", ".github/workflows/control-plane.yml"):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dest)
            queue_path = root / "config/safe-improvement-queue.json"
            original = queue_path.read_text()
            for content in (original.replace('"version": 1,', '"version": 1, "version": 1,'), original + ' '):
                with self.subTest(content=content[:50]):
                    queue_path.write_text(content)
                    output = io.StringIO()
                    with patch.object(control_plane_coverage_gate, 'ROOT', root), patch.object(control_plane_coverage_gate, 'CONTRACT_PATH', root / 'config/control-plane-coverage-contract.json'), contextlib.redirect_stdout(output):
                        result = control_plane_coverage_gate.main()
                    self.assertEqual(result, 1)
                    self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_meta_gate_requires_the_scoped_artifact_scan_step(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for rel in ("config/control-plane-coverage-contract.json", "config/safe-improvement-queue.json", ".github/workflows/control-plane.yml"):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dest)
            workflow = root / '.github/workflows/control-plane.yml'
            workflow.write_text(workflow.read_text().replace('name: Verify job-controlled artifact inputs', 'name: Removed scan'))
            output = io.StringIO()
            with patch.object(control_plane_coverage_gate, 'ROOT', root), patch.object(control_plane_coverage_gate, 'CONTRACT_PATH', root / 'config/control-plane-coverage-contract.json'), contextlib.redirect_stdout(output):
                result = control_plane_coverage_gate.main()
            self.assertEqual(result, 1)
            self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_meta_gate_rejects_upload_or_weakened_summary_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for rel in ('config/control-plane-coverage-contract.json', 'config/safe-improvement-queue.json', '.github/workflows/control-plane.yml'):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dest)
            workflow = root / '.github/workflows/control-plane.yml'
            contract = root / 'config/control-plane-coverage-contract.json'
            original_workflow, original_contract = workflow.read_text(), contract.read_text()
            for upload in (False, True):
                with self.subTest(upload=upload):
                    workflow.write_text(original_workflow + ('\n      - uses: actions/upload-artifact@' + 'a' * 40 + '\n' if upload else ''))
                    contract.write_text(original_contract if upload else original_contract.replace('"same_step_summary_readback_required": true', '"same_step_summary_readback_required": false'))
                    output = io.StringIO()
                    with patch.object(control_plane_coverage_gate, 'ROOT', root), patch.object(control_plane_coverage_gate, 'CONTRACT_PATH', contract), contextlib.redirect_stdout(output):
                        result = control_plane_coverage_gate.main()
                    self.assertEqual(result, 1)
                    report = json.loads(output.getvalue())
                    self.assertFalse(report['ok'])
                    self.assertIn('no-upload same-step attestation wiring drift', report['failures'])

    def test_contract_is_read_only_and_forbids_dangerous_command_classes(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))
        forbidden = " ".join(contract["forbidden_command_fragments"]).lower()
        for value in ("powershell", "executionpolicy", "sudo", "rm -rf", "git push", "youtube.upload", "empty_trash"):
            self.assertIn(value, forbidden)
        self.assertIn("control_plane_coverage", contract["queue"]["required_task_ids"])


if __name__ == "__main__":
    unittest.main()
