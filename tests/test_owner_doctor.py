import contextlib
import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import owner_doctor

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/owner_doctor.py'
WORKFLOW = ROOT / '.github/workflows/control-plane.yml'


def synthetic_status():
    return {'overall': 'ATTENTION', 'failures': [], 'attention': ['synthetic attention'],
            'laptop': {'state': 'BLOCKED_BY_WINDOWS_POLICY'}, 'toonbaazi': {'release_ready': False}}


def populate_synthetic_doctor(root):
    workflow = root / '.github/workflows/control-plane.yml'
    workflow.parent.mkdir(parents=True)
    shutil.copyfile(WORKFLOW, workflow)
    (root / '.github/dependabot.yml').write_text('package-ecosystem: github-actions\npackage-ecosystem: pip\n')
    (root / 'config').mkdir()
    continuity = {'version': 1, 'boundaries': {'synthetic': False},
                  'operating_preferences': {'evidence_first': True, 'avoid_redundant_full_rechecks': True,
                                            'reuse_fresh_passing_automatic_evidence': True}}
    ultimate = {'name': 'ULTIMATE EXTREME GOD-TIER',
                'score_policy': {'never_claim_overall_100_until_all_external_evidence_passes': True},
                'automation': {'self_modify_or_auto_merge': False}}
    (root / 'config/continuity-contract.json').write_text(json.dumps(continuity))
    (root / 'config/ultimate-extreme-god-tier.json').write_text(json.dumps(ultimate))


@contextlib.contextmanager
def isolated_doctor(result=None, side_effect=None):
    """Supply only named, non-protected inputs; never run the legacy subprocess."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        populate_synthetic_doctor(root)
        if result is None:
            result = subprocess.CompletedProcess(['synthetic'], 0, json.dumps(synthetic_status()), '')
        with patch.object(owner_doctor, 'ROOT', root), \
                patch.object(owner_doctor, 'REPORT', root / 'reports/owner-doctor.json'), \
                patch.object(owner_doctor, 'TEXT', root / 'reports/owner-doctor.txt'), \
                patch.object(owner_doctor, 'run_bounded_owner_status', return_value=result, side_effect=side_effect) as run:
            yield root, run


def invoke(*args):
    output = io.StringIO()
    with patch.object(sys, 'argv', ['owner_doctor.py', *map(str, args)]), contextlib.redirect_stdout(output):
        rc = owner_doctor.main()
    return rc, json.loads(output.getvalue())


def samples_and_pins():
    samples = {}
    pins = {}
    for provider in owner_doctor.PROVIDERS:
        content = ('synthetic confidential bytes for ' + provider).encode()
        sample = {'resource_id': 'synthetic-resource-' + provider, 'revision': 'revision-1', 'content': content}
        samples[provider] = sample
        pins[provider] = {'resource_id': sample['resource_id'], 'revision': sample['revision'],
                          'size': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
    return pins, samples


class OwnerDoctorTests(unittest.TestCase):
    def test_status_attestation_requires_fail_closed_same_step_wiring_and_no_upload(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        self.assertTrue(owner_doctor.status_attestation_safely_gated(workflow))
        changes = (
            ('id: scoped_artifact_scan', 'id: missing_scan'),
            ('MANIFEST_STEP_OUTCOME: ${{ steps.status_manifest.outcome }}', 'MANIFEST_STEP_OUTCOME: success'),
            ('SCANNER_INSTALL_STEP_OUTCOME: ${{ steps.artifact_scanner_install.outcome }}', 'SCANNER_INSTALL_STEP_OUTCOME: success'),
            ("id: scoped_artifact_scan\n        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}", 'id: scoped_artifact_scan\n        if: always()'),
            ("id: status_manifest\n        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}", 'id: status_manifest\n        if: always()'),
            ('id: checkout_authorization', 'id: missing_authorization'),
            ('id: pre_scan_authorization', 'id: missing_pre_scan_authorization'),
            ('python3 scripts/owner_validation_authorization.py --head', 'python3 other.py --head'),
            ('--require-hashes --target', '--target'),
            ('run: python scripts/ci_artifact_secret_gate.py > /dev/null 2>&1', 'run: true'),
            ('--filter=blob:none --depth=1', '--depth=0'),
            ('core.sparseCheckout true', 'core.sparseCheckout false'),
            ('unset auth GH_TOKEN', 'unset auth'),
            ('id: scoped_checkout_authorization', 'id: missing_scoped_authorization'),
            ("if: ${{ always() && steps.scoped_checkout_authorization.outcome == 'success' && steps.scoped_scanner_install.outcome == 'success' }}", 'if: always()'),
            ("github.event_name == 'pull_request_target'", "github.event_name == 'pull_request'"),
            ("SCOPED_RESULT: ${{ needs.scoped_pr.result }}", 'SCOPED_RESULT: success'),
            ('Full main audit paused before checkout', 'Unchecked main checkout'),
            ('env -i PATH=', 'env PATH='),
            ('name: Scan scoped test log offline without publication', 'name: Scan scoped test log offline without publication\n        env:\n          GH_TOKEN: ${{ github.token }}'),
            ('id: scoped_artifact_scan\n', 'id: scoped_artifact_scan\n        continue-on-error: true\n'),
        )
        for before, after in changes:
            with self.subTest(change=before):
                self.assertIn(before, workflow)
                self.assertFalse(owner_doctor.status_attestation_safely_gated(workflow.replace(before, after)))
        upload = workflow + '\n      - uses: actions/upload-artifact@' + 'a' * 40 + '\n'
        self.assertFalse(owner_doctor.status_attestation_safely_gated(upload))
        self.assertFalse(owner_doctor.status_attestation_safely_gated(workflow + '\n        retention-days: 30\n'))

    def test_doctor_regenerates_derived_reports_but_does_not_claim_cloud_health(self):
        with isolated_doctor() as (root, status_run):
            rc, report = invoke()
            persisted = json.loads((root / 'reports/owner-doctor.json').read_text())
            self.assertEqual(report, persisted)
            self.assertEqual(rc, 0)
            self.assertEqual(report['overall'], 'ATTENTION')
            self.assertTrue(all(report['checks'].values()))
            self.assertTrue(report['safe_healing']['reports_regenerated'])
            self.assertTrue(report['safe_healing']['owner_status_generation_succeeded'])
            self.assertIsNone(report['safe_healing']['destructive_actions_attempted'])
            self.assertIsNone(report['safe_healing']['automatic_upgrade_or_merge'])
            self.assertFalse(report['safe_healing']['doctor_owned_destructive_actions_attempted'])
            self.assertFalse(report['safe_healing']['doctor_owned_automatic_upgrade_or_merge'])
            self.assertTrue(all(value is None for value in report['boundaries'].values()))
            self.assertIn('mutation: UNVERIFIED', (root / 'reports/owner-doctor.txt').read_text())
            self.assertEqual(report['restore_receipt']['state'], 'UNVERIFIED')
            step_names = ('hygiene_gate', 'agent_guard', 'production_gate', 'evidence_readiness',
                          'ch1_control_gate', 'owner_status', 'doctor', 'ultimate_status')
            for name in step_names:
                self.assertNotIn(name + '_scheduled', report['checks'])
                self.assertTrue(report['checks'][name + '_legacy_step_present'])
            automation = report['automation_evidence']
            self.assertEqual(automation['overall'], 'BLOCKED')
            self.assertTrue(automation['main_audit']['pre_checkout_pause_guard_observed'])
            self.assertEqual(automation['main_audit']['live_execution'], 'UNVERIFIED')
            self.assertTrue(all(row['automated_sha256'] == row['cloud_self_heal'] == 'UNVERIFIED'
                                for row in automation['providers'].values()))
            self.assertFalse(automation['repair_performed'])
            status_run.assert_called_once()
            self.assertEqual(status_run.call_args.kwargs['timeout_seconds'], 60)

    def test_legacy_step_text_is_limited_to_the_audit_job(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        presence = owner_doctor.legacy_step_presence(workflow)
        self.assertEqual(len(presence), 8)
        self.assertTrue(all(presence.values()))
        audit, later = workflow.split('\n  scoped_pr:\n', 1)
        command = 'python scripts/owner_doctor.py'
        self.assertIn(command, audit)
        moved = audit.replace(command, 'python scripts/other.py') + '\n  scoped_pr:\n' + later + '\n# ' + command
        self.assertFalse(owner_doctor.legacy_step_presence(moved)['doctor_legacy_step_present'])
        self.assertFalse(owner_doctor.legacy_step_presence('')['doctor_legacy_step_present'])

    def test_legacy_flow_in_disposable_synthetic_fixture(self):
        # The child is a fixture, not the real owner_status/hygiene scripts.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            populate_synthetic_doctor(root)
            (root / 'scripts').mkdir()
            shutil.copyfile(SCRIPT, root / 'scripts/owner_doctor.py')
            (root / 'scripts/owner_status.py').write_text(
                'import json\nprint(json.dumps(' + repr(synthetic_status()) + '))\n')
            env = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1'}
            result = subprocess.run([sys.executable, str(root / 'scripts/owner_doctor.py')],
                                    cwd=root, env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['overall'], 'ATTENTION')
            self.assertEqual(report['automation_evidence']['overall'], 'BLOCKED')
            self.assertEqual(report['restore_receipt']['state'], 'UNVERIFIED')
            self.assertTrue(report['safe_healing']['owner_status_generation_succeeded'])
            self.assertEqual(json.loads((root / 'reports/owner-doctor.json').read_text()), report)
            self.assertFalse((root / 'state').exists())

    def test_structurally_valid_local_receipt_does_not_prove_a_restore(self):
        digest = 'a' * 64
        receipt = {
            'schema': 1, 'tested_at': datetime.now(timezone.utc).isoformat(),
            'source_provider': 'google_drive', 'source_artifact_class': 'toonbaazi_longform_blueprint_guidance_backup',
            'provider_metadata_verified_at': datetime.now(timezone.utc).isoformat(), 'source_md5': 'b' * 32,
            'source_owned_by_owner': True, 'source_trashed': False,
            'source_sha256': digest, 'restored_sha256': digest, 'bytes': 123, 'restore_opened': True,
            'archive_test_passed': True, 'expected_entry_count': 11, 'opened_entry_count': 1,
            'scope': 'scoped-project-backup-restore-not-full-disaster-recovery',
            'cloud_mutation': False, 'personal_data_in_receipt': False, 'finance_or_trading_touched': False,
        }
        with isolated_doctor() as (root, _):
            path = root / 'synthetic-receipt.json'
            path.write_text(json.dumps(receipt), encoding='utf-8')
            rc, report = invoke('--restore-receipt', path)
        self.assertEqual(rc, 0)
        self.assertEqual(report['restore_receipt']['state'], 'UNVERIFIED')
        self.assertTrue(report['restore_receipt']['structure_valid'])
        self.assertFalse(report['restore_receipt']['provider_or_restore_authenticated'])
        self.assertTrue(report['restore_receipt']['declared_hashes_match'])
        self.assertIsNone(report['restore_receipt']['hash_match'])
        self.assertTrue(report['restore_receipt']['receipt_claims_restore_opened'])
        self.assertIsNone(report['restore_receipt']['restore_opened'])
        self.assertIsNone(report['restore_receipt']['archive_test_passed'])
        self.assertFalse(report['restore_receipt']['full_disaster_recovery_proven'])
        self.assertNotIn('source_sha256', report['restore_receipt'])
        self.assertNotEqual(report['overall'], 'HEALTHY')

    def test_restore_timestamps_require_explicit_timezone(self):
        aware_now = datetime.now(timezone.utc).isoformat()
        naive_now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        receipt = {
            'schema': 1, 'tested_at': aware_now, 'source_provider': 'google_drive',
            'source_artifact_class': 'toonbaazi_longform_blueprint_guidance_backup',
            'provider_metadata_verified_at': aware_now, 'source_md5': 'b' * 32,
            'source_owned_by_owner': True, 'source_trashed': False,
            'source_sha256': 'a' * 64, 'restored_sha256': 'a' * 64, 'bytes': 123,
            'restore_opened': True, 'archive_test_passed': True, 'expected_entry_count': 11,
            'opened_entry_count': 1, 'scope': 'scoped-project-backup-restore-not-full-disaster-recovery',
            'cloud_mutation': False, 'personal_data_in_receipt': False, 'finance_or_trading_touched': False,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic-receipt.json'
            path.write_text(json.dumps(receipt), encoding='utf-8')
            report, failures = owner_doctor.validate_restore_receipt(path)
            self.assertEqual(report['state'], 'UNVERIFIED')
            self.assertFalse(failures)
            for field in ('tested_at', 'provider_metadata_verified_at'):
                for label, value in (('naive', naive_now), ('future', future)):
                    with self.subTest(field=field, timestamp=label):
                        path.write_text(json.dumps(dict(receipt, **{field: value})), encoding='utf-8')
                        report, failures = owner_doctor.validate_restore_receipt(path)
                        self.assertEqual(report['state'], 'BLOCKED')
                        self.assertFalse(report['structure_valid'])
                        self.assertFalse(report['provider_or_restore_authenticated'])
                        self.assertTrue(failures)

    def test_parse_time_normalizes_aware_offsets_and_rejects_ambiguous_values(self):
        expected = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
        for value in ('2026-11-13T12:00:00Z', '2026-11-13T17:30:00+05:30',
                      '2026-11-13T07:00:00-05:00'):
            with self.subTest(value=value):
                self.assertEqual(owner_doctor.parse_time(value), expected)
        for value in ('2026-11-13T12:00:00', '2026-11-13', '', 'not-a-time',
                      ' 2026-11-13T12:00:00Z', 'x' * 65,
                      '0001-01-01T00:00:00+14:00', '9999-12-31T23:59:59-14:00',
                      None, True, [], {}):
            with self.subTest(value=value):
                self.assertIsNone(owner_doctor.parse_time(value))

    def test_restore_receipt_rejects_boolean_counts_malformed_json_and_links(self):
        now = datetime.now(timezone.utc).isoformat()
        receipt = {
            'schema': 1, 'tested_at': now, 'source_provider': 'google_drive',
            'source_artifact_class': 'toonbaazi_longform_blueprint_guidance_backup',
            'provider_metadata_verified_at': now, 'source_md5': 'b' * 32,
            'source_owned_by_owner': True, 'source_trashed': False,
            'source_sha256': 'a' * 64, 'restored_sha256': 'a' * 64, 'bytes': 123,
            'restore_opened': True, 'archive_test_passed': True, 'expected_entry_count': 11,
            'opened_entry_count': 1, 'scope': 'scoped-project-backup-restore-not-full-disaster-recovery',
            'cloud_mutation': False, 'personal_data_in_receipt': False, 'finance_or_trading_touched': False,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'receipt.json'
            cases = [dict(receipt, **{key: True}) for key in ('schema', 'bytes', 'expected_entry_count', 'opened_entry_count')]
            cases.extend((dict(receipt, source_md5=123), dict(receipt, source_sha256=123), [], None))
            for item in cases:
                with self.subTest(value_type=type(item).__name__, item=item):
                    path.write_text(json.dumps(item), encoding='utf-8')
                    result, failures = owner_doctor.validate_restore_receipt(path)
                    self.assertEqual(result['state'], 'BLOCKED')
                    self.assertTrue(failures)
            for raw in ('{', '{"schema":1,"schema":1}', '{"value":NaN}', 'x' * 100_001):
                with self.subTest(raw=raw[:20]):
                    path.write_text(raw, encoding='utf-8')
                    result, failures = owner_doctor.validate_restore_receipt(path)
                    self.assertEqual(result['state'], 'BLOCKED')
                    self.assertTrue(failures)
                    self.assertNotIn(raw, str(failures))
            path.unlink()
            target = root / 'unrelated-synthetic.json'
            target.write_text(json.dumps(receipt), encoding='utf-8')
            path.symlink_to(target)
            result, failures = owner_doctor.validate_restore_receipt(path)
            self.assertEqual(result['state'], 'BLOCKED')
            self.assertTrue(failures)
            self.assertEqual(json.loads(target.read_text()), receipt)
            path.unlink()
            os.link(target, path)
            result, failures = owner_doctor.validate_restore_receipt(path)
            self.assertEqual(result['state'], 'BLOCKED')
            self.assertTrue(failures)
            path.unlink()
            actual_directory = root / 'actual'
            actual_directory.mkdir()
            (actual_directory / 'receipt.json').write_text(json.dumps(receipt), encoding='utf-8')
            link_directory = root / 'linked'
            link_directory.symlink_to(actual_directory, target_is_directory=True)
            result, failures = owner_doctor.validate_restore_receipt(link_directory / 'receipt.json')
            self.assertEqual(result['state'], 'BLOCKED')
            self.assertTrue(failures)

    def test_receipt_changed_during_read_fails_closed(self):
        if not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
            self.skipTest('safe receipt reads require POSIX directory-fd operations')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic-receipt.json'
            path.write_bytes(b'{"fixture":"original"}')
            real_read = os.read
            changed = False
            def read_and_modify(fd, count):
                nonlocal changed
                data = real_read(fd, count)
                if data and not changed:
                    changed = True
                    path.write_bytes(b'{"fixture":"modified"}')
                return data
            with patch.object(owner_doctor.os, 'read', side_effect=read_and_modify):
                with self.assertRaises(ValueError):
                    owner_doctor.read_bounded_receipt(path)
            self.assertTrue(changed)
            self.assertEqual(path.read_bytes(), b'{"fixture":"modified"}')

    def test_untrusted_receipt_fields_and_status_details_are_not_echoed(self):
        private_marker = 'private synthetic diagnostic do not repeat'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'receipt.json'
            path.write_text(json.dumps({'source_provider': private_marker, 'scope': private_marker,
                                        'tested_at': private_marker, 'expected_entry_count': private_marker,
                                        'opened_entry_count': {'detail': private_marker}}), encoding='utf-8')
            receipt, failures = owner_doctor.validate_restore_receipt(path)
            self.assertTrue(failures)
            self.assertNotIn(private_marker, json.dumps(receipt))
        status = synthetic_status()
        status['attention'] = [private_marker]
        result = subprocess.CompletedProcess(['synthetic'], 0, json.dumps(status), '')
        with isolated_doctor(result=result):
            _, report = invoke()
        self.assertNotIn(private_marker, json.dumps(report))
        self.assertTrue(any('attention' in item.lower() for item in report['attention']))

    def test_invalid_restore_receipt_blocks(self):
        receipt = {'schema': 1, 'tested_at': datetime.now(timezone.utc).isoformat(),
                   'source_sha256': 'bad', 'restored_sha256': 'different', 'bytes': 0, 'restore_opened': False}
        with isolated_doctor() as (root, _):
            path = root / 'synthetic-receipt.json'
            path.write_text(json.dumps(receipt), encoding='utf-8')
            rc, report = invoke('--restore-receipt', path)
        self.assertNotEqual(rc, 0)
        self.assertEqual(report['overall'], 'BLOCKED')
        self.assertEqual(report['restore_receipt']['state'], 'BLOCKED')

    def test_healthy_child_does_not_imply_running_cloud_or_main_audit(self):
        child = synthetic_status()
        child.update(overall='HEALTHY', attention=[])
        child['laptop'] = {'state': 'HEALTHY'}
        child['toonbaazi'] = {'release_ready': True}
        result = subprocess.CompletedProcess(['synthetic'], 0, json.dumps(child), '')
        with isolated_doctor(result) as (_, _run):
            rc, report = invoke()
        self.assertEqual(rc, 0)  # legacy report generation succeeded, not a cloud-health pass
        self.assertEqual(report['overall'], 'ATTENTION')
        self.assertEqual(report['automation_evidence']['overall'], 'BLOCKED')
        self.assertEqual(report['automation_evidence']['main_audit']['live_execution'], 'UNVERIFIED')
        self.assertFalse(report['automation_evidence']['continuous_monitoring_verified'])

    def test_failed_or_timed_out_status_never_reuses_a_stale_report(self):
        result = subprocess.CompletedProcess(['synthetic'], 1, json.dumps(synthetic_status()), '')
        cases = ((result, None), (None, subprocess.TimeoutExpired('synthetic', 60)),
                 (None, OSError('synthetic failure')))
        for response, error in cases:
            with self.subTest(error=type(error).__name__), isolated_doctor(response, error) as (root, _):
                stale = root / 'reports/owner-status.json'
                stale.parent.mkdir(parents=True)
                stale.write_text(json.dumps(synthetic_status()), encoding='utf-8')
                before = stale.read_bytes()
                rc, report = invoke()
                self.assertEqual(rc, 1)
                self.assertEqual(report['overall'], 'BLOCKED')
                self.assertEqual(report['owner_status'], 'BLOCKED')
                self.assertFalse(report['safe_healing']['owner_status_generation_succeeded'])
                self.assertEqual(stale.read_bytes(), before)

    def test_doctor_report_regeneration_is_atomic_per_file_and_refuses_linked_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            owner_doctor.write_doctor_reports(root, b'{"version":1}\n', b'version 1\n')
            reports = root / 'reports'
            self.assertEqual((reports / 'owner-doctor.json').read_bytes(), b'{"version":1}\n')
            self.assertEqual((reports / 'owner-doctor.txt').read_bytes(), b'version 1\n')
            owner_doctor.write_doctor_reports(root, b'{"version":2}\n', b'version 2\n')
            self.assertEqual((reports / 'owner-doctor.json').read_bytes(), b'{"version":2}\n')
            self.assertEqual((reports / 'owner-doctor.txt').read_bytes(), b'version 2\n')
            self.assertFalse(list(reports.glob('.doctor-*.tmp')))
            sentinel = root / 'unrelated-synthetic-file'
            sentinel.write_bytes(b'must not change')
            target = reports / 'owner-doctor.json'
            target.unlink()
            target.symlink_to(sentinel)
            with self.assertRaises(ValueError):
                owner_doctor.write_doctor_reports(root, b'new', b'new')
            self.assertEqual(sentinel.read_bytes(), b'must not change')
            self.assertEqual((reports / 'owner-doctor.txt').read_bytes(), b'version 2\n')
            self.assertTrue(target.is_symlink())
            target.unlink()
            os.link(sentinel, target)
            with self.assertRaises(ValueError):
                owner_doctor.write_doctor_reports(root, b'new', b'new')
            self.assertEqual(sentinel.read_bytes(), b'must not change')
            self.assertEqual((reports / 'owner-doctor.txt').read_bytes(), b'version 2\n')
            self.assertFalse(list(reports.glob('.doctor-*.tmp')))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unrelated = root / 'unrelated-synthetic-directory'
            unrelated.mkdir()
            (root / 'reports').symlink_to(unrelated, target_is_directory=True)
            with self.assertRaises(ValueError):
                owner_doctor.write_doctor_reports(root, b'new json', b'new text')
            self.assertEqual(list(unrelated.iterdir()), [])

    def test_report_readback_mismatch_fails_without_replacing_existing_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            owner_doctor.write_doctor_reports(root, b'old json', b'old text')
            reports = root / 'reports'
            with patch.object(owner_doctor.os, 'read', side_effect=[b'wrong', b'']):
                with self.assertRaises(ValueError):
                    owner_doctor.write_doctor_reports(root, b'new json', b'new text')
            self.assertEqual((reports / 'owner-doctor.json').read_bytes(), b'old json')
            self.assertEqual((reports / 'owner-doctor.txt').read_bytes(), b'old text')
            self.assertFalse(list(reports.glob('.doctor-*.tmp')))

    def test_doctor_returns_blocked_when_derived_report_target_is_unsafe(self):
        with isolated_doctor() as (root, _):
            reports = root / 'reports'
            reports.mkdir()
            sentinel = root / 'unrelated-synthetic-file'
            sentinel.write_bytes(b'unchanged')
            (reports / 'owner-doctor.json').symlink_to(sentinel)
            rc, report = invoke()
            self.assertEqual(rc, 1)
            self.assertEqual(report['overall'], 'BLOCKED')
            self.assertIn('safe doctor report regeneration failed', report['failures'])
            self.assertEqual(sentinel.read_bytes(), b'unchanged')
            self.assertFalse((reports / 'owner-doctor.txt').exists())

    def test_status_subprocess_has_real_time_and_output_limits(self):
        if os.name != 'posix':
            self.skipTest('bounded process-group capture requires POSIX')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def run(code, *, timeout=2, limit=1024):
                return owner_doctor.run_bounded_owner_status(
                    [sys.executable, '-c', code], root, timeout_seconds=timeout, max_bytes=limit)
            result = run('import sys; sys.stdout.write("x" * 8)', limit=8)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, 'x' * 8)
            result = run('import sys; print(sys.stdin.read() == "")')
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout.strip(), 'True')
            self.assertIsNone(run('import sys; sys.stdout.write("x" * 1025)'))
            self.assertIsNone(run('import sys; sys.stdout.buffer.write(bytes([255]))'))
            self.assertIsNone(run('import time; time.sleep(5)', timeout=0.15))
            result = run('import sys; sys.exit(3)')
            self.assertEqual(result.returncode, 3)
            self.assertTrue(owner_doctor.generated_owner_status(result)[1])
            self.assertIsNone(run('print(1)', timeout=float('nan')))

    def test_status_output_must_be_bounded_consistent_json(self):
        valid = json.dumps(synthetic_status())
        invalid = ('{}', valid + ' garbage', valid.replace('"overall": "ATTENTION"',
                   '"overall": "ATTENTION", "overall": "HEALTHY"'),
                   valid.replace('"release_ready": false', '"release_ready": NaN'),
                   'x' * (owner_doctor.MAX_STATUS_CHARS + 1))
        for value in invalid:
            with self.subTest(length=len(value)):
                result = subprocess.CompletedProcess(['synthetic'], 0, value, '')
                status, failures = owner_doctor.generated_owner_status(result)
                self.assertEqual(status['overall'], 'BLOCKED')
                self.assertTrue(failures)
                self.assertNotIn(value[:30], json.dumps(failures))
        status, failures = owner_doctor.generated_owner_status(subprocess.CompletedProcess(['synthetic'], 0, valid, ''))
        self.assertEqual(status['overall'], 'ATTENTION')
        self.assertEqual(failures, [])

    def test_scoped_preflight_reports_static_pause_and_never_runs_legacy_or_writes(self):
        with isolated_doctor(side_effect=AssertionError('legacy subprocess must not run')) as (root, run):
            with patch.object(owner_doctor, 'validate_restore_receipt', side_effect=AssertionError('no state reads')):
                before = (root / '.github/workflows/control-plane.yml').read_bytes()
                rc, report = invoke('--scoped-preflight')
                self.assertEqual(before, (root / '.github/workflows/control-plane.yml').read_bytes())
                self.assertFalse((root / 'reports').exists())
                run.assert_not_called()
        self.assertEqual(rc, 1)
        self.assertEqual(report['overall'], 'BLOCKED')
        self.assertTrue(report['main_audit']['six_hour_schedule_configured'])
        self.assertTrue(report['main_audit']['pre_checkout_pause_guard_observed'])
        self.assertEqual(report['main_audit']['live_execution'], 'UNVERIFIED')
        self.assertFalse(report['continuous_monitoring_verified'])
        self.assertFalse(report['protected_or_historical_reads_authorized'])
        self.assertFalse(report['repair_performed'])

    def test_changed_or_missing_guard_is_never_called_running(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        variants = (workflow.replace('Full main audit paused before checkout', 'removed guard'),
                    workflow.replace('  audit:\n', '  other_job:\n'), '',
                    workflow.replace('    - cron: "17 */6 * * *"', '    - cron: "0 0 * * *"'))
        for changed in variants:
            with self.subTest(length=len(changed)):
                report = owner_doctor.scoped_preflight_report(changed)
                self.assertEqual(report['overall'], 'BLOCKED')
                self.assertEqual(report['main_audit']['live_execution'], 'UNVERIFIED')
                self.assertFalse(report['continuous_monitoring_verified'])
        self.assertFalse(owner_doctor.scoped_preflight_report(variants[0])['main_audit']['pre_checkout_pause_guard_observed'])
        self.assertFalse(owner_doctor.scoped_preflight_report(variants[3])['main_audit']['six_hour_schedule_configured'])

    def test_scoped_preflight_refuses_optional_private_input_flags(self):
        with isolated_doctor(side_effect=AssertionError('legacy subprocess must not run')) as (root, run):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as result:
                invoke('--scoped-preflight', '--restore-receipt', root / 'private-synthetic.json')
            self.assertEqual(result.exception.code, 2)
            self.assertFalse((root / 'reports').exists())
            run.assert_not_called()

    def test_scoped_workflow_rejects_symlinks_hardlinks_and_oversized_files(self):
        if not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
            self.skipTest('safe directory-fd reads unavailable')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = root / '.github/workflows'
            parent.mkdir(parents=True)
            workflow = parent / 'control-plane.yml'
            workflow.write_text('synthetic workflow\n')
            self.assertEqual(owner_doctor.read_scoped_workflow(root), 'synthetic workflow\n')
            workflow.unlink()
            external = root / 'not-the-workflow'
            external.write_text('unrelated synthetic data')
            workflow.symlink_to(external)
            with self.assertRaises(ValueError):
                owner_doctor.read_scoped_workflow(root)
            workflow.unlink()
            os.link(external, workflow)
            with self.assertRaises(ValueError):
                owner_doctor.read_scoped_workflow(root)
            workflow.unlink()
            workflow.write_bytes(b'x' * (owner_doctor.MAX_WORKFLOW_BYTES + 1))
            with self.assertRaises(ValueError):
                owner_doctor.read_scoped_workflow(root)
            workflow.unlink()
            workflow.write_bytes(b'\xff')
            with self.assertRaises(ValueError):
                owner_doctor.read_scoped_workflow(root)
            workflow.unlink()
            parent.rmdir()
            parent.symlink_to(root, target_is_directory=True)
            with self.assertRaises(ValueError):
                owner_doctor.read_scoped_workflow(root)

    def test_scoped_workflow_changed_during_read_fails_closed(self):
        if not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
            self.skipTest('safe workflow reads require POSIX directory-fd operations')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / '.github/workflows/control-plane.yml'
            path.parent.mkdir(parents=True)
            path.write_bytes(b'synthetic A\n')
            real_read = os.read
            changed = False
            def read_and_modify(fd, count):
                nonlocal changed
                data = real_read(fd, count)
                if data and not changed:
                    changed = True
                    path.write_bytes(b'synthetic B\n')
                return data
            with patch.object(owner_doctor.os, 'read', side_effect=read_and_modify):
                with self.assertRaises(ValueError):
                    owner_doctor.read_scoped_workflow(root)
            self.assertTrue(changed)
            self.assertEqual(path.read_bytes(), b'synthetic B\n')

    def test_pinned_samples_hash_actual_bytes_without_claiming_provenance(self):
        pins, samples = samples_and_pins()
        originals = copy.deepcopy((pins, samples))
        report = owner_doctor.audit_pinned_samples(pins, samples)
        self.assertEqual(report['state'], 'MATCHED_PINS')
        self.assertEqual(set(report['provider_results'].values()), {'MATCH'})
        self.assertFalse(report['provider_origin_authenticated'])
        self.assertFalse(report['pin_authority_verified'])
        self.assertFalse(report['freshness_or_continuous_monitoring_verified'])
        self.assertFalse(report['repair_performed'])
        self.assertEqual((pins, samples), originals)
        encoded = json.dumps(report)
        for provider in owner_doctor.PROVIDERS:
            self.assertNotIn(samples[provider]['resource_id'], encoded)
            self.assertNotIn(pins[provider]['sha256'], encoded)
            self.assertNotIn(samples[provider]['content'].decode(), encoded)

    def test_pinned_sample_audit_fails_closed_on_missing_identity_version_and_bytes(self):
        cases = ('missing', 'id', 'revision', 'size', 'hash', 'sample_type', 'oversized',
                 'invalid_pin', 'bool_size', 'extra_provider', 'extra_sample_field')
        expected = {'missing': 'MISSING', 'id': 'IDENTITY_MISMATCH', 'revision': 'REVISION_MISMATCH',
                    'size': 'SIZE_MISMATCH', 'hash': 'HASH_MISMATCH', 'sample_type': 'INVALID_SAMPLE',
                    'oversized': 'INVALID_SAMPLE', 'invalid_pin': 'INVALID_PIN', 'bool_size': 'INVALID_PIN',
                    'extra_provider': 'INVALID_INPUT', 'extra_sample_field': 'INVALID_SAMPLE'}
        for case in cases:
            with self.subTest(case=case):
                pins, samples = samples_and_pins()
                sample = samples['dropbox']
                if case == 'missing': del samples['dropbox']
                elif case == 'id': sample['resource_id'] = 'different'
                elif case == 'revision': sample['revision'] = 'different'
                elif case == 'size': sample['content'] += b'x'
                elif case == 'hash': sample['content'] = b'x' * len(sample['content'])
                elif case == 'sample_type': sample['content'] = bytearray(sample['content'])
                elif case == 'oversized': sample['content'] = b'x' * (owner_doctor.MAX_SAMPLE_BYTES + 1)
                elif case == 'invalid_pin': pins['dropbox']['sha256'] = 'bad'
                elif case == 'bool_size': pins['dropbox']['size'] = True
                elif case == 'extra_provider': samples['unexpected'] = sample
                elif case == 'extra_sample_field': sample['unreviewed'] = 'x'
                report = owner_doctor.audit_pinned_samples(pins, samples)
                self.assertEqual(report['state'], 'BLOCKED')
                self.assertEqual(report['provider_results']['dropbox'], expected[case])
                self.assertFalse(report['repair_performed'])


if __name__ == '__main__':
    unittest.main()
