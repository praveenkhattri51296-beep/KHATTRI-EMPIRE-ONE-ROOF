import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.snapshot_budget_gate import evaluate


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

    def test_workflow_runs_budget_gate(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/control-plane.yml').read_text()
        self.assertIn('scripts/snapshot_budget_gate.py', workflow)
        self.assertIn('github.event.pull_request.base.sha', workflow)


if __name__ == '__main__':
    unittest.main()
