import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import run_bounded_tests as runner


class BoundedTestsRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.log = self.root / 'unit-tests.log'

    def test_reviewed_suite_arguments_match_local_validation(self):
        self.assertEqual(runner.TEST_ARGS, ('-m', 'unittest', 'discover', '-s', 'tests', '-v'))

    def test_success_and_failure_log_without_leaking_to_result(self):
        result = runner.run([sys.executable, '-c', "import sys; print('private test output'); sys.exit(3)"], self.log, timeout=2)
        self.assertEqual(result['exit_code'], 3); self.assertIsNone(result['error'])
        self.assertNotIn('private test output', str(result)); self.assertEqual(self.log.read_bytes(), b'private test output\n')
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)

    def test_output_and_time_budgets_block_and_are_bounded(self):
        result = runner.run([sys.executable, '-c', "print('x' * 10000)"], self.log, timeout=3, max_bytes=100)
        self.assertEqual(result['error'], 'output budget exceeded'); self.assertIsNone(result['exit_code'])
        self.assertLessEqual(self.log.stat().st_size, 100)
        second = self.root / 'timeout.log'
        result = runner.run([sys.executable, '-c', 'import time; time.sleep(2)'], second, timeout=0.1, max_bytes=100)
        self.assertEqual(result['error'], 'timeout'); self.assertLessEqual(second.stat().st_size, 100)

    def test_existing_symlink_and_workspace_log_are_never_overwritten(self):
        owner = self.root / 'owner'; owner.write_bytes(b'owner evidence')
        self.log.symlink_to(owner)
        result = runner.run([sys.executable, '-c', 'print(1)'], self.log, timeout=2)
        self.assertIsNotNone(result['error']); self.assertEqual(owner.read_bytes(), b'owner evidence')
        self.log.unlink(); self.log.write_bytes(b'keep')
        result = runner.run([sys.executable, '-c', 'print(1)'], self.log, timeout=2)
        self.assertIsNotNone(result['error']); self.assertEqual(self.log.read_bytes(), b'keep')
        result = runner.run([sys.executable, '-c', 'print(1)'], runner.ROOT / 'must-not-create.log', timeout=2)
        self.assertIsNotNone(result['error']); self.assertFalse((runner.ROOT / 'must-not-create.log').exists())

    def test_cli_requires_exact_runner_temp_destination(self):
        with patch.dict(os.environ, {'RUNNER_TEMP': str(self.root)}), patch.object(sys, 'argv', ['run_bounded_tests.py', '--log', str(self.root / 'other.log')]), \
             patch.object(runner, 'run') as call:
            self.assertEqual(runner.main(), 1); call.assert_not_called()
        self.assertFalse((self.root / 'other.log').exists())


if __name__ == '__main__': unittest.main()
