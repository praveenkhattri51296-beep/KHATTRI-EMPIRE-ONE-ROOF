import copy
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import resume_ledger_gate as gate


class ResumeLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test' + '@' + 'example.invalid', 'commit', '--allow-empty', '-qm', 'initial'], cwd=self.root, check=True)
        self.sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        self.path = self.root / 'ledger.json'
        self.now = datetime(2026, 11, 14, tzinfo=timezone.utc)
        self.entry = {'source_commit': self.sha, 'ci_run_id': 12, 'ci_result': 'success',
                      'ci_observed_at_utc': '2026-11-13T11:07:23+00:00', 'unit_tests_passed': 348,
                      'isolated_checks_passed': 65, 'isolated_checks_total': 65,
                      'next_requirement': 'CH1_SUBLINE_MAPPING_PENDING', 'previous_digest': '0' * 64}
        self.entry['digest'] = gate.entry_digest(self.entry)

    def write(self, value):
        self.path.write_text(json.dumps(value))

    def evaluate(self):
        return gate.evaluate(self.path, self.root, self.now)

    def test_deep_json_is_reported_as_blocked_without_a_traceback(self):
        self.path.write_bytes(b'{"nested":' + b'[' * 5000 + b'0' + b']' * 5000 + b'}')
        before = self.path.read_bytes()
        report, failures = self.evaluate()
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_input_growth_after_metadata_check_is_bounded_and_refused(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        raw = self.path.read_bytes() + b' ' * (gate.MAX_BYTES + 1)
        import os
        real_fdopen = os.fdopen
        path = self.path
        class GrowingReader:
            def __init__(self, stream): self.stream = stream
            def __enter__(self): return self
            def __exit__(self, *args): return self.stream.__exit__(*args)
            def fileno(self): return self.stream.fileno()
            def read(self, count):
                path.write_bytes(raw)
                return self.stream.read(count)
        with patch.object(os, 'fdopen', side_effect=lambda *a, **kw: GrowingReader(real_fdopen(*a, **kw))), \
             patch.object(gate, '_ancestor') as ancestor:
            report, failures = self.evaluate()
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        ancestor.assert_not_called()

    def test_linked_ledger_inputs_are_refused_before_git_probe(self):
        import os
        self.write({'version': 1, 'checkpoints': [self.entry]})
        original = self.path.read_bytes()
        hardlink = self.root / 'linked-ledger.json'
        os.link(self.path, hardlink)
        with patch.object(gate, '_ancestor', return_value=True) as ancestor:
            report, failures = self.evaluate()
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        ancestor.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)

    def test_ancestor_directory_link_is_refused_before_git_probe(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        directory = self.root / 'real' / 'nested'
        directory.mkdir(parents=True)
        source = directory / 'ledger.json'
        source.write_bytes(self.path.read_bytes())
        alias = self.root / 'alias'
        alias.symlink_to(directory.parent, target_is_directory=True)
        linked_path = alias / 'nested' / 'ledger.json'
        with patch.object(gate, '_ancestor', return_value=True) as ancestor:
            report, failures = gate.evaluate(linked_path, self.root, self.now)
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        ancestor.assert_not_called()
        self.assertEqual(source.read_bytes(), self.path.read_bytes())

    def test_source_changed_during_ancestry_probe_withdraws_result(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        def probe(*args):
            with self.path.open('ab') as stream:
                stream.write(b' ')
            return True
        with patch.object(gate, '_ancestor', side_effect=probe):
            report, failures = self.evaluate()
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        self.assertIsNone(report['latest_recorded_commit'])

    def test_checkpoint_utc_timestamp_is_exact_before_any_history_probe(self):
        for timestamp in ('2026-11-13T11:07:23-00:00', '2026-11-13T11:07:23+04:90',
                          '2026-11-13T11:07:23+00:00:30', '2026-11-13T16:37:23+05:30',
                          '2026-11-13 11:07:23+00:00', '2026-11-13T11:07:23'):
            entry = {**self.entry, 'ci_observed_at_utc': timestamp}
            entry['digest'] = gate.entry_digest(entry)
            self.write({'version': 1, 'checkpoints': [entry]})
            before = self.path.read_bytes()
            with self.subTest(timestamp=timestamp), patch.object(gate, '_ancestor') as ancestor:
                report, failures = self.evaluate()
                self.assertTrue(failures)
                self.assertFalse(report['ok'])
                ancestor.assert_not_called()
                self.assertEqual(self.path.read_bytes(), before)
        for suffix in ('Z', '+00:00'):
            entry = {**self.entry, 'ci_observed_at_utc': '2026-11-13T11:07:23' + suffix}
            entry['digest'] = gate.entry_digest(entry)
            self.write({'version': 1, 'checkpoints': [entry]})
            self.assertFalse(self.evaluate()[1])

    def test_valid_ledger_is_historical_not_authority(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        report, failures = self.evaluate()
        self.assertFalse(failures)
        self.assertEqual(report['latest_recorded_ci_result'], 'RECORDED_SUCCESS_NOT_LIVE_VERIFIED')
        self.assertIn('not forgery', report['truth'])

    def test_corruption_duplicate_members_and_unknown_fields_fail_closed(self):
        for raw in ('{', '{"version":1,"version":1,"checkpoints":[]}', '{}', '[]'):
            with self.subTest(raw=raw):
                self.path.write_text(raw); before = self.path.read_bytes()
                self.assertTrue(self.evaluate()[1]); self.assertEqual(self.path.read_bytes(), before)
        for change in ({'unit_tests_passed': 2}, {'private': 'do-not-include'}, {'ci_observed_at_utc': None},
                       {'source_commit': 'a' * 40}, {'ci_run_id': True}, {'next_requirement': 'READY'}):
            with self.subTest(change=change):
                entry = {**self.entry, **change}; entry['digest'] = gate.entry_digest(entry)
                self.write({'version': 1, 'checkpoints': [entry]})
                # A well-formed change to test count cannot be independently disproved;
                # test digest tampering rather than claiming authenticity.
                if change == {'unit_tests_passed': 2}:
                    entry['unit_tests_passed'] = 3; self.write({'version': 1, 'checkpoints': [entry]})
                self.assertTrue(self.evaluate()[1])

    def test_duplicate_checkpoints_bad_chain_and_future_timestamp_fail(self):
        second = copy.deepcopy(self.entry)
        second['previous_digest'] = self.entry['digest']; second['digest'] = gate.entry_digest(second)
        self.write({'version': 1, 'checkpoints': [self.entry, second]}); self.assertTrue(self.evaluate()[1])
        second = copy.deepcopy(self.entry); second['ci_run_id'] = 13
        second['ci_observed_at_utc'] = '2026-11-15T00:00:00+00:00'; second['digest'] = gate.entry_digest(second)
        self.write({'version': 1, 'checkpoints': [second]}); self.assertTrue(self.evaluate()[1])

    def test_real_history_chain_accepts_ordered_commits_and_refuses_reversed_history(self):
        subprocess.run(
            ['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
             'commit', '--allow-empty', '-qm', 'next checkpoint'],
            cwd=self.root, check=True,
        )
        newer = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True,
        ).strip()
        second = {**self.entry, 'source_commit': newer, 'ci_run_id': 13,
                  'ci_observed_at_utc': '2026-11-13T12:07:23Z',
                  'previous_digest': self.entry['digest']}
        second['digest'] = gate.entry_digest(second)
        self.write({'version': 1, 'checkpoints': [self.entry, second]})
        before = self.path.read_bytes()
        report, failures = self.evaluate()
        self.assertFalse(failures)
        self.assertEqual(report['checkpoint_count'], 2)
        self.assertEqual(report['latest_recorded_commit'], newer)
        self.assertEqual(report['latest_recorded_ci_result'], 'RECORDED_SUCCESS_NOT_LIVE_VERIFIED')
        self.assertEqual(self.path.read_bytes(), before)

        # Both commits are ancestors of HEAD; timestamps, counts and digest
        # chain remain valid. Only their historical ordering is now wrong.
        first_reversed = {**self.entry, 'source_commit': newer}
        first_reversed['digest'] = gate.entry_digest(first_reversed)
        second_reversed = {**second, 'source_commit': self.sha,
                           'previous_digest': first_reversed['digest']}
        second_reversed['digest'] = gate.entry_digest(second_reversed)
        self.write({'version': 1, 'checkpoints': [first_reversed, second_reversed]})
        before = self.path.read_bytes()
        with patch.object(gate, '_ancestor', wraps=gate._ancestor) as ancestry:
            report, failures = self.evaluate()
        self.assertEqual([(call.args[0], call.args[1]) for call in ancestry.call_args_list],
                         [(newer, 'HEAD'), (self.sha, 'HEAD'), (newer, self.sha)])
        self.assertTrue(failures)
        self.assertFalse(report['ok'])
        self.assertIsNone(report['checkpoint_count'])
        self.assertIsNone(report['latest_recorded_commit'])
        self.assertIsNone(report['latest_recorded_ci_result'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_git_timeout_is_fail_closed_and_receipt_remains_unchanged(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        before = self.path.read_bytes()
        with patch.object(gate.subprocess, 'run', side_effect=subprocess.TimeoutExpired('git', 2)):
            report, failures = self.evaluate()
        self.assertTrue(failures)
        self.assertIsNone(report['latest_recorded_commit'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_git_probe_is_noninteractive_filtered_and_deadline_bounded(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        original = gate.subprocess.run
        with patch.dict('os.environ', {'GITHUB_TOKEN': 'private-fixture', 'GIT_ALLOW_PROTOCOL': 'https'}), \
             patch.object(gate.subprocess, 'run', wraps=original) as run:
            self.assertFalse(self.evaluate()[1])
        kwargs = run.call_args.kwargs
        self.assertEqual(kwargs.get('stdin'), subprocess.DEVNULL)
        self.assertGreater(kwargs['timeout'], 0)
        self.assertLessEqual(kwargs['timeout'], 2)
        self.assertNotIn('GITHUB_TOKEN', kwargs['env'])
        self.assertEqual(kwargs['env']['GIT_ALLOW_PROTOCOL'], '')
        self.assertEqual(kwargs['env']['GIT_NO_LAZY_FETCH'], '1')

    def test_total_deadline_refuses_git_launch(self):
        self.write({'version': 1, 'checkpoints': [self.entry]})
        with patch.object(gate.time, 'monotonic', side_effect=[0, 11]), \
             patch.object(gate.subprocess, 'run') as run:
            self.assertTrue(self.evaluate()[1])
        run.assert_not_called()

    def test_missing_oversized_and_symlink_ledger_fail_without_modification(self):
        self.assertTrue(self.evaluate()[1])
        self.path.write_bytes(b'x' * (gate.MAX_BYTES + 1)); self.assertTrue(self.evaluate()[1])
        self.path.unlink(); target = self.root / 'target'; target.write_text('keep')
        self.path.symlink_to(target); self.assertTrue(self.evaluate()[1]); self.assertEqual(target.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
