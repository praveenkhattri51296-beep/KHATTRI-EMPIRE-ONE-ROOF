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

class OwnerAbsentAgentReviewTests(unittest.TestCase):
    """The 34 legal-loyal agents review start to finish; evidence or no pass."""

    def test_all_34_agents_and_every_step_are_reviewed(self):
        report = unattended_safety_gate.run_agent_review(ROOT)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["agents_total"], 34)
        self.assertEqual(report["agents_passed"], 34)
        self.assertEqual(report["agent_failures"], [])
        self.assertEqual(report["not_reviewed_steps"], [])
        self.assertEqual(report["state"], "ALL_AGENTS_AND_STEPS_REVIEWED")
        self.assertIs(report["publish_authorized"], False)
        self.assertIs(report["delete_authorized"], False)
        self.assertIs(report["wipe_authorized"], False)
        self.assertIs(report["network_call_executed"], False)
        self.assertIs(report["upload_executed"], False)

    def test_summary_is_scanner_safe(self):
        report = unattended_safety_gate.run_agent_review(ROOT)
        line = unattended_safety_gate.format_agent_review_line(report)
        self.assertIn("OWNER_ABSENT_AGENT_REVIEW_OK", line)
        self.assertIn("agents=34/34", line)
        self.assertIn("publish_authorized=false", line)
        self.assertNotRegex(line, r"[0-9a-fA-F]{16,}")

    def test_missing_gate_evidence_is_not_a_pass(self):
        # A step with no implementation must report NOT_REVIEWED and fail closed.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "config", root / "config")
            (root / "toonbaazi").mkdir()
            shutil.copy(ROOT / "toonbaazi/creative-agents.json", root / "toonbaazi/creative-agents.json")
            # No scripts/ at all: nothing may be reported as reviewed.
            report = unattended_safety_gate.run_agent_review(root)
            self.assertIs(report["ok"], False)
            self.assertEqual(report["steps_passed"], 0)
            self.assertEqual(report["not_reviewed_steps"], [s[0] for s in unattended_safety_gate.REVIEW_STEPS])
            self.assertEqual(report["state"], "REVIEW_INCOMPLETE")

    def test_weakening_an_agent_rule_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for item in ("config", "scripts", "toonbaazi", "autopilot"):
                if (ROOT / item).exists():
                    shutil.copytree(ROOT / item, root / item)
            registry_path = root / "config/agent-registry.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["rules"]["agent_publish_permission"] = True
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            report = unattended_safety_gate.run_agent_review(root)
            self.assertIs(report["ok"], False)
            self.assertIn("agent_rule_weakened:agent_publish_permission", report["failures"])

    def test_contract_records_owner_absent_review_and_keeps_publish_locked(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        policy = contract["owner_absent_review_policy"]
        self.assertEqual(policy["agents_total"], 34)
        self.assertEqual(policy["agents_runtime"] + policy["agents_creative"], 34)
        self.assertIs(policy["review_is_required"], True)
        self.assertIs(policy["evidence_required"], True)
        self.assertIs(policy["missing_evidence_is_not_a_pass"], True)
        self.assertIs(policy["agents_may_self_approve"], False)
        self.assertIs(policy["agents_may_publish_directly"], False)
        self.assertIs(policy["agents_may_delete_or_wipe"], False)
        self.assertEqual(policy["final_publish_lock"], "owner_signed_authority")
        for boundary, value in contract["boundaries"].items():
            self.assertIs(value, False, boundary)



if __name__ == "__main__":
    unittest.main()
