import contextlib
import io
import json
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import validate_project

ROOT = Path(__file__).resolve().parents[1]


class ProjectValidationTests(unittest.TestCase):
    def test_local_steps_cover_workflow_python_commands_in_order(self):
        workflow = (ROOT / '.github/workflows/control-plane.yml').read_text()
        expected = []
        for line in workflow.splitlines():
            match = re.match(r'^\s*(?:run:\s*)?python\s+(.+)$', line)
            if match:
                args = shlex.split(match.group(1))
                if args[:2] == ['-m', 'pip']:
                    self.assertIn('--require-hashes', args)
                    self.assertIn('--target', args)
                    self.assertIn('config/ci-secret-scan-requirements.txt', args)
                    continue  # CI-only scanner installation
                if args[0] in {
                    'scripts/hygiene_gate.py', 'scripts/rights_clearance_gate.py',
                    'scripts/ep01_active_preflight.py', 'scripts/design_brief_preflight.py',
                    'scripts/creative_lineage_preflight.py', 'scripts/ep01_stage3_preflight.py',
                    'scripts/disaster_recovery_gate.py', 'scripts/status_proof_manifest.py', 'main.py',
                }:
                    self.assertEqual(args[-2:], ['>', '/dev/null'])
                    args = args[:-2]  # prevent known candidate-bearing reports entering raw logs
                if args[0] == 'scripts/run_bounded_tests.py':
                    self.assertEqual(args[1:], ['--log', '$test_log'])
                    from scripts.run_bounded_tests import TEST_ARGS
                    args = list(TEST_ARGS)  # CI bounds its log; local runner bounds and hashes output.
                elif args[0] == 'scripts/status_proof_manifest.py':
                    self.assertEqual(args[1:], ['--output', '${RUNNER_TEMP}/status-proof-manifest.json'])
                    args = [args[0], '--verify']  # do not write a CI artifact locally
                elif args[0] == 'scripts/ci_artifact_secret_gate.py':
                    self.assertEqual(args, ['scripts/ci_artifact_secret_gate.py', '>', '/dev/null', '2>&1'])
                    continue  # CI-only staging and job summary; tested independently
                expected.append(args)
        actual = [args for _, args in validate_project.STEPS]
        self.assertEqual(actual, expected)
        self.assertEqual(len({name for name, _ in validate_project.STEPS}), len(validate_project.STEPS))

    @patch("scripts.exact_head_control_review.verify_owner_binding", return_value={"status": "UNBOUND", "checkout_authorized": False})
    def test_unproven_checkout_blocks_before_any_process(self, _unbound):
        output = io.StringIO()
        with patch.dict(validate_project.os.environ, {'CONTROL_PLANE_STOP': '0'}), \
             patch.object(validate_project.subprocess, 'run') as git, \
             patch.object(validate_project, 'run_command') as run, \
             contextlib.redirect_stdout(output):
            result = validate_project.main()
        self.assertEqual(result, 1)
        git.assert_not_called()
        run.assert_not_called()
        report = json.loads(output.getvalue())
        self.assertFalse(report['ok'])
        self.assertEqual(report['failure'], 'EXACT_HEAD_CHECKOUT_NOT_AUTHORIZED')
        self.assertEqual(report['checks_configured'], 69)
        self.assertEqual(report['checks_completed'], 0)
        self.assertFalse(report['checkout_authorized'])
        self.assertFalse(report['historical_areas_inspected'])
        self.assertFalse(report['protected_blob_contents_read'])
        self.assertEqual(report['platform_managed_logs'], 'NOT_VERIFIED_PLATFORM_MANAGED')


    def test_kill_switch_blocks_before_any_process(self):
        with patch.dict(validate_project.os.environ, {'CONTROL_PLANE_STOP': 'YES'}), \
             patch.object(validate_project.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(validate_project.main(), 1)
        run.assert_not_called()

    def test_failure_diagnostics_do_not_disclose_command_output(self):
        result = validate_project.run_command([sys.executable, '-c', "import sys; print('private output'); sys.exit(2)"], ROOT, {}, 2)
        self.assertEqual(result['exit_code'], 2)
        self.assertEqual(result['output_bytes'], len(b'private output\n'))
        self.assertNotIn('private output', json.dumps(result))
        self.assertEqual(len(result['output_sha256']), 64)

    def test_output_and_time_limits_stop_commands_without_leaking(self):
        with patch.object(validate_project, 'MAX_OUTPUT_BYTES', 100):
            result = validate_project.run_command([sys.executable, '-c', "print('secret' * 100)"], ROOT, {}, 3)
        self.assertEqual(result, {'exit_code': None, 'error': 'output budget exceeded'})
        result = validate_project.run_command([sys.executable, '-c', 'import time; time.sleep(2)'], ROOT, {}, 0.1)
        self.assertEqual(result, {'exit_code': None, 'error': 'timeout'})

    def test_bound_validation_prefixes_python_and_checks_every_step(self):
        from scripts import exact_head_control_review as owner_review
        calls = []
        environments = []
        def execute(command, cwd, env, timeout):
            calls.append(command)
            environments.append(env)
            return {"exit_code": 0}
        with patch.object(owner_review, "verify_owner_binding", return_value={"status": "BOUND", "checkout_authorized": True}), \
             patch.object(owner_review, "protected_zip_hidden", return_value=True), \
             patch.object(validate_project, "run_command", side_effect=execute), \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 0)
        self.assertEqual(len(calls), 69)
        self.assertTrue(all(command[0] == sys.executable for command in calls))
        self.assertTrue(all(env["GIT_ALLOW_PROTOCOL"] == "" and env["GIT_NO_LAZY_FETCH"] == "1"
                            and "GIT_INDEX_FILE" not in env for env in environments))

    def test_bound_validation_stops_at_first_failed_step(self):
        from scripts import exact_head_control_review as owner_review
        with patch.object(owner_review, "verify_owner_binding", return_value={"status": "BOUND", "checkout_authorized": True}), \
             patch.object(owner_review, "protected_zip_hidden", return_value=True), \
             patch.object(validate_project, "run_command", return_value={"exit_code": 1}) as execute, \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 1)
        execute.assert_called_once()

    def test_bound_validation_stop_switch_blocks_before_verification(self):
        from scripts import exact_head_control_review as owner_review
        with patch.object(owner_review, "verify_owner_binding") as verify, \
             patch.object(validate_project, "run_command") as execute, \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "1"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 1)
        verify.assert_not_called()
        execute.assert_not_called()

    def test_bound_validation_requires_protected_archive_isolation(self):
        from scripts import exact_head_control_review as owner_review
        with patch.object(owner_review, "verify_owner_binding", return_value={"status": "BOUND", "checkout_authorized": True}), \
             patch.object(owner_review, "protected_zip_hidden", return_value=False), \
             patch.object(validate_project, "run_command") as execute, \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 1)
        execute.assert_not_called()



if __name__ == '__main__':
    unittest.main()
