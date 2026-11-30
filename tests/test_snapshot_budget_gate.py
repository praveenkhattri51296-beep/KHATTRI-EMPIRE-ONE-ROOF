import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.snapshot_budget_gate import evaluate
from scripts import snapshot_budget_gate as gate


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


class SnapshotBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.email', 'test@example.invalid')
        git(self.root, 'config', 'user.name', 'Test')
        (self.root / '.gitignore').write_text('ignored.bin\n')
        (self.root / 'tracked').write_text('base')
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', 'base')
        self.base = git(self.root, 'rev-parse', 'HEAD').stdout.decode().strip()

    def test_git_probes_are_bounded_filtered_and_have_explicit_input(self):
        (self.root / 'untracked.txt').write_bytes(b'synthetic')
        original = gate.subprocess.run
        with patch.dict(os.environ, {'GITHUB_TOKEN': 'private-fixture', 'GIT_ALLOW_PROTOCOL': 'https'}), \
             patch.object(gate.subprocess, 'run', wraps=original) as run:
            report, failures = evaluate(self.root, self.base)
        self.assertFalse(failures)
        self.assertFalse(report['paths_disclosed'])
        self.assertTrue(any('check-ignore' in call.args[0] for call in run.call_args_list))
        for call in run.call_args_list:
            kwargs = call.kwargs
            self.assertEqual(kwargs['timeout'], 2)
            self.assertNotIn('GITHUB_TOKEN', kwargs['env'])
            self.assertEqual(kwargs['env']['GIT_ALLOW_PROTOCOL'], '')
            self.assertEqual(kwargs['env']['GIT_NO_LAZY_FETCH'], '1')
            if 'check-ignore' in call.args[0]:
                self.assertIsInstance(kwargs['input'], bytes)
                self.assertNotIn('stdin', kwargs)
            else:
                self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)

    def test_base_cannot_inject_git_output_option_or_create_files(self):
        output = self.root / 'unexpected-diff-output'
        (self.root / 'tracked').write_text('changed')
        report, failures = evaluate(self.root, '--output=' + str(output))
        self.assertFalse(output.exists(), 'metadata-only estimator created a Git output file')
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        self.assertIsNone(report['estimated_bytes'])
        self.assertNotIn(str(output), str(report))

    def test_invalid_base_types_and_option_prefixes_never_launch_git(self):
        for base in (True, 1, [], '', '--stat', '-R', 'HEAD\x00'):
            with self.subTest(kind=type(base).__name__), patch.object(gate, 'git') as probe:
                report, failures = evaluate(self.root, base)
                self.assertTrue(failures)
                self.assertFalse(report['ok'])
                probe.assert_not_called()

    def test_symbolic_commit_base_remains_supported(self):
        (self.root / 'tracked').write_text('changed')
        report, failures = evaluate(self.root, 'HEAD')
        self.assertFalse(failures)
        self.assertEqual(report['estimated_bytes'], 7)

    def test_timeout_does_not_leak_probe_details_or_claim_available_budget(self):
        before = (self.root / 'tracked').read_bytes()
        with patch.object(gate.subprocess, 'run', side_effect=subprocess.TimeoutExpired('private-command', 2, output=b'private-output')):
            report, failures = evaluate(self.root, self.base)
        self.assertTrue(failures)
        self.assertIsNone(report['estimated_files'])
        self.assertIsNone(report['estimated_bytes'])
        self.assertFalse(report['automatic_deletion_performed'])
        self.assertNotIn('private-', str(report))
        self.assertEqual((self.root / 'tracked').read_bytes(), before)

    def test_cumulative_changes_and_ignored_files_count_without_deletion(self):
        (self.root / 'tracked').write_text('changed')
        git(self.root, 'add', 'tracked'); git(self.root, 'commit', '-qm', 'change')
        (self.root / 'ignored.bin').write_bytes(b'x' * 20)
        (self.root / 'node_modules').mkdir(); (self.root / 'node_modules/big').write_bytes(b'x' * 100)
        with patch('scripts.snapshot_budget_gate.MAX_BYTES', 25):
            report, failures = evaluate(self.root, self.base)
        self.assertEqual(report['estimated_files'], 2)
        self.assertEqual(report['estimated_bytes'], 27)
        self.assertTrue(failures)
        self.assertTrue((self.root / 'ignored.bin').exists())
        self.assertFalse(report['paths_disclosed'])

    def test_preflight_reports_scoped_residue_without_exposing_paths(self):
        (self.root / 'ignored.bin').write_bytes(b'x' * 20)
        (self.root / 'new.zip').write_bytes(b'z' * 8)
        (self.root / 'google_drive').mkdir(); (self.root / 'google_drive' / 'download.zip').write_bytes(b'd' * 7)
        (self.root / '__pycache__').mkdir(); (self.root / '__pycache__' / 'x.pyc').write_bytes(b'cache')
        report, failures = evaluate(self.root, self.base)
        self.assertFalse(failures); self.assertEqual(report['tracked_files_present'], 2)
        self.assertEqual(report['ignored_snapshot_files'], 1); self.assertEqual(report['ignored_snapshot_bytes'], 20)
        self.assertEqual(report['untracked_nonignored_files'], 2); self.assertEqual(report['untracked_nonignored_bytes'], 15)
        self.assertEqual(report['candidate_archives'], 2); self.assertEqual(report['candidate_archive_bytes'], 15)
        self.assertEqual(report['drive_staging_files'], 1); self.assertEqual(report['drive_staging_bytes'], 7)
        self.assertEqual(report['excluded_cache_or_build_directories'], 1); self.assertFalse(report['clean_nonignored_worktree'])
        self.assertFalse(report['paths_disclosed']); self.assertTrue((self.root / '__pycache__' / 'x.pyc').exists())
        self.assertNotIn('download.zip', str(report))

    def test_artifact_reservation_fails_before_artifact_exists(self):
        artifact = self.root / 'future.zip'
        with patch('scripts.snapshot_budget_gate.MAX_BYTES', 10), patch('scripts.snapshot_budget_gate.MAX_FILE_BYTES', 8):
            report, failures = evaluate(self.root, self.base, reserve_bytes=11, reserve_files=1)
            self.assertIn('snapshot budget exceeded', failures)
            self.assertIn('reserved artifact exceeds single-file budget', failures)
            self.assertFalse(artifact.exists())
            report, failures = evaluate(self.root, self.base, reserve_bytes=8, reserve_files=1)
            self.assertFalse(failures)
            report, failures = evaluate(self.root, self.base, reserve_bytes=8, reserve_files=0)
            self.assertIn('invalid artifact reservation', failures)
            report, failures = evaluate(self.root, self.base, reserve_bytes=8, reserve_files=2, reserve_largest_file_bytes=9)
            self.assertIn('invalid artifact reservation', failures)
            self.assertFalse(artifact.exists())

    def test_reservation_file_count_and_nonnegative_integer_validation(self):
        with patch('scripts.snapshot_budget_gate.MAX_FILES', 1):
            self.assertIn('snapshot budget exceeded', evaluate(self.root, self.base, reserve_bytes=2, reserve_files=2)[1])
        for args in ({'reserve_bytes': -1}, {'reserve_files': True}, {'reserve_bytes': True, 'reserve_files': 1}):
            with self.subTest(args=args):
                self.assertIn('invalid artifact reservation', evaluate(self.root, self.base, **args)[1])

    def test_staged_unstaged_deletion_and_bad_base(self):
        (self.root / 'new').write_text('one'); git(self.root, 'add', 'new')
        (self.root / 'tracked').unlink()
        report, failures = evaluate(self.root, self.base)
        self.assertFalse(failures)
        self.assertEqual(report['estimated_files'], 1)
        self.assertEqual(report['estimated_bytes'], 3)
        self.assertTrue(evaluate(self.root, 'no-such-base')[1])

    def test_symlink_not_followed_and_file_count_enforced(self):
        (self.root / 'link').symlink_to('/tmp', target_is_directory=True)
        (self.root / 'one').write_text('x')
        with patch('scripts.snapshot_budget_gate.MAX_FILES', 1):
            report, failures = evaluate(self.root, self.base)
        self.assertEqual(report['estimated_files'], 2)
        self.assertTrue(failures)

    def test_bounded_reports_and_single_files_fail_without_deletion(self):
        reports = self.root / 'reports'
        reports.mkdir()
        item = reports / 'generated.json'
        item.write_bytes(b'123456')
        with patch('scripts.snapshot_budget_gate.MAX_REPORT_BYTES', 5):
            report, failures = evaluate(self.root, self.base)
        self.assertIn('generated file or report budget exceeded', failures)
        self.assertEqual(report['report_files'], 1)
        self.assertTrue(item.exists())
        with patch('scripts.snapshot_budget_gate.MAX_FILE_BYTES', 5):
            self.assertTrue(evaluate(self.root, self.base)[1])

    def test_report_count_and_total_limits(self):
        reports = self.root / 'reports'; reports.mkdir()
        (reports / 'one.json').write_text('123')
        (reports / 'two.json').write_text('456')
        with patch('scripts.snapshot_budget_gate.MAX_REPORT_FILES', 1):
            self.assertTrue(evaluate(self.root, self.base)[1])
        with patch('scripts.snapshot_budget_gate.MAX_REPORT_TOTAL_BYTES', 5):
            self.assertTrue(evaluate(self.root, self.base)[1])

    @patch('scripts.safe_improvement_runner._checkout_authorized', lambda: True)
    def test_queue_checks_budget_before_starting_tasks(self):
        from scripts import safe_improvement_runner
        import sys
        with patch.object(safe_improvement_runner, 'snapshot_evaluate', return_value=({'ok': False}, ['over budget'])), \
             patch.object(sys, 'argv', ['runner']), \
             patch.object(safe_improvement_runner.subprocess, 'run') as run:
            self.assertEqual(safe_improvement_runner.main(), 1)
            run.assert_not_called()

    def test_workflow_runs_budget_gate(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/control-plane.yml').read_text()
        self.assertIn('scripts/snapshot_budget_gate.py', workflow)
        self.assertIn('github.event.pull_request.base.sha', workflow)

    @patch("scripts.owner_validation_authorization.runtime_authorized", return_value=False)
    def test_queue_blocks_before_config_and_tasks_without_checkout_authorization(self, _unbound):
        from scripts import safe_improvement_runner
        with patch.object(safe_improvement_runner, 'load_queue') as load, \
             patch.object(safe_improvement_runner.subprocess, 'run') as process, \
             patch.object(safe_improvement_runner, 'snapshot_evaluate') as budget, \
             patch('builtins.print') as report:
            self.assertEqual(safe_improvement_runner.main(), 1)
        load.assert_not_called()
        budget.assert_not_called()
        process.assert_not_called()
        report.assert_called_once()
        message = report.call_args.args[0]
        self.assertIn('EXACT_HEAD_CHECKOUT_NOT_AUTHORIZED', message)
        self.assertIn('NOT_VERIFIED_PLATFORM_MANAGED', message)

    def test_queue_task_environment_drops_unapproved_values(self):
        from scripts import safe_improvement_runner
        injected = {"ARENA_SYNTHETIC_PRIVATE_VALUE": "fixture-only", "GIT_INDEX_FILE": "fixture-index",
                    "GIT_ALLOW_PROTOCOL": "https", "GIT_NO_LAZY_FETCH": "0"}
        with patch.dict(os.environ, injected):
            env = safe_improvement_runner._task_environment()
        self.assertNotIn("ARENA_SYNTHETIC_PRIVATE_VALUE", env)
        self.assertNotIn("GIT_INDEX_FILE", env)
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)



if __name__ == '__main__':
    unittest.main()
