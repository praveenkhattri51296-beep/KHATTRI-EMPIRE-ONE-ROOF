import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import ultimate_status


def synthetic_doctor(**overrides):
    result = {
        'version': 1,
        'overall': 'ATTENTION',
        'failures': [],
        'checks': {'six_hour_schedule': True},
        'automation_evidence': {'continuous_monitoring_verified': False,
                                'main_audit': {'six_hour_schedule_configured': True}},
        'restore_receipt': {'state': 'UNVERIFIED', 'provider_or_restore_authenticated': False},
        'boundaries': {'cloud_mutation': None},
    }
    result.update(overrides)
    return result


def invoke_synthetic(doctor_result, child_results=None, unsafe_report_target=None, real_children=False):
    """Run only mocked child checks and non-personal synthetic evidence."""
    with tempfile.TemporaryDirectory(prefix='ultimate-synthetic-') as directory:
        root = Path(directory)
        reports = root / 'reports'
        reports.mkdir()
        # Fabricated stale all-green files must never be read or trusted.
        (reports / 'owner-doctor.json').write_text(json.dumps(synthetic_doctor(
            overall='HEALTHY', restore_receipt={'state': 'VERIFIED'})), encoding='utf-8')
        (reports / 'ch1-control-gate.json').write_text(json.dumps(
            {'readonly_control_ready': True, 'activation_ready': True, 'failures': []}), encoding='utf-8')
        sentinel = root / 'unrelated-synthetic-data'
        sentinel.write_bytes(b'original synthetic sentinel')
        if unsafe_report_target:
            kind, filename = unsafe_report_target
            target = reports / filename
            if kind == 'symlink':
                target.symlink_to(sentinel)
            elif kind == 'hardlink':
                os.link(sentinel, target)
            else:
                raise AssertionError('unknown synthetic unsafe-target case')
        fake_inputs = {
            'config/ultimate-extreme-god-tier.json': {'name': 'ULTIMATE EXTREME GOD-TIER'},
            'reports/hygiene-gate.json': {'ok': True, 'evidence': {
                'unknown_zip_packages': [], 'retired_paths_present': [], 'pipeline_registry_safe': True}},
            'reports/agent-guard.json': {'ok': True},
            'reports/production-gate.json': {
                'failures': [], 'release_ready': False,
                'counts': {'verified': 0, 'pending': 7, 'blocked': 0},
                'receipts': {name: {'state': 'PENDING', 'present': False, 'passed': False}
                             for name in ultimate_status.EXPECTED_PRODUCTION_RECEIPTS}},
            'reports/evidence-readiness.json': {'ok': True, 'verified_receipts': 0},
            'reports/animatic-preflight.json': {
                'ok': True, 'animatic_exists': False, 'shots': 30, 'dialogue_cues': 53,
                'scratch_dialogue_timing_valid': True, 'timing_pressure_shots': 0,
                'asset_requirements': 52, 'asset_production_board_valid': True,
                'asset_priority_counts': {'P0': 21, 'P1': 15, 'P2': 16},
                'scratch_subtitles_valid': True, 'scratch_subtitle_events': 62},
            'reports/packaging-preflight.json': {'ok': True, 'audience_sample_exists': False,
                                                 'title_candidates': 6, 'thumbnail_candidates': 4,
                                                 'owner_approved': False},
            'reports/design-brief-preflight.json': {'ok': True, 'assets_created': False, 'briefs': 21},
            'reports/ep01-active-preflight.json': {
                'ok': True, 'prior_versions_preserved': True, 'release_ready': False,
                'runtime_seconds': 510, 'scenes': 14, 'shots': 42, 'cues': 47,
                'timing_pressure_shots': 0, 'final_story_approved': False},
            'reports/team-scorecard.json': {'ok': True, 'governance_readiness_score': 100,
                                            'team_execution_score': None},
            'reports/ch1-control-gate.json': {'failures': [], 'readonly_control_ready': False,
                                               'activation_ready': False, 'checks': {
                'handle_config': {'state': 'PASS'}, 'branding_integrity': {'state': 'PASS'},
                'verifier_package_integrity': {'state': 'PASS'},
                'owner_identity_receipt': {'state': 'UNVERIFIED'}}},
            'reports/owner-status.json': {'overall': 'ATTENTION', 'failures': [],
                                          'toonbaazi': {'source_retirement_authorized': False},
                                          'finance_and_trading': {}},
            'config/pipeline-registry.json': {'current_workflows': {}},
            'config/autonomy-engineering.json': {},
            'toonbaazi/production/reality-check-board.json': {'scorecard': {'maximum': 100}, 'release_ready': False},
            'state/cloud-security-incidents.json': {'incidents': []},
            'state/drive-time-verification.json': {},
            'state/legacy-data-disposition.json': {},
            'state/security-control-center.json': {},
            'toonbaazi/production/completeness-matrix.json': {'capabilities': [
                {'id': 'ep01_long_form_production_package', 'state': 'implemented'}]},
            'toonbaazi/production/episodes/tb-s01e01/dialogue-cues-v1.json': {
                'cue_count': 53, 'scenes': 10,
                'cues': [{'recording_state': 'not_recorded', 'rights_state': 'unverified'} for _ in range(53)]},
            'toonbaazi/production/episodes/tb-s01e01/source-compatibility.json': {
                'decision': 'foundation_only_not_direct_render_input',
                'compatibility': {'old_voice_clips_directly_reusable': False}},
        }

        def load(path):
            key = path.relative_to(root).as_posix()
            if key.startswith('reports/'):
                raise AssertionError('must never use a stale generated report')
            return fake_inputs[key]

        child_reports = {
            'hygiene_gate.py': 'reports/hygiene-gate.json',
            'agent_guard.py': 'reports/agent-guard.json',
            'production_gate.py': 'reports/production-gate.json',
            'evidence_readiness.py': 'reports/evidence-readiness.json',
            'animatic_preflight.py': 'reports/animatic-preflight.json',
            'packaging_preflight.py': 'reports/packaging-preflight.json',
            'design_brief_preflight.py': 'reports/design-brief-preflight.json',
            'ep01_active_preflight.py': 'reports/ep01-active-preflight.json',
            'team_scorecard.py': 'reports/team-scorecard.json',
            'ch1_control_gate.py': 'reports/ch1-control-gate.json',
            'owner_status.py': 'reports/owner-status.json',
        }

        def run(command):
            name = Path(command[1]).name
            if name == 'owner_doctor.py':
                return doctor_result
            if child_results and name in child_results:
                return child_results[name]
            if name == 'toonbaazi_validate.py':
                return True, 'private synthetic child stdout'
            return True, json.dumps(fake_inputs[child_reports[name]])

        if real_children:
            scripts = root / 'scripts'
            scripts.mkdir()
            for name in (*child_reports, 'owner_doctor.py', 'toonbaazi_validate.py'):
                success, output = run([sys.executable, str(scripts / name)])
                (scripts / name).write_text(
                    'import sys\nsys.stdout.write(' + repr(output) + ')\nsys.exit(' +
                    ('0' if success is True else '1') + ')\n', encoding='utf-8')
        run_impl = ultimate_status.run if real_children else run
        env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(root), 'TMPDIR': str(root),
               'PYTHONDONTWRITEBYTECODE': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_NO_LAZY_FETCH': '1'}
        stdout = io.StringIO()
        with patch.object(ultimate_status, 'ROOT', root), \
             patch.object(ultimate_status, 'REPORT', reports / 'ultimate-status.json'), \
             patch.object(ultimate_status, 'TEXT', reports / 'ultimate-status.txt'), \
             patch.object(ultimate_status, 'load', side_effect=load), \
             patch.object(ultimate_status, 'run', side_effect=run_impl), \
             patch.dict(os.environ, env, clear=True), \
             contextlib.redirect_stdout(stdout):
            code = ultimate_status.main()
        report = json.loads(stdout.getvalue())
        if unsafe_report_target and sentinel.read_bytes() != b'original synthetic sentinel':
            raise AssertionError('unsafe linked output changed unrelated data')
        text_path = reports / 'ultimate-status.txt'
        text = text_path.read_text(encoding='utf-8') if text_path.is_file() else ''
        return code, report, text


class UltimateDoctorFreshnessTests(unittest.TestCase):
    def test_child_capture_is_bounded_and_hides_failure_output(self):
        if os.name != 'posix':
            self.skipTest('bounded subprocess capture requires POSIX')
        with tempfile.TemporaryDirectory(prefix='ultimate-child-synthetic-') as directory:
            env = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1'}
            with patch.object(ultimate_status, 'ROOT', Path(directory)), patch.dict(os.environ, env, clear=True):
                self.assertEqual(ultimate_status.run([sys.executable, '-c', 'print("synthetic")']), (True, 'synthetic'))
                self.assertEqual(ultimate_status.run([sys.executable, '-c',
                    'import sys; print("private synthetic failure"); sys.exit(2)']), (False, ''))
                self.assertEqual(ultimate_status.run([sys.executable, '-c',
                    'import sys; sys.stdout.write("x" * 500001)']), (False, ''))
                with patch.object(ultimate_status, 'run_bounded_owner_status', return_value=None):
                    self.assertEqual(ultimate_status.run(['synthetic']), (False, ''))

    def test_failed_doctor_blocks_without_loading_stale_report(self):
        code, report, text = invoke_synthetic((False, 'private synthetic child failure'))
        self.assertEqual(code, 1)
        self.assertEqual(report['overall'], 'BLOCKED')
        self.assertFalse(report['integrity_checks']['auto_doctor'])
        self.assertFalse(report['integrity_checks']['six_hour_backend_audit'])
        self.assertFalse(report['recovery']['scoped_restore_verified'])
        self.assertNotIn('audits active', text)
        self.assertIn('audit execution UNVERIFIED', text)
        self.assertNotIn('private synthetic child failure', json.dumps(report))
        self.assertNotIn('restore is verified', report['recovery']['truth'])

    def test_fresh_self_report_does_not_prove_live_audit_or_restore(self):
        doctor = synthetic_doctor(restore_receipt={'state': 'VERIFIED', 'provider_or_restore_authenticated': True})
        code, report, text = invoke_synthetic((True, json.dumps(doctor)))
        self.assertEqual(code, 0)
        self.assertFalse(report['integrity_checks']['six_hour_backend_audit'])
        self.assertFalse(report['recovery']['scoped_restore_verified'])
        self.assertFalse(report['mission_checks']['real_restore_proven'])
        self.assertIn('audit execution UNVERIFIED', text)

    def test_ch1_local_receipt_claim_is_not_independent_live_control(self):
        local_gate = {'failures': [], 'readonly_control_ready': True, 'activation_ready': False,
                      'checks': {'owner_identity_receipt': {'state': 'PASS'}}}
        code, report, _ = invoke_synthetic((True, json.dumps(synthetic_doctor())), {
            'ch1_control_gate.py': (True, json.dumps(local_gate))})
        self.assertEqual(code, 0)
        self.assertFalse(report['ch1']['owner_control_verified'])
        self.assertTrue(report['ch1']['local_readonly_receipt_gate_passed'])
        self.assertFalse(report['mission_checks']['ch1_verified_owner_control'])

    def test_other_child_failures_never_reuse_stale_reports_or_claim_safety(self):
        doctor = synthetic_doctor(
            safe_healing={'legacy_child_side_effects_verified': True},
            boundaries={'cloud_mutation': False, 'laptop_mutation': False,
                        'money_or_trading_action': False, 'permanent_deletion': False})
        code, report, _ = invoke_synthetic((True, json.dumps(doctor)), {
            'ch1_control_gate.py': (False, 'private synthetic failure'),
            'owner_status.py': (True, '{"overall":"HEALTHY","overall":"ATTENTION"}'),
        })
        self.assertEqual(code, 1)
        self.assertEqual(report['overall'], 'BLOCKED')
        self.assertFalse(report['ch1']['owner_control_verified'])
        self.assertFalse(report['ch1']['activation_ready'])
        self.assertFalse(report['integrity_checks']['safe_mutation_boundaries'])
        self.assertIsNone(report['recovery']['archive_test_passed'])
        self.assertTrue(all(value is None for value in report['privacy'].values()))
        self.assertNotIn('private synthetic failure', json.dumps(report))
        self.assertNotIn('private synthetic child stdout', json.dumps(report))

    def test_real_synthetic_child_processes_are_bounded_and_fail_closed(self):
        if os.name != 'posix':
            self.skipTest('bounded subprocess capture requires POSIX')
        code, report, text = invoke_synthetic((True, json.dumps(synthetic_doctor())),
            {'ch1_control_gate.py': (False, 'private synthetic child failure')}, real_children=True)
        self.assertEqual(code, 1)
        self.assertEqual(report['overall'], 'BLOCKED')
        self.assertFalse(report['ch1']['owner_control_verified'])
        self.assertNotIn('private synthetic child failure', json.dumps(report))
        self.assertIn('audit execution UNVERIFIED', text)

    def test_ultimate_report_writes_refuse_symlink_and_hardlink_targets(self):
        if not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
            self.skipTest('safe derived reports require POSIX directory-fd operations')
        for kind in ('symlink', 'hardlink'):
            for name in ('ultimate-status.json', 'ultimate-status.txt'):
                with self.subTest(kind=kind, name=name):
                    code, report, _ = invoke_synthetic((True, json.dumps(synthetic_doctor())),
                                                        unsafe_report_target=(kind, name))
                    self.assertEqual(code, 1)
                    self.assertEqual(report['overall'], 'BLOCKED')
                    self.assertIn('safe ultimate report regeneration failed', report['blockers'])

    def test_receipt_milestone_uses_all_seven_and_never_exceeds_its_weight(self):
        names = ('originality-review.json', 'platform-policy-review.json', 'table-read.json',
                 'animatic-qc.json', 'rights-clearance.json', 'render-qc.json', 'owner-approval.json')
        rows = {name: {'state': 'VERIFIED', 'present': True, 'passed': True} for name in names}
        gate = {'failures': [], 'release_ready': True, 'receipts': rows,
                'counts': {'verified': 7, 'pending': 0, 'blocked': 0}}
        _, report, _ = invoke_synthetic((True, json.dumps(synthetic_doctor())), {
            'production_gate.py': (True, json.dumps(gate))})
        milestones = report['mission_milestones']['toonbaazi']
        for milestone in milestones.values():
            self.assertLessEqual(milestone['earned'], milestone['possible'])
        milestone = milestones['production_receipts']
        self.assertEqual(milestone['earned'], milestone['possible'])
        self.assertTrue(milestone['passed'])
        pending_rows = {name: dict(row) for name, row in rows.items()}
        pending_rows[names[-1]] = {'state': 'PENDING', 'present': False, 'passed': False}
        pending = dict(gate, release_ready=False, receipts=pending_rows,
                       counts={'verified': 6, 'pending': 1, 'blocked': 0})
        milestone = ultimate_status.production_receipt_milestone(pending)
        self.assertLess(milestone['earned'], milestone['possible'])
        self.assertFalse(milestone['passed'])
        wrong_count = dict(gate, counts={'verified': 6, 'pending': 1, 'blocked': 0})
        missing = dict(gate, receipts={key: value for key, value in rows.items() if key != names[0]})
        for invalid in (wrong_count, missing, {}, dict(gate, counts={'verified': True, 'pending': 0, 'blocked': 0})):
            with self.subTest(gate=invalid):
                milestone = ultimate_status.production_receipt_milestone(invalid)
                self.assertEqual(milestone['earned'], 0)
                self.assertFalse(milestone['passed'])

    def test_malformed_production_gate_cannot_pass_or_claim_release(self):
        rows = {name: {'state': 'VERIFIED', 'present': True, 'passed': True}
                for name in ultimate_status.EXPECTED_PRODUCTION_RECEIPTS}
        complete = {'failures': [], 'release_ready': True, 'receipts': rows,
                    'counts': {'verified': 7, 'pending': 0, 'blocked': 0}}
        invalid_reports = (
            {'failures': [], 'counts': {}, 'release_ready': True},
            dict(complete, counts={'verified': 6, 'pending': 1, 'blocked': 0}),
            dict(complete, counts={'verified': True, 'pending': 0, 'blocked': 0}),
            dict(complete, receipts={key: row for key, row in rows.items()
                                     if key != 'owner-approval.json'}),
            dict(complete, release_ready='true'),
        )
        for malformed in invalid_reports:
            with self.subTest(malformed=malformed):
                status = {'overall': 'ATTENTION', 'failures': [],
                          'toonbaazi': {'release_ready': True}, 'finance_and_trading': {}}
                code, report, _ = invoke_synthetic((True, json.dumps(synthetic_doctor())), {
                    'production_gate.py': (True, json.dumps(malformed)),
                    'owner_status.py': (True, json.dumps(status)),
                })
                self.assertEqual(code, 1)
                self.assertEqual(report['overall'], 'BLOCKED')
                self.assertFalse(report['integrity_checks']['production_receipt_gate'])
                self.assertFalse(report['toonbaazi']['release_ready'])
                self.assertFalse(report['mission_checks']['toonbaazi_release_ready'])
                self.assertEqual(report['mission_milestones']['toonbaazi']['production_receipts']['state'],
                                 'UNVERIFIED')

    def test_all_local_receipts_are_not_independent_final_release_proof(self):
        gate = {'failures': [], 'release_ready': True,
                'receipts': {name: {'state': 'VERIFIED', 'present': True, 'passed': True}
                             for name in ultimate_status.EXPECTED_PRODUCTION_RECEIPTS},
                'counts': {'verified': 7, 'pending': 0, 'blocked': 0}}
        status = {'overall': 'ATTENTION', 'failures': [],
                  'toonbaazi': {'release_ready': True}, 'finance_and_trading': {}}
        code, report, _ = invoke_synthetic((True, json.dumps(synthetic_doctor())), {
            'production_gate.py': (True, json.dumps(gate)),
            'owner_status.py': (True, json.dumps(status)),
        })
        self.assertEqual(code, 0)  # report generation succeeded; ATTENTION is not readiness
        self.assertEqual(report['overall'], 'ATTENTION')
        self.assertTrue(report['toonbaazi']['local_release_ready_claimed'])
        self.assertFalse(report['toonbaazi']['release_ready'])
        self.assertFalse(report['mission_checks']['toonbaazi_release_ready'])
        self.assertTrue(report['blockers'])

    def test_invalid_fresh_output_fails_closed(self):
        cases = [
            (False, json.dumps(synthetic_doctor())),
            (True, ''),
            (True, '{}'),
            (True, '{"version":1,"version":1}'),
            (True, '{"value":NaN}'),
            (True, 'x' * 1_000_001),
            (True, json.dumps(synthetic_doctor(failures=['private synthetic failure']))),
            (True, json.dumps(synthetic_doctor(overall='unexpected'))),
        ]
        for success, output in cases:
            with self.subTest(success=success, length=len(output)):
                ok, doctor = ultimate_status.doctor_report_from_invocation(success, output)
                self.assertFalse(ok)
                self.assertEqual(doctor['overall'], 'BLOCKED')
                self.assertTrue(doctor['failures'])
                self.assertNotIn('private synthetic failure', json.dumps(doctor))


if __name__ == '__main__':
    unittest.main()
