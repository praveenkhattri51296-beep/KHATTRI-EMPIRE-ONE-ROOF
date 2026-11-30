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
        for rel in ('main.py', meter.VERIFIER_SOURCE, *meter.TEST_MODULES, *meter.CH2_PLANNING_SOURCES):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'# synthetic source\n')
        self.names = ('main.py', meter.VERIFIER_SOURCE, *meter.TEST_MODULES, *meter.CH2_PLANNING_SOURCES)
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

    def test_verifier_change_invalidates_only_local_regression_credit(self):
        self.assertIn(meter.VERIFIER_SOURCE, meter.SOURCE_FILES)
        self.put(self.doc())
        (self.root / meter.VERIFIER_SOURCE).write_bytes(b'# changed verifier source\n')
        self.assertNotEqual(meter._source_fingerprint(self.root), self.fingerprint)
        result = self.load()
        self.assertEqual(result['checkpoints'][0]['state'], 'VERIFIED')
        self.assertNotEqual(result['checkpoints'][1]['state'], 'VERIFIED')
        self.assertFalse(result['publish_authorized'])

    def test_existing_runtime_safety_regressions_are_permanent_profile_members(self):
        required = {'tests/test_system_manifest.py', 'tests/test_auto_updater_discovery.py',
                    'tests/test_heartbeat_watchdog_v1140.py', 'tests/test_run_bounded_tests.py',
                    'tests/test_validate_project.py', 'tests/test_ch2_plan_continuity.py',
                    'tests/test_safe_improvement_runner.py', 'tests/test_resume_ledger_gate.py',
                    'tests/test_v1_vision_prep.py', 'tests/test_snapshot_budget_gate.py',
                    'tests/test_autonomy_control_gate.py', 'tests/test_bridge_device_agent_safety.py',
                    'tests/test_trinetra_sovereign_mesh_gate.py', 'tests/test_supreme_v1_naming.py',
                    'tests/test_dashboard_cycle_regressions.py', 'tests/test_free_local_preflight.py'}
        self.assertTrue(required <= set(meter.TEST_MODULES))
        self.assertEqual(len(meter.TEST_MODULES), len(set(meter.TEST_MODULES)))
        original = self.names
        for rel in required:
            with self.subTest(missing=rel):
                self.names = tuple(name for name in original if name != rel)
                with self.assertRaisesRegex(ValueError, 'predeploy_profile_incomplete'):
                    meter._source_fingerprint(self.root)
        self.names = original

    def test_packaged_board_canonical_inputs_are_exact_required_fingerprint_sources(self):
        required = {'toonbaazi/production/episodes/tb-s01e01/' + name for name in
                    ('active-selection.json', 'voice-casting-lock.json', 'rights-evidence-intake-board.json')}
        self.assertTrue(required <= meter.SOURCE_FILES)
        self.assertNotIn('toonbaazi', meter.SOURCE_DIRS)
        original = self.names
        for rel in required:
            with self.subTest(missing=rel):
                self.names = tuple(name for name in original if name != rel)
                with self.assertRaisesRegex(ValueError,'predeploy_profile_incomplete'):
                    meter._source_fingerprint(self.root)
        self.names = original
        self.put(self.doc())
        (self.root / sorted(required)[0]).write_bytes(b'{"changed":"synthetic board"}')
        self.assertNotEqual(meter._source_fingerprint(self.root), self.fingerprint)
        result = self.load()
        self.assertNotEqual(result['checkpoints'][1]['state'],'VERIFIED')
        self.assertFalse(result['publish_authorized'])

    def test_continuity_fixture_dependencies_cannot_escape_source_binding(self):
        from tests import test_ch2_plan_continuity as continuity
        required = {str(path) for path in (*continuity.INPUTS, *continuity.OUTPUTS, *continuity.READ_ONLY_SOURCES)
                    if path.parts[0] not in meter.SOURCE_DIRS}
        self.assertTrue(required <= meter.CH2_PLANNING_SOURCES)
        self.assertTrue(required <= meter.SOURCE_FILES)
        self.assertNotIn('toonbaazi', meter.SOURCE_DIRS)
        names = self.names
        for relative in sorted(required):
            with self.subTest(missing=relative):
                self.names = tuple(name for name in names if name != relative)
                with self.assertRaisesRegex(ValueError, 'predeploy_profile_incomplete'):
                    meter._source_fingerprint(self.root)
        self.names = names
        for relative in sorted(required):
            with self.subTest(changed=relative):
                path = self.root / relative; original = path.read_bytes()
                path.write_bytes(original + b'changed')
                self.assertNotEqual(meter._source_fingerprint(self.root), self.fingerprint)
                path.write_bytes(original)
        self.assertEqual(meter._source_fingerprint(self.root), self.fingerprint)

    def test_missing_verifier_cannot_produce_profile_fingerprint(self):
        self.names = tuple(name for name in self.names if name != meter.VERIFIER_SOURCE)
        with self.assertRaisesRegex(ValueError, 'predeploy_profile_incomplete'):
            meter._source_fingerprint(self.root)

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

    def test_explicit_coverage_measurement_counts_unverified_without_claiming_completion(self):
        for mode in ('missing', 'current', 'stale', 'drift'):
            with self.subTest(mode=mode):
                if mode != 'missing':
                    self.put(self.doc())
                if mode == 'drift':
                    (self.root / 'main.py').write_text('changed source')
                result = self.load(NOW + timedelta(hours=25) if mode == 'stale' else NOW)
                metric = result['measurement']
                verified = sum(row['state'] == 'VERIFIED' for row in result['checkpoints'])
                self.assertEqual(metric['id'], 'v1_release_evidence_coverage')
                self.assertEqual(metric['verified'], verified)
                self.assertEqual(metric['required'], 8)
                self.assertEqual(metric['percent'], 100 * verified / 8)
                self.assertEqual(metric['not_verified'], 8 - verified)
                self.assertIsNone(metric['functionality_completion_percent'])
                self.assertEqual(sum(metric['state_counts'].values()), 8)
                self.assertEqual(metric['state_counts'].get('VERIFIED', 0), verified)
                self.assertIs(result['publish_authorized'], False)
                self.assertEqual(result['one_tap'], 'HOLD')
        self.assertEqual(metric['percent'], 12.5)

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

    def test_uninspectable_stop_blocks_profile_before_any_child_start(self):
        with patch.object(Path, 'lstat', side_effect=PermissionError('synthetic-private-path')), \
             patch.object(meter.subprocess, 'run') as spawn:
            self.assertTrue(meter._profile_stopped(self.root))
            self.assertFalse(meter._run_profile(self.root))
        spawn.assert_not_called()

    def test_shared_json_parser_rejects_overflow_but_preserves_finite_numbers(self):
        for number in ('1e9999', '-1e9999', 'NaN', 'Infinity', '-Infinity'):
            for template in ('{"value":%s}', '{"nested":[{"value":%s}]}'):
                with self.subTest(number=number, template=template), self.assertRaises(ValueError):
                    meter._object((template % number).encode())
        self.assertEqual(meter._object(b'{"value":1.25,"small":1e-20}'),
                         {'value': 1.25, 'small': 1e-20})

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

    def test_receipt_store_honors_early_and_late_stop_without_replacement(self):
        previous = b'previous-evidence-fixture'
        self.path.write_bytes(previous)
        receipt = {'schema': meter.SCHEMA, 'master': None, 'regression': None}
        with patch.object(meter, 'stop_requested', return_value=(True, 'fixture')):
            with self.assertRaises(ValueError):
                meter._store(self.root, receipt)
        self.assertEqual(self.path.read_bytes(), previous)
        original_dump = meter.json.dump
        def stopped_dump(*args, **kwargs):
            original_dump(*args, **kwargs)
            (self.root / 'STOP').mkdir()
        with patch.object(meter.json, 'dump', side_effect=stopped_dump):
            with self.assertRaises(ValueError):
                meter._store(self.root, receipt)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertTrue((self.root / 'STOP').is_dir())
        self.assertFalse(list(self.path.parent.glob('.v1-release-*')))

    def test_receipt_store_refuses_nonfinite_json_without_replacement(self):
        self.path.write_bytes(b'previous-evidence-fixture')
        with self.assertRaises(ValueError):
            meter._store(self.root, {'fixture': float('nan')})
        self.assertEqual(self.path.read_bytes(), b'previous-evidence-fixture')
        self.assertFalse(list(self.path.parent.glob('.v1-release-*')))

    def profile_xml(self):
        document = ElementTree.Element('testsuites')
        suite = ElementTree.SubElement(document, 'testsuite', errors='0', failures='0')
        for rel in meter.TEST_MODULES:
            ElementTree.SubElement(suite, 'testcase', classname=f'tests.{Path(rel).stem}.Case', name='test_ok')
        return document

    def test_profile_rejects_testcases_hidden_in_output_or_metadata(self):
        for tag in ('system-out', 'system-err', 'properties', 'unrelated'):
            document = self.profile_xml()
            suite = document[0]
            wrapper = ElementTree.SubElement(suite, tag)
            for case in list(suite):
                if case is not wrapper:
                    suite.remove(case)
                    wrapper.append(case)
            with self.subTest(tag=tag):
                self.assertFalse(meter._profile_passed(ElementTree.tostring(document)))

    def test_profile_rejects_testcases_directly_under_testsuites(self):
        document = self.profile_xml()
        suite = document[0]
        for case in list(suite):
            suite.remove(case)
            document.append(case)
        self.assertFalse(meter._profile_passed(ElementTree.tostring(document)))

    def test_profile_accepts_standard_output_and_property_leaves(self):
        document = self.profile_xml()
        suite = document[0]
        for parent in (suite, suite[0]):
            ElementTree.SubElement(parent, 'system-out').text = 'fixture output'
            properties = ElementTree.SubElement(parent, 'properties')
            ElementTree.SubElement(properties, 'property', name='fixture', value='value')
        self.assertTrue(meter._profile_passed(ElementTree.tostring(document)))

    def test_profile_rejects_module_name_hidden_inside_unrelated_classname(self):
        document = self.profile_xml()
        case = next(document.iter('testcase'))
        case.set('classname', 'unrelated.' + case.attrib['classname'] + '.Other')
        self.assertFalse(meter._profile_passed(ElementTree.tostring(document)))

    def test_profile_rejects_unknown_or_nested_case_outcomes(self):
        for tag in ('rerun', 'pending', 'custom_outcome'):
            with self.subTest(tag=tag):
                document = self.profile_xml()
                case = next(document.iter('testcase'))
                ElementTree.SubElement(case, tag)
                self.assertFalse(meter._profile_passed(ElementTree.tostring(document)))
        document = self.profile_xml()
        case = next(document.iter('testcase'))
        wrapper = ElementTree.SubElement(case, 'system-out')
        ElementTree.SubElement(wrapper, 'skipped')
        self.assertFalse(meter._profile_passed(ElementTree.tostring(document)))

    def test_profile_rejects_suite_errors_duplicates_and_invalid_root(self):
        for kind in ('errors', 'failures', 'root_errors', 'root_failures', 'root_malformed', 'malformed_counter', 'global_error', 'duplicate', 'invalid_root'):
            with self.subTest(kind=kind):
                document = self.profile_xml();suite = document[0]
                if kind in ('errors', 'failures'):suite.set(kind, '1')
                elif kind in ('root_errors', 'root_failures'):document.set(kind.removeprefix('root_'), '1')
                elif kind == 'root_malformed':document.set('errors', '9'*5000)
                elif kind == 'malformed_counter':suite.set('errors', 'NaN')
                elif kind == 'global_error':ElementTree.SubElement(suite, 'error')
                elif kind == 'duplicate':ElementTree.SubElement(suite, 'testcase', **suite[0].attrib)
                else:document.tag = 'unrelated'
                self.assertFalse(meter._profile_passed(ElementTree.tostring(document)))

    def test_profile_stop_prevents_start_and_withdraws_late_success(self):
        from types import SimpleNamespace
        for mode in ('file', 'environment', 'late'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                if mode == 'file':(root/'STOP').touch()
                def execute(command, **kwargs):
                    Path(command[command.index('--junitxml')+1]).write_bytes(ElementTree.tostring(self.profile_xml()))
                    (root/'STOP').touch()
                    return SimpleNamespace(returncode=0)
                with patch.dict(os.environ, {'CONTROL_PLANE_STOP':'1' if mode == 'environment' else '0'}), patch.object(meter.subprocess, 'run', side_effect=execute) as run:
                    self.assertFalse(meter._run_profile(root))
                if mode == 'late':run.assert_called_once()
                else:run.assert_not_called()

    def test_profile_reuses_filtered_environment_and_withholds_output(self):
        from types import SimpleNamespace
        import subprocess
        def execute(command, **kwargs):
            Path(command[command.index('--junitxml')+1]).write_bytes(ElementTree.tostring(self.profile_xml()))
            return SimpleNamespace(returncode=0)
        with patch.dict(os.environ, {'CONTROL_PLANE_STOP':'0','GITHUB_TOKEN':'private-fixture','PYTEST_ADDOPTS':'--unexpected','GIT_ALLOW_PROTOCOL':'https'}), patch.object(meter.subprocess, 'run', side_effect=execute) as run:
            self.assertTrue(meter._run_profile(self.root))
        kwargs = run.call_args.kwargs
        for stream in ('stdin','stdout','stderr'):self.assertEqual(kwargs[stream], subprocess.DEVNULL)
        self.assertNotIn('GITHUB_TOKEN',kwargs['env']);self.assertNotIn('PYTEST_ADDOPTS',kwargs['env'])
        self.assertEqual(kwargs['env']['GIT_ALLOW_PROTOCOL'],'')
        self.assertEqual(kwargs['env']['PYTEST_DISABLE_PLUGIN_AUTOLOAD'],'1')
        self.assertEqual(kwargs['timeout'],180)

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


class RedactedProfileDiagnosticsTests(unittest.TestCase):
    def test_only_known_failed_module_names_are_forwarded(self):
        report=b'<testsuites><testsuite><testcase classname="tests.test_system_manifest.Case" name="private-name"><failure>private trace</failure></testcase><testcase classname="test_kit_v1123.Case" name="ok"/><testcase classname="private-untrusted" name="secret"><error>private</error></testcase></testsuite></testsuites>'
        self.assertEqual(meter._profile_failure_modules(report),['test_system_manifest'])

    def test_success_and_output_embedded_failures_do_not_identify_failed_modules(self):
        report=b'<testsuite><testcase classname="test_system_manifest.Case" name="ok"><system-out>private failure text</system-out></testcase></testsuite>'
        self.assertEqual(meter._profile_failure_modules(report),[])
