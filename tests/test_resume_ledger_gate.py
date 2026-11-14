import copy
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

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

    def test_missing_oversized_and_symlink_ledger_fail_without_modification(self):
        self.assertTrue(self.evaluate()[1])
        self.path.write_bytes(b'x' * (gate.MAX_BYTES + 1)); self.assertTrue(self.evaluate()[1])
        self.path.unlink(); target = self.root / 'target'; target.write_text('keep')
        self.path.symlink_to(target); self.assertTrue(self.evaluate()[1]); self.assertEqual(target.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
