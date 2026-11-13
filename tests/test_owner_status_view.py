import copy
import unittest
from unittest.mock import patch

from scripts import owner_control_center as center


class OwnerControlCenterTests(unittest.TestCase):
    def setUp(self):
        self.results = {
            'strict_line_progression_gate.py': {'ok': True, 'active_line': 1, 'line_2_active': False,
                'ch1_subline_mapping': {'state':'BLOCKED'}, 'derived_evidence':[{'state':'PENDING_EXTERNAL_EVIDENCE'}]},
            'canon_continuity_gate.py': {'ok': True},
            'resume_ledger_gate.py': {'ok':True, 'latest_recorded_commit':'b'*40, 'latest_recorded_ci_run_id':12,
                                      'latest_recorded_ci_result':'RECORDED_SUCCESS_NOT_LIVE_VERIFIED'},
            'laptop_wipe_readiness_gate.py': {'ok':True, 'state':'BLOCKED_EVIDENCE_INCOMPLETE', 'wipe_authorized':False, 'wipe_capability_present':False},
            'snapshot_budget_gate.py': {'ok':True},
        }

    def build(self, status='', head='a'*40):
        with patch.object(center, 'gate', side_effect=lambda name: self.results.get(name)), \
             patch.object(center, 'command', side_effect=lambda args: status if 'status' in args else '' if 'ls-files' in args else head):
            return center.build()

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

    def test_scoped_receipt_does_not_authorize_action(self):
        self.results['strict_line_progression_gate.py']['derived_evidence'] = [{'state':'VERIFIED', 'scope':'read-only owner assertion'}]
        report = self.build(); self.assertEqual(len(report['verified_scoped_evidence']), 1)
        self.assertIn('publishing', report['unauthorized']); self.assertIn('wipe', ' '.join(report['blocked']))
        self.assertIn('Confirm', report['current_owner_action'])


if __name__ == '__main__': unittest.main()
