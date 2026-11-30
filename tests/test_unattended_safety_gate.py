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
    """The loyal agents review start to finish; evidence or no pass."""

    def test_review_passes_with_real_evidence(self):
        report = unattended_safety_gate.run_agent_review(ROOT)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["agents_total"], 12)
        self.assertEqual(report["agents_passed"], 12)
        self.assertEqual(report["not_wired_steps"], [])
        self.assertEqual(report["steps_total"], 10)
        self.assertEqual(report["steps_passed"], 10)
        self.assertEqual(report["state"], "ALL_STEPS_WIRED_AGENTS_PRESENT")
        self.assertIs(report["publish_authorized"], False)
        self.assertIs(report["delete_authorized"], False)
        self.assertIs(report["wipe_authorized"], False)
        self.assertIs(report["network_call_executed"], False)
        self.assertIs(report["upload_executed"], False)

    def test_review_survives_sparse_checkout(self):
        # CI checks out only an allowlisted subset: no gate scripts at all.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github/workflows").mkdir(parents=True)
            shutil.copy(ROOT / ".github/workflows/control-plane.yml",
                        root / ".github/workflows/control-plane.yml")
            (root / "autopilot").mkdir()
            shutil.copy(ROOT / "autopilot/agents.py", root / "autopilot/agents.py")
            report = unattended_safety_gate.run_agent_review(root)
            # Steps come from the workflow wiring, so they still count.
            self.assertEqual(report["steps_passed"], 10)
            self.assertEqual(report["not_wired_steps"], [])
            # Agents come from the module text, so they still count.
            self.assertEqual(report["agents_total"], 12)
            self.assertTrue(report["sparse_checkout_aware"])
            # Review still completes; the registry is reported as NOT verified
            # rather than silently assumed safe or wrongly failed.
            self.assertTrue(report["ok"], report["failures"])
            self.assertIs(report["rules_verified"], False)
            self.assertEqual(report["rules_status"], "NOT_VERIFIED_ABSENT_IN_THIS_CHECKOUT")

    def test_missing_workflow_wiring_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github/workflows").mkdir(parents=True)
            (root / ".github/workflows/control-plane.yml").write_text("name: empty\n", encoding="utf-8")
            (root / "autopilot").mkdir()
            shutil.copy(ROOT / "autopilot/agents.py", root / "autopilot/agents.py")
            report = unattended_safety_gate.run_agent_review(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["steps_passed"], 0)
            self.assertEqual(len(report["not_wired_steps"]), 10)

    def test_roster_text_cannot_impersonate_a_real_unambiguous_assignment(self):
        fake = 'AGENTS: tuple = (fixture_agent,)'
        cases = ('"""\n' + fake + '\n"""\n',
                 'def fixture_agent(): pass\nAGENTS: tuple = (fixture_agent, fixture_agent)\n',
                 fake + '\n',
                 'def fixture_agent(): pass\nAGENTS: tuple = (fixture_agent, unknown())\n',
                 'def fixture_agent(): pass\n' + fake + '\nAGENTS = ()\n',
                 'def fixture_agent(: pass\n' + fake)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'autopilot').mkdir()
            path = root / 'autopilot/agents.py'
            for source in cases:
                with self.subTest(source=source):
                    path.write_text(source)
                    names, error = unattended_safety_gate._load_runtime_agents(root)
                    self.assertEqual(names, set())
                    self.assertTrue(error)
            path.write_text('def fixture_agent(): pass\n' + fake + '\n')
            self.assertEqual(unattended_safety_gate._load_runtime_agents(root), ({'fixture_agent'}, ''))

    def test_runtime_roster_refuses_linked_or_oversized_sources(self):
        import os
        source = 'def fixture_agent(): pass\nAGENTS: tuple = (fixture_agent,)\n'
        for mode in ('file_symlink', 'directory_symlink', 'hardlink', 'oversized'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                outside = root / 'fixture'; outside.mkdir()
                target = outside / 'agents.py'; target.write_text(source)
                parent = root / 'autopilot'
                if mode == 'directory_symlink':
                    parent.symlink_to(outside, target_is_directory=True)
                else:
                    parent.mkdir()
                    path = parent / 'agents.py'
                    if mode == 'file_symlink':
                        path.symlink_to(target)
                    elif mode == 'hardlink':
                        os.link(target, path)
                    else:
                        path.write_text(source + '#' * unattended_safety_gate.ci_artifact_secret_gate.MAX_FILE)
                names, error = unattended_safety_gate._load_runtime_agents(root)
                self.assertEqual(names, set())
                self.assertTrue(error)
                self.assertEqual(target.read_text(), source)

    def test_absent_agent_module_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github/workflows").mkdir(parents=True)
            shutil.copy(ROOT / ".github/workflows/control-plane.yml",
                        root / ".github/workflows/control-plane.yml")
            report = unattended_safety_gate.run_agent_review(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["agents_total"], 0)
            self.assertIn("runtime_agent_module_absent", report["failures"])

    def test_weakening_an_agent_rule_fails_closed(self):
        registry_source = ROOT / "config/agent-registry.json"
        if not registry_source.is_file():
            self.skipTest("registry absent in this sparse checkout")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "autopilot", root / "autopilot")
            (root / "config").mkdir()
            shutil.copy(registry_source, root / "config/agent-registry.json")
            (root / ".github/workflows").mkdir(parents=True)
            shutil.copy(ROOT / ".github/workflows/control-plane.yml",
                        root / ".github/workflows/control-plane.yml")
            registry_path = root / "config/agent-registry.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["rules"]["agent_publish_permission"] = True
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            report = unattended_safety_gate.run_agent_review(root)
            self.assertFalse(report["ok"])
            self.assertIn("agent_rule_weakened:agent_publish_permission", report["failures"])

    def test_summary_is_scanner_safe(self):
        report = unattended_safety_gate.run_agent_review(ROOT)
        line = unattended_safety_gate.format_agent_review_line(report)
        self.assertIn("OWNER_ABSENT_AGENT_REVIEW_OK", line)
        self.assertIn("agents=12/12", line)
        self.assertIn("publish_authorized=false", line)
        self.assertNotRegex(line, r"[0-9a-fA-F]{16,}")

    def test_contract_records_owner_absent_review_and_keeps_publish_locked(self):
        self.assertTrue(CONTRACT.is_file(), "contract absent in this sparse checkout")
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
