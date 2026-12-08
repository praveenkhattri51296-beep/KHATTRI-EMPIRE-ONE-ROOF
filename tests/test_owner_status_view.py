import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import owner_control_center as center


class OwnerControlCenterTests(unittest.TestCase):
    def setUp(self):
        self.results = {
            'strict_line_progression_gate.py': {'ok': True, 'active_line': 1, 'line_2_active': False,
                'ch1_subline_mapping': {'state':'PENDING_OWNER_CANON', 'progression_permitted':False}, 'derived_evidence':[{'state':'PENDING_EXTERNAL_EVIDENCE'}]},
            'canon_continuity_gate.py': {'ok': True},
            'resume_ledger_gate.py': {'ok':True, 'latest_recorded_commit':'b'*40, 'latest_recorded_ci_run_id':12,
                                      'latest_recorded_ci_result':'RECORDED_SUCCESS_NOT_LIVE_VERIFIED'},
            'laptop_wipe_readiness_gate.py': {'ok':True, 'state':'BLOCKED_EVIDENCE_INCOMPLETE', 'wipe_authorized':False, 'wipe_capability_present':False},
            'snapshot_budget_gate.py': {'ok':True},
            'archive_provenance_gate.py': {'ok':True, 'state':'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED'},
        }

    def build(self, status='', head='a'*40, live=False, receipt_ready=False, pr=None, branch='feature', main_audit=None, live_main_checkpoint=False):
        with patch.object(center, 'gate', side_effect=lambda name: self.results.get(name)), \
             patch.object(center, 'evaluate_ch1_control', return_value=({'readonly_control_ready': receipt_ready, 'activation_ready': False}, [])), \
             patch.object(center, 'live_pr', return_value=pr), patch.object(center, 'live_main', return_value=main_audit), \
             patch.object(center, 'command', side_effect=lambda args: status if 'status' in args else '' if 'ls-files' in args else branch if 'branch' in args else head):
            return center.build(live=live, live_main_checkpoint=live_main_checkpoint)

    def test_stale_ci_is_not_a_tick_for_current_source(self):
        report = self.build()
        self.assertTrue(report['ok']); self.assertFalse(report['ci']['applies_to_current_commit'])
        self.assertEqual(report['ci']['live_github_ci'], 'NOT_OBSERVED')
        self.assertEqual(report['verified_scoped_evidence'], [])
        self.assertIn('do not repeat OAuth', report['current_owner_action'])

    def test_dirty_worktree_and_missing_or_unsafe_gates_fail_closed(self):
        self.assertFalse(self.build(status=' M file', head='b'*40)['ci']['applies_to_current_commit'])
        for name in self.results:
            with self.subTest(name=name):
                value = self.results[name]; self.results[name] = None
                report = self.build(); self.assertFalse(report['ok']); self.assertIn('Repair', report['current_owner_action'])
                self.results[name] = value
        self.results['laptop_wipe_readiness_gate.py']['wipe_authorized'] = True
        self.assertFalse(self.build()['ok'])

    def test_skipped_line_and_forged_state_do_not_advance(self):
        original = copy.deepcopy(self.results['strict_line_progression_gate.py'])
        self.results['strict_line_progression_gate.py']['line_2_active'] = True
        self.assertFalse(self.build()['ok'])
        self.results['strict_line_progression_gate.py'] = original
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'UNSUPPORTED'}]
        self.assertFalse(self.build()['ok'])

    def test_live_ci_requires_exact_open_pr_head_and_success(self):
        value = {'url':'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/pull/12', 'state':'OPEN', 'isDraft':True,
                 'headRefOid':'a'*40, 'statusCheckRollup':[{'name':'audit','workflowName':'Creator Control Plane','status':'COMPLETED','conclusion':'SUCCESS','completedAt':'2026-11-13T00:00:00Z'}]}
        with patch.object(center, 'command', return_value=json.dumps(value)):
            self.assertEqual(center.live_pr('a'*40)['state'], 'SUCCESS')
            self.assertEqual(center.live_pr('b'*40)['state'], 'HEAD_OR_PR_MISMATCH')
        value['statusCheckRollup'][0]['name'] = 'unrelated'
        with patch.object(center, 'command', return_value=json.dumps(value)):
            self.assertEqual(center.live_pr('a'*40)['state'], 'REQUIRED_AUDIT_NOT_OBSERVED')
        value['statusCheckRollup'][0]['name'] = 'audit'
        value['statusCheckRollup'][0]['workflowName'] = 'unrelated'
        with patch.object(center, 'command', return_value=json.dumps(value)):
            self.assertEqual(center.live_pr('a'*40)['state'], 'REQUIRED_AUDIT_NOT_OBSERVED')
        value['statusCheckRollup'][0]['workflowName'] = 'Creator Control Plane'
        value['statusCheckRollup'][0]['conclusion'] = 'FAILURE'
        with patch.object(center, 'command', return_value=json.dumps(value)):
            self.assertEqual(center.live_pr('a'*40)['state'], 'BLOCKED')
        with patch.object(center, 'command', return_value=None):
            self.assertEqual(center.live_pr('a'*40)['state'], 'UNAVAILABLE')

    def test_line1_requires_receipt_control_clean_source_and_exact_ci(self):
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'VERIFIED', 'source_commit':'a'*40, 'tracked_worktree':'CLEAN_TRACKED'}]
        pr = {'state':'SUCCESS', 'url':'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/pull/12', 'head':'a'*40}
        report = self.build(live=True, receipt_ready=True, pr=pr)
        self.assertEqual(report['ch1_line_1']['state'], 'VERIFIED_READ_ONLY_OWNER_CONTROL')
        self.assertEqual(report['transition_to_line_2']['state'], 'PENDING_OWNER_CANON')
        self.assertIs(report['transition_to_line_2']['progression_permitted'], False)
        self.assertIs(report['ch1_line_1']['proves_publishing_authority'], False)
        self.assertEqual(self.build(receipt_ready=True)['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.assertEqual(self.build(live=True, receipt_ready=True, pr={'state':'PENDING'})['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.assertEqual(self.build(live=True, receipt_ready=True, pr={**pr, 'head':'b'*40})['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.results['strict_line_progression_gate.py']['derived_evidence'][0]['source_commit'] = 'b'*40
        self.assertEqual(self.build(live=True, receipt_ready=True, pr=pr)['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.results['strict_line_progression_gate.py']['derived_evidence'][0]['source_commit'] = 'a'*40
        self.assertEqual(self.build(status=' M file', live=True, receipt_ready=True, pr=pr)['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.assertEqual(self.build(live=True, receipt_ready=False, pr=pr)['ch1_line_1']['state'], 'PENDING_LOCAL_RECEIPT_OR_CONTROL')
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'PENDING_EXTERNAL_EVIDENCE'}]
        self.assertEqual(self.build(live=True, receipt_ready=True, pr=pr)['ch1_line_1']['state'], 'PENDING_LOCAL_RECEIPT_OR_CONTROL')

    def test_post_merge_main_requires_exact_successful_push_audit(self):
        sha = 'a'*40; url = 'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/actions/runs/12'
        ref = {'object': {'sha': sha}}
        repo = {'full_name': 'praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF'}
        run = {'id': 12, 'head_sha': sha, 'head_branch': 'main', 'event': 'push', 'status': 'completed', 'conclusion': 'success', 'html_url': url,
               'path': '.github/workflows/control-plane.yml', 'repository': repo, 'head_repository': repo}
        steps = [{'name': n, 'status':'completed', 'conclusion':'success'} for n in ('Tests', 'Strict progression and scoped evidence view')]
        detail = {'databaseId':12, 'headSha':sha, 'event':'push', 'status':'completed', 'conclusion':'success', 'url':url,
                  'jobs':[{'name':'audit','status':'completed','conclusion':'success','steps':steps}]}
        def execute(run_value=run, detail_value=detail, ref_values=None):
            refs = iter(ref_values or [ref, ref])
            def command(args):
                if 'git/ref/heads/main' in ' '.join(args): return json.dumps(next(refs))
                if 'actions/workflows/' in ' '.join(args): return json.dumps({'workflow_runs': [] if run_value is None else [run_value]})
                if args[:3] == ['gh', 'run', 'view']: return json.dumps(detail_value)
                return None
            with patch.object(center, 'command', side_effect=command): return center.live_main(sha)
        self.assertEqual(execute()['state'], 'SUCCESS')
        self.assertEqual(execute(run_value=None)['state'], 'PENDING_MAIN_AUDIT')
        self.assertEqual(execute(run_value={**run, 'status':'in_progress', 'conclusion':None})['state'], 'PENDING_MAIN_AUDIT')
        self.assertEqual(execute(run_value={**run, 'conclusion':'failure'})['state'], 'BLOCKED_MAIN_AUDIT')
        for change in ({'event':'pull_request'}, {'head_branch':'other'}, {'head_sha':'b'*40}, {'html_url':'https://example.invalid/run'}, {'id':True},
                       {'path':'.github/workflows/other.yml'}, {'repository':{'full_name':'other/repo'}}, {'head_repository':None}):
            with self.subTest(change=change): self.assertEqual(execute(run_value={**run, **change})['state'], 'UNAVAILABLE')
        self.assertEqual(execute(detail_value={**detail, 'headSha':'b'*40})['state'], 'UNAVAILABLE')
        missing = copy.deepcopy(detail); missing['jobs'][0]['steps'].pop()
        self.assertEqual(execute(detail_value=missing)['state'], 'REQUIRED_AUDIT_NOT_OBSERVED')
        failed = copy.deepcopy(detail); failed['jobs'][0]['conclusion'] = 'failure'
        self.assertEqual(execute(detail_value=failed)['state'], 'BLOCKED_MAIN_AUDIT')
        self.assertEqual(execute(ref_values=[ref, {'object':{'sha':'b'*40}}])['state'], 'MAIN_HEAD_MISMATCH')
        self.assertEqual(execute(ref_values=[{'object':{'sha':'b'*40}}])['state'], 'MAIN_HEAD_MISMATCH')

    def test_workflow_runs_same_audit_on_main_push(self):
        workflow = (center.ROOT / '.github/workflows/control-plane.yml').read_text()
        self.assertIn('  push:\n    branches: [main]\n', workflow)
        self.assertIn('  pull_request:\n', workflow)
        self.assertIn('      - name: Tests\n', workflow)
        self.assertIn('      - name: Strict progression and scoped evidence view\n', workflow)

    def test_main_and_pr_ci_cannot_substitute_for_each_other(self):
        sha = 'a'*40
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'VERIFIED', 'source_commit':sha, 'tracked_worktree':'CLEAN_TRACKED'}]
        result = {'state':'SUCCESS', 'head':sha, 'url':'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/actions/runs/12'}
        report = self.build(branch='main', live=True, receipt_ready=True, main_audit=result)
        self.assertEqual(report['ch1_line_1']['state'], 'VERIFIED_READ_ONLY_OWNER_CONTROL')
        self.assertEqual(report['ci']['live_ci_source'], 'MAIN_PUSH_AUDIT')
        self.assertEqual(report['transition_to_line_2']['state'], 'PENDING_OWNER_CANON')
        self.assertEqual(self.build(branch='main', live=True, receipt_ready=True, pr=result, main_audit=None)['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.assertEqual(self.build(branch='feature', live=True, receipt_ready=True, main_audit=result, pr=None)['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.assertEqual(self.build(branch='main', status=' M f', live=True, receipt_ready=True, main_audit=result)['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')

    def test_owner_view_does_not_emit_private_archive_identifiers_or_hashes(self):
        self.results['archive_provenance_gate.py']['archive'] = {'drive_file_id':'synthetic-private-file-id', 'sha256':'9'*64}
        report = self.build()
        self.assertTrue(report['ok'])
        self.assertNotIn('synthetic-private-file-id', json.dumps(report))
        self.assertNotIn('9'*64, json.dumps(report))
        self.assertFalse(report['archive_provenance']['restore_verified'])
        self.results['archive_provenance_gate.py']['state'] = 'FORGED_CURRENT_RESTORE'
        report = self.build()
        self.assertFalse(report['ok'])
        self.assertEqual(report['archive_provenance']['state'], 'BLOCKED')

    def test_export_is_bounded_private_metadata_free_and_fails_if_inputs_blocked(self):
        report = self.build()
        report['archive_provenance']['archive'] = {'drive_file_id': 'synthetic-private-file-id', 'sha256': '9'*64}
        report['verified_scoped_evidence'] = [{'private_receipt': 'synthetic-private-receipt', 'source_commit': 'a'*40}]
        with patch.object(center, 'export_commit_abbrev', side_effect=lambda sha: sha[:12] if sha else None):
            exported = center.continuity_export(report)
        self.assertTrue(exported['ok']); self.assertEqual(exported['format'], 'OWNER_CONTINUITY_EXPORT_V2')
        self.assertEqual(len(exported['canon_baseline']), 14)
        for forbidden in ('synthetic-private-file-id', 'synthetic-private-receipt', 'drive_file_id', '9'*64, 'a'*40, 'b'*40):
            self.assertNotIn(forbidden, json.dumps(exported))
        self.assertEqual(exported['status']['source_commit_abbrev'], 'a'*12)
        self.assertEqual(exported['status']['archive_provenance_state'], 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED')
        self.assertFalse(exported['status']['line_2_permitted'])
        self.assertTrue(any('not a reason to repeat OAuth' in rule for rule in exported['owner_rules']))
        report['ok'] = False; self.assertFalse(center.continuity_export(report)['ok'])

    def test_export_counts_future_proposals_without_copying_values_and_rejects_ambiguity(self):
        report = self.build()
        registry = json.loads((center.ROOT / 'config/canon-continuity-registry.json').read_text())
        registry['future_intake'] = [{'id':'synthetic_private_id', 'category':'idea', 'status':'pending',
                                      'statement':'synthetic private text'}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); path = root / 'config/canon-continuity-registry.json'
            path.parent.mkdir(parents=True); path.write_text(json.dumps(registry))
            with patch.object(center, 'ROOT', root), \
                 patch.object(center, 'export_commit_abbrev', side_effect=lambda value: value[:12] if value else None):
                result = center.continuity_export(report)
                self.assertTrue(result['ok']); self.assertEqual(result['future_proposal_count'], 1)
                self.assertNotIn('synthetic_private_id', json.dumps(result))
                self.assertNotIn('synthetic private text', json.dumps(result))
                registry['future_intake'][0]['id'] = 'invalid identifier!'
                path.write_text(json.dumps(registry))
                self.assertFalse(center.continuity_export(report)['ok'])
                path.write_text(path.read_text().replace('"future_intake":', '"future_intake": [], "future_intake":', 1))
                self.assertFalse(center.continuity_export(report)['ok'])

    def test_export_rejects_ambiguous_git_prefixes_and_overstated_claims(self):
        sha = 'a'*40
        with patch.object(center, 'command', return_value=sha):
            self.assertEqual(center.export_commit_abbrev(sha), sha[:12])
        with patch.object(center, 'command', return_value='b'*40), self.assertRaises(ValueError):
            center.export_commit_abbrev(sha)
        with self.assertRaises(ValueError):
            center.export_commit_abbrev('not-a-commit')
        report = self.build()
        report['recorded_main_checkpoint'].update({'state':'PENDING_MAIN_AUDIT', 'matches_clean_worktree':True})
        with patch.object(center, 'export_commit_abbrev', side_effect=lambda value: value[:12] if value else None):
            self.assertFalse(center.continuity_export(report)['ok'])

    def test_recorded_main_checkpoint_never_substitutes_for_feature_branch_ci(self):
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'VERIFIED', 'source_commit':'a'*40, 'tracked_worktree':'CLEAN_TRACKED'}]
        main = {'state':'SUCCESS', 'head':'b'*40, 'source':'MAIN_PUSH_AUDIT', 'run_id':12,
                'url':'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/actions/runs/12'}
        report = self.build(live_main_checkpoint=True, main_audit=main, receipt_ready=True)
        self.assertEqual(report['recorded_main_checkpoint']['state'], 'SUCCESS')
        self.assertFalse(report['recorded_main_checkpoint']['matches_clean_worktree'])
        self.assertFalse(report['recorded_main_checkpoint']['attests_feature_branch_ci'])
        self.assertEqual(report['ci']['live_github_ci'], 'NOT_OBSERVED')
        self.assertIn('--live-main-checkpoint', report['limitations'][0])
        self.assertEqual(report['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        self.results['strict_line_progression_gate.py']['derived_evidence'][0]['source_commit'] = 'b'*40
        same_head = self.build(head='b'*40, live_main_checkpoint=True, main_audit=main, receipt_ready=True)
        self.assertTrue(same_head['recorded_main_checkpoint']['matches_clean_worktree'])
        self.assertFalse(same_head['recorded_main_checkpoint']['attests_feature_branch_ci'])
        self.assertEqual(same_head['ci']['live_github_ci'], 'NOT_OBSERVED')
        self.assertEqual(same_head['ch1_line_1']['state'], 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE')
        for bad in ({**main, 'head':'a'*40}, {**main, 'source':'OPEN_PR_CHECKS'}, {**main, 'run_id':True},
                    {**main, 'url':'https://example.invalid/run'}):
            with self.subTest():
                self.assertEqual(self.build(live_main_checkpoint=True, main_audit=bad)['recorded_main_checkpoint']['state'], 'UNAVAILABLE')
        mismatch = {**main, 'state':'MAIN_HEAD_MISMATCH'}
        self.assertEqual(self.build(live_main_checkpoint=True, main_audit=mismatch)['recorded_main_checkpoint']['state'], 'MAIN_HEAD_MISMATCH')

    def test_scoped_receipt_does_not_authorize_action(self):
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'VERIFIED', 'scope':'read-only owner assertion'}]
        report = self.build(); self.assertEqual(len(report['verified_scoped_evidence']), 1)
        self.assertIn('publishing', report['unauthorized']); self.assertIn('wipe', ' '.join(report['blocked']))
        self.assertIn('Line 2', report['current_owner_action'])


if __name__ == '__main__': unittest.main()
