from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from scripts import v1_release_evidence as meter

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


class ReleaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for rel in meter.MIRRORED_POLICY_RELS:
            for prefix in (Path(), Path(meter.KIT) / 'app'):
                path = self.root / prefix / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / rel).read_bytes())
        self.path = self.root / meter.RECEIPT
        self.path.parent.mkdir()
        self.head = b'1' * 40
        for rel in ('main.py', *meter.TEST_MODULES):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'# synthetic source\n')
        self.names = ('main.py', *meter.TEST_MODULES)
        self.enterContext(patch.object(meter, '_git_inventory', side_effect=lambda _: (self.head, self.names)))
        self.mirrors, self.pin, _ = meter._mirror_observation(self.root)
        self.fingerprint = meter._source_fingerprint(self.root)

    def doc(self, **kwargs):
        return {'schema': meter.SCHEMA,
                'master': {'observed_utc': NOW.isoformat(), 'mirrors_sha256': self.mirrors,
                           'master_export_sha256': self.pin['export_sha256']},
                'regression': {'profile': meter.PROFILE, 'observed_utc': NOW.isoformat(),
                               'source_sha256': self.fingerprint, 'passed': True}, **kwargs}

    def load(self, now=NOW):
        return meter.review(self.root, now=now)

    def put(self, doc):
        self.path.write_text(json.dumps(doc))

    def test_missing_and_current_evidence_never_authorize(self):
        self.assertIsNone(self.load()['percent'])
        self.put(self.doc())
        raw = self.path.read_bytes()
        with patch.object(meter, '_run_profile', side_effect=AssertionError('status shall not start tests')):
            result = self.load()
        self.assertEqual((result['percent'], result['verified'], result['total']), (25, 2, 8))
        self.assertEqual([row['state'] for row in result['checkpoints']], ['VERIFIED'] * 2 + ['EXTERNAL_NOT_VERIFIED'] * 6)
        self.assertIs(result['publish_authorized'], False)
        self.assertIs(result['live_operation_verified'], False)
        self.assertEqual(result['one_tap'], 'HOLD')
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertNotIn(self.pin['drive_file_id'], repr(result))

    def test_predeploy_hold_is_separate_from_the_post_cutover_checkpoint(self):
        self.put(self.doc())
        result = self.load()
        self.assertEqual(result['deployment_precheck'], {'state': 'HOLD', 'verified': 2, 'required': 7})
        self.assertEqual([row['phase'] for row in result['checkpoints']], ['predeploy'] * 7 + ['post_cutover'])
        self.assertEqual(result['checkpoints'][-1]['id'], 'verified_cutover_and_24x7_operation')
        self.assertEqual(result['checkpoints'][-1]['state'], 'EXTERNAL_NOT_VERIFIED')
        self.assertEqual(result['percent'], 25)
        self.assertEqual(self.load(NOW + timedelta(hours=25))['deployment_precheck'],
                         {'state': 'HOLD', 'verified': 0, 'required': 7})

    def test_policy_drift_while_the_other_local_row_is_checked_withdraws_master_credit(self):
        self.put(self.doc())
        mirror = self.root / meter.KIT / 'app' / meter.MIRRORED_POLICY_RELS[0]
        original = mirror.read_bytes()
        fingerprint = self.fingerprint

        def late_drift(_root):
            mirror.write_bytes(b'{}')
            return fingerprint

        with patch.object(meter, '_source_fingerprint', side_effect=late_drift):
            result = self.load()
        self.assertEqual(result['checkpoints'][0]['state'], 'MASTER_OR_POLICY_DRIFT')
        self.assertEqual(result['checkpoints'][1]['state'], 'VERIFIED')
        self.assertEqual(result['percent'], 12.5)
        self.assertEqual(mirror.read_bytes(), b'{}')
        mirror.write_bytes(original)  # Fixture only. A later matching pass recovers its own row.
        self.assertEqual(self.load()['percent'], 25)

    def test_policy_changed_during_a_mirror_pass_withholds_the_observation(self):
        rel = meter.MIRRORED_POLICY_RELS[0]
        mirror = self.root / meter.KIT / 'app' / rel
        original = mirror.read_bytes()
        self.put(self.doc(regression=None))
        last_root = self.root / meter.MIRRORED_POLICY_RELS[-1]
        read = meter._read

        def drift_after_initial_pair(path, limit):
            data = read(path, limit)
            if path == last_root:
                mirror.write_bytes(b'{}')
            return data

        with patch.object(meter, '_read', side_effect=drift_after_initial_pair):
            result = self.load()
        self.assertEqual(result['checkpoints'][0]['state'], 'MASTER_OR_POLICY_DRIFT')
        self.assertIsNone(result['percent'])
        mirror.write_bytes(original)
        self.assertEqual(self.load()['percent'], 12.5)

    def test_same_bytes_receipt_replaced_during_review_do_not_preserve_credit(self):
        self.put(self.doc())
        replacement = self.path.with_name('synthetic-replacement.json')
        replacement.write_bytes(self.path.read_bytes())
        inode = replacement.stat().st_ino

        def swap_receipt(_root):
            os.replace(replacement, self.path)
            return self.fingerprint

        with patch.object(meter, '_source_fingerprint', side_effect=swap_receipt):
            result = self.load()
        self.assertEqual([row['state'] for row in result['checkpoints'][:2]], ['EVIDENCE_CHANGED'] * 2)
        self.assertIsNone(result['percent'])
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertEqual(self.load()['percent'], 25)

    def test_older_current_future_and_same_generation_recovery(self):
        self.put(self.doc())
        self.assertEqual(self.load(NOW + timedelta(hours=24))['percent'], 25)
        self.assertIsNone(self.load(NOW + timedelta(hours=24, microseconds=1))['percent'])
        report = self.load(NOW - timedelta(microseconds=1))
        self.assertEqual(report['checkpoints'][0]['state'], 'TIME_UNCONFIRMED')
        self.assertIsNone(report['percent'])
        main = self.root / 'main.py'
        raw = main.read_bytes()
        main.write_bytes(b'# new proposed source\n')
        self.assertEqual(self.load()['percent'], 12.5)
        self.assertEqual(self.load()['checkpoints'][1]['state'], 'SOURCE_DRIFT')
        main.write_bytes(raw)
        self.assertEqual(self.load()['percent'], 25)
        self.head = b'2' * 40
        self.assertEqual(self.load()['percent'], 12.5)

    def test_new_file_with_same_head_and_lost_mirror_both_invalidate(self):
        self.put(self.doc())
        (self.root / 'tests/new.py').write_bytes(b'# added test\n')
        self.names += ('tests/new.py',)
        mirror = self.root / meter.KIT / 'app' / meter.MIRRORED_POLICY_RELS[0]
        mirror.write_bytes(b'{}')
        report = self.load()
        self.assertIsNone(report['percent'])
        self.assertEqual([row['state'] for row in report['checkpoints'][:2]], ['MASTER_OR_POLICY_DRIFT', 'SOURCE_DRIFT'])

    def test_ambiguous_or_external_overclaims_are_not_counted(self):
        for raw in (b'{"schema":"a","schema":"b"}', json.dumps(self.doc(verified=8, publish_authorized=True)).encode()):
            with self.subTest(raw=raw[:30]):
                self.path.write_bytes(raw)
                report = self.load()
                self.assertIsNone(report['percent'])
                self.assertEqual(report['checkpoints'][0]['state'], 'EVIDENCE_INVALID')
        malformed = self.doc()
        malformed['regression']['passed'] = 1
        self.put(malformed)
        self.assertEqual(self.load()['percent'], 12.5)

    def test_replacement_during_recheck_withdraws_previous_score(self):
        self.put(self.doc())
        def replaced(_root):
            self.put(self.doc(regression=None))
            return self.fingerprint
        with patch.object(meter, '_source_fingerprint', side_effect=replaced):
            report = self.load()
        self.assertIsNone(report['percent'])
        self.assertEqual(report['checkpoints'][0]['state'], 'EVIDENCE_CHANGED')
        self.assertEqual(self.load()['percent'], 12.5)

    def test_linked_receipt_is_never_an_evidence_source(self):
        original = self.root / 'private-test-data.json'
        original.write_text(json.dumps(self.doc()))
        os.link(original, self.path)
        result = self.load()
        self.assertIsNone(result['percent'])
        self.assertEqual(result['checkpoints'][0]['state'], 'EVIDENCE_INVALID')
        self.assertEqual(json.loads(original.read_bytes()), self.doc())

    def test_new_failed_review_does_not_keep_old_green(self):
        self.put(self.doc())
        with patch.object(meter, '_run_profile', return_value=False) as runner:
            replacement = meter._record(self.root, {}, b'wrong export')
        runner.assert_called_once_with(self.root)
        meter._store(self.root, replacement)
        result = meter.review(self.root)
        self.assertIsNone(result['percent'])
        self.assertEqual([r['state'] for r in result['checkpoints'][:2]], ['NOT_REPORTED', 'REGRESSION_NOT_PASSED'])

    def test_recorder_does_not_keep_master_credit_if_a_policy_changes_during_tests(self):
        mirror = self.root / meter.KIT / 'app' / meter.MIRRORED_POLICY_RELS[0]
        now = datetime.now(timezone.utc).isoformat()
        provider = {'version': '20', 'observed_utc': now, 'modified_time': now}

        def run_profile(_root):
            mirror.write_bytes(b'{}')
            return True

        with patch.object(meter.v1_delete_audit, 'verify_source', return_value=True), \
                patch.object(meter, '_run_profile', side_effect=run_profile):
            evidence = meter._record(self.root, provider, b'synthetic export')
        self.assertIsNone(evidence['master'])
        self.assertIs(evidence['regression']['passed'], True)
        self.assertEqual(mirror.read_bytes(), b'{}')

    def test_profile_requires_a_pass_in_every_module_and_only_known_skips(self):
        report = ElementTree.Element('testsuites')
        suite = ElementTree.SubElement(report, 'testsuite')
        for rel in meter.TEST_MODULES:
            ElementTree.SubElement(suite, 'testcase', classname=f'tests.{Path(rel).stem}.Case', name='test_ok')
        self.assertTrue(meter._profile_passed(ElementTree.tostring(report)))
        ElementTree.SubElement(suite[-1], 'skipped')
        self.assertFalse(meter._profile_passed(ElementTree.tostring(report)))
        suite.remove(suite[-1])
        self.assertFalse(meter._profile_passed(ElementTree.tostring(report)))


if __name__ == '__main__':
    unittest.main()
