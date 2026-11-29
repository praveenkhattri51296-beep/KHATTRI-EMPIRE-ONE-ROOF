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
        # This validator is the full main/legacy lane, not the separate
        # shallow, non-protected scoped PR job.
        workflow = (ROOT / '.github/workflows/control-plane.yml').read_text().split('\n  scoped_pr:\n', 1)[0]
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
                # Every direct validation command must suppress both stdout and
                # stderr: any gate may inspect owner-authorized private material.
                self.assertEqual(args[-3:], ['>', '/dev/null', '2>&1'])
                args = args[:-3]
                if args[0] == 'scripts/run_bounded_tests.py':
                    self.assertEqual(args[1:], ['--log', '$test_log'])
                    from scripts.run_bounded_tests import TEST_ARGS
                    args = list(TEST_ARGS)  # CI bounds its log; local runner bounds and hashes output.
                elif args[0] == 'scripts/status_proof_manifest.py':
                    self.assertEqual(args[1:], ['--output', '${RUNNER_TEMP}/status-proof-manifest.json'])
                    args = [args[0], '--verify']  # do not write a CI artifact locally
                elif args[0] == 'scripts/ci_artifact_secret_gate.py':
                    self.assertEqual(args, ['scripts/ci_artifact_secret_gate.py'])
                    continue  # CI-only staging and job summary; tested independently
                expected.append(args)
        actual = [args for _, args in validate_project.STEPS]
        self.assertEqual(actual, expected)
        self.assertEqual(len({name for name, _ in validate_project.STEPS}), len(validate_project.STEPS))

    @patch("scripts.owner_validation_authorization.runtime_authorized", return_value=False)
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

    def test_uninspectable_stop_blocks_validator_before_authorization_or_spawn(self):
        with patch.object(Path, 'lstat', side_effect=PermissionError('private-fixture')), \
                patch('scripts.owner_validation_authorization.runtime_authorized', return_value=False) as authorize, \
                patch.object(validate_project.subprocess, 'Popen', side_effect=AssertionError('must not spawn')) as spawn, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(validate_project.main(), 1)
        self.assertEqual(json.loads(output.getvalue())['failure'], 'CONTROL_PLANE_STOP')
        authorize.assert_not_called()
        spawn.assert_not_called()

    def test_command_stop_boundaries_refuse_and_withdraw_success(self):
        with patch.object(validate_project, 'stop_requested', return_value=(True, 'fixture'), create=True), \
                patch.object(validate_project.subprocess, 'Popen', side_effect=AssertionError('must not spawn')) as spawn:
            result = validate_project.run_command(['unused'], ROOT, {}, 1)
        self.assertEqual(result, {'exit_code': None, 'error': 'STOP active'})
        spawn.assert_not_called()
        from scripts import run_bounded_tests as runner
        stopped = []
        cleanup = runner._cleanup_process
        def finish(process):
            result = cleanup(process)
            stopped.append(True)
            return result
        with patch.object(validate_project, 'stop_requested', side_effect=lambda *_: (bool(stopped), 'fixture')), \
             patch.object(runner, '_cleanup_process', side_effect=finish):
            result = validate_project.run_command([sys.executable, '-c', 'pass'], ROOT, {}, 2)
        self.assertEqual(result, {'exit_code': None, 'error': 'STOP active'})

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

    def test_invalid_deadlines_refuse_before_spawn(self):
        for timeout in (True, False, None, '2', 0, -1, float('nan'), float('inf'), 241, 10**1000):
            with self.subTest(timeout=str(timeout)[:30]), \
                 patch.object(validate_project.subprocess, 'Popen') as spawn:
                result = validate_project.run_command(['unused'], ROOT, {}, timeout)
                self.assertEqual(result, {'exit_code': None, 'error': 'invalid resource limit'})
                spawn.assert_not_called()

    def test_command_stdin_is_closed_for_unattended_validation(self):
        original = validate_project.subprocess.Popen
        with patch.object(validate_project.subprocess, 'Popen', wraps=original) as spawn:
            result = validate_project.run_command(
                [sys.executable, '-c', 'import sys; assert sys.stdin.read() == ""'], ROOT, {}, 2)
        self.assertEqual(result['exit_code'], 0)
        self.assertEqual(spawn.call_args.kwargs.get('stdin'), subprocess.DEVNULL)

    def test_bound_validation_prefixes_python_and_checks_every_step(self):
        from scripts import owner_validation_authorization as owner_review
        calls = []
        environments = []
        def execute(command, cwd, env, timeout):
            calls.append(command)
            environments.append(env)
            return {"exit_code": 0}
        with patch.object(owner_review, "runtime_authorized", return_value=True), \
             patch.object(validate_project, "run_command", side_effect=execute), \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0", "GH_TOKEN": "fixture-token"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 0)
        self.assertEqual(len(calls), 69)
        self.assertTrue(all(command[0] == sys.executable for command in calls))
        self.assertTrue(all(env["GIT_ALLOW_PROTOCOL"] == "" and env["GIT_NO_LAZY_FETCH"] == "1"
                            and "GIT_INDEX_FILE" not in env for env in environments))
        self.assertEqual([i for i, env in enumerate(environments) if "GH_TOKEN" in env],
                         [next(i for i, (name, _) in enumerate(validate_project.STEPS) if name == 'safe_improvement_runner')])

    def test_stop_during_final_authorization_withdraws_success(self):
        from scripts import owner_validation_authorization as owner_review
        stopped = False
        def authorize(root, *, require_clean):
            nonlocal stopped
            if not require_clean:
                stopped = True
            return True
        with patch.object(owner_review, 'runtime_authorized', side_effect=authorize), \
             patch.object(validate_project, 'STEPS', [('fixture', ['fixture.py'])]), \
             patch.object(validate_project, 'run_command', return_value={'exit_code': 0}), \
             patch.object(validate_project, 'stop_requested', side_effect=lambda root: (stopped, None)), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(validate_project.main(), 1)
        report = json.loads(output.getvalue())
        self.assertFalse(report['ok'])
        self.assertEqual(report['failure'], 'CONTROL_PLANE_STOP')

    def test_authorization_change_after_checks_invalidates_success(self):
        from scripts import owner_validation_authorization as owner_review
        output = io.StringIO()
        with patch.object(owner_review, "runtime_authorized", side_effect=[True, False]), \
             patch.object(validate_project, "run_command", return_value={"exit_code": 0}), \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             contextlib.redirect_stdout(output):
            self.assertEqual(validate_project.main(), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["checks_passed"], 69)
        self.assertEqual(report["failure"], "OWNER_AUTHORIZATION_OR_CHECKOUT_CHANGED")
        self.assertFalse(report["ok"])
        self.assertFalse(report["checkout_authorized"])

    def test_bound_validation_stops_at_first_failed_step(self):
        from scripts import owner_validation_authorization as owner_review
        with patch.object(owner_review, "runtime_authorized", return_value=True), \
             patch.object(validate_project, "run_command", return_value={"exit_code": 1}) as execute, \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 1)
        execute.assert_called_once()

    def test_stop_file_between_checks_prevents_later_commands(self):
        from scripts import owner_validation_authorization as owner_review
        output = io.StringIO()
        with patch.object(owner_review, "runtime_authorized", return_value=True), \
             patch.object(validate_project, "stop_requested", side_effect=[(False, None), (False, None), (True, 'fixture')]), \
             patch.object(validate_project, "run_command", return_value={"exit_code": 0}) as execute, \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             contextlib.redirect_stdout(output):
            self.assertEqual(validate_project.main(), 1)
        execute.assert_called_once()
        self.assertEqual(json.loads(output.getvalue())["failure"], "CONTROL_PLANE_STOP")

    def test_bound_validation_stop_switch_blocks_before_verification(self):
        from scripts import owner_validation_authorization as owner_review
        with patch.object(owner_review, "runtime_authorized") as verify, \
             patch.object(validate_project, "run_command") as execute, \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "1"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 1)
        verify.assert_not_called()
        execute.assert_not_called()

    def test_authorized_validation_requests_a_clean_exact_checkout(self):
        from scripts import owner_validation_authorization as owner_review
        with patch.object(owner_review, "runtime_authorized", return_value=False) as verify, \
             patch.object(validate_project, "run_command") as execute, \
             patch.object(validate_project.ROOT.__class__, "exists", return_value=False), \
             patch.dict(validate_project.os.environ, {"CONTROL_PLANE_STOP": "0"}), \
             patch("builtins.print"):
            self.assertEqual(validate_project.main(), 1)
        verify.assert_called_once_with(validate_project.ROOT, require_clean=True)
        execute.assert_not_called()



if __name__ == '__main__':
    unittest.main()
