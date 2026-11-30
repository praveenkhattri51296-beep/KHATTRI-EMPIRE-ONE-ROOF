import json
import copy
import io
from unittest.mock import patch
from contextlib import redirect_stdout
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/owner_intervention_gate.py"
POLICY = ROOT / "config/owner-intervention-budget.json"


class OwnerInterventionGateTests(unittest.TestCase):
    def test_all_lines_automate_routine_work_and_ch2_stays_last(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["project"], "ULTIMATE EXTREME GOD-TIER")
        self.assertEqual(report["lines_covered"], 7)
        self.assertEqual(report["routine_lines_automatic"], 7)
        self.assertEqual(report['measurement_scope'], 'policy_configuration_only')
        self.assertEqual(report['runtime_automation_state'], 'NOT_CHECKED')
        self.assertIs(report['live_operation_verified'], False)
        self.assertTrue(report["ch2_last"])
        self.assertFalse(report["manual_routine_work_allowed"])
        self.assertFalse(report["repeated_prompting"])
        self.assertFalse(report["secret_collection_allowed"])

    def test_existing_decision_reuse_and_no_popup_rules_are_enforced(self):
        from scripts import owner_intervention_gate as gate
        policy = json.loads(POLICY.read_text(encoding='utf-8'))
        board = json.loads(gate.BOARD.read_text(encoding='utf-8'))
        cases = []
        for field, invalid in (('routine_popups_allowed', (True, 0, None)),
                               ('unchanged_hold_prompts_allowed', (True, 0, None)),
                               ('reuse_decisions_across_sessions', (False, 1, None))):
            for value in invalid:
                doc = copy.deepcopy(policy); doc['decision_handling'][field] = value
                cases.append(doc)
        for value in (None, [], {}, 'automatic'):
            doc = copy.deepcopy(policy); doc['decision_handling'] = value; cases.append(doc)
        doc = copy.deepcopy(policy); doc['forbidden_owner_requests'].remove('recovery_key'); cases.append(doc)
        for index, doc in enumerate(cases):
            with self.subTest(index=index), patch.object(gate, '_read',
                    side_effect=[(json.dumps(doc).encode(), None), (json.dumps(board).encode(), None)]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                report = json.loads(output.getvalue())
                self.assertFalse(report['ok'])
                self.assertTrue(report['failures'])

    def test_owner_reserved_classes_cannot_disappear_with_their_references(self):
        from scripts import owner_intervention_gate as gate
        policy = json.loads(POLICY.read_text(encoding='utf-8'))
        board = json.loads(gate.BOARD.read_text(encoding='utf-8'))
        for name in policy['approval_classes']:
            doc = copy.deepcopy(policy); del doc['approval_classes'][name]
            for line in doc['lines']:
                line['owner_intervention'] = [item for item in line['owner_intervention'] if item != name]
                line['single_prompt_when_actionable'] = bool(line['owner_intervention'])
            with self.subTest(name=name), patch.object(gate, '_read',
                    side_effect=[(json.dumps(doc).encode(), None), (json.dumps(board).encode(), None)]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])
        for value in (True, 1.0):
            doc = copy.deepcopy(policy); doc['lines'][0]['order'] = value
            with self.subTest(order=value), patch.object(gate, '_read',
                    side_effect=[(json.dumps(doc).encode(), None), (json.dumps(board).encode(), None)]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_matching_policy_and_board_drift_cannot_drop_parent_work_lines(self):
        from scripts import owner_intervention_gate as gate
        policy = json.loads(POLICY.read_text())
        board = json.loads(gate.BOARD.read_text())
        for change in ('remove', 'rename', 'duplicate', 'swap'):
            doc, work = copy.deepcopy(policy), copy.deepcopy(board)
            if change == 'remove':
                doc['lines'].pop(1); work['work_lines'].pop(1)
            elif change == 'rename':
                doc['lines'][1]['name'] = work['work_lines'][1]['name'] = 'replacement line'
            elif change == 'duplicate':
                doc['lines'][1]['name'] = work['work_lines'][1]['name'] = doc['lines'][0]['name']
            else:
                for rows in (doc['lines'], work['work_lines']): rows[0], rows[1] = rows[1], rows[0]
            for index, row in enumerate(doc['lines'], 1): row['order'] = index
            with self.subTest(change=change), patch.object(gate, '_read',
                    side_effect=[(json.dumps(doc).encode(), None), (json.dumps(work).encode(), None)]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                report = json.loads(output.getvalue())
                self.assertIn('parent work-line sequence drift', report['failures'])
                self.assertIs(report['live_operation_verified'], False)

    def test_malformed_policy_and_board_fail_closed_without_traceback(self):
        from scripts import owner_intervention_gate as gate
        policy = json.loads(POLICY.read_text(encoding='utf-8'))
        board = json.loads(gate.BOARD.read_text(encoding='utf-8'))
        cases = [(None, board), ([], board), (policy, None), (policy, [])]
        for field, values in (('approval_classes', (None, [], {'fixture': None})),
                              ('lines', (None, {}, [None])),
                              ('forbidden_owner_requests', (None, {}, [[]]))):
            for value in values:
                doc = copy.deepcopy(policy); doc[field] = value; cases.append((doc, board))
        for value in (None, {}, [None]):
            doc = copy.deepcopy(board); doc['work_lines'] = value; cases.append((policy, doc))
        for value in (None, {}, [[]], ['oauth_consent', 'oauth_consent']):
            doc = copy.deepcopy(policy); doc['lines'][0]['owner_intervention'] = value
            cases.append((doc, board))
        for index, (doc, work) in enumerate(cases):
            with self.subTest(index=index), patch.object(gate, '_read',
                    side_effect=[(json.dumps(doc).encode(), None), (json.dumps(work).encode(), None)]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                report = json.loads(output.getvalue())
                self.assertFalse(report['ok'])
                self.assertTrue(report['failures'])

    def test_duplicate_and_nonfinite_json_cannot_silently_replace_policy_rules(self):
        from scripts import owner_intervention_gate as gate
        policy = POLICY.read_text(encoding='utf-8')
        board = gate.BOARD.read_text(encoding='utf-8')
        variants = [policy.replace('"repeated_prompting": false',
                                  '"repeated_prompting": true, "repeated_prompting": false'),
                    policy.replace('"routine_popups_allowed": false',
                                   '"routine_popups_allowed": true, "routine_popups_allowed": false')]
        variants += [policy[:-2] + ', "extension": ' + token + '}'
                     for token in ('NaN', 'Infinity', '-Infinity', '1e9999')]
        cases = [(raw, board) for raw in variants]
        cases += [(policy, board[:-2] + ', "extension": ' + token + '}')
                  for token in ('NaN', 'Infinity', '-Infinity', '1e9999')]
        cases.append((policy, board.replace('"work_lines":', '"work_lines": [], "work_lines":', 1)))
        for index, values in enumerate(cases):
            with self.subTest(index=index), patch.object(gate, '_read',
                    side_effect=[(value.encode(), None) for value in values]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])
        doc = json.loads(policy); doc['extension'] = {'unicode': 'नमस्ते', 'zero': 0, 'nullable': None}
        with patch.object(gate, '_read',
                side_effect=[(json.dumps(doc).encode(), None), (board.encode(), None)]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(gate.main(), 0)
            self.assertTrue(json.loads(output.getvalue())['ok'])

    def test_local_read_and_decode_errors_are_fixed_diagnostics(self):
        from scripts import owner_intervention_gate as gate
        for error in (OSError('private-fixture-marker'), ValueError('private-fixture-marker'),
                      RecursionError('private-fixture-marker')):
            with self.subTest(error=type(error).__name__), patch.object(
                    gate, '_read', side_effect=error), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])
                self.assertNotIn('private-fixture-marker', output.getvalue())
                report = json.loads(output.getvalue())
                self.assertEqual(report['measurement_scope'], 'policy_configuration_only')
                self.assertEqual(report['runtime_automation_state'], 'NOT_CHECKED')
                self.assertIs(report['live_operation_verified'], False)

    def test_linked_and_oversized_policy_inputs_refuse_without_mutation(self):
        import os
        import tempfile
        from scripts import owner_intervention_gate as gate
        raw_policy = POLICY.read_bytes(); raw_board = gate.BOARD.read_bytes()
        for target in ('policy', 'board'):
            for mode in ('hardlink', 'oversized', 'ancestor-link'):
                with self.subTest(target=target, mode=mode), tempfile.TemporaryDirectory() as temp:
                    base = Path(temp); root = base / 'real'; root.mkdir()
                    policy = root / 'policy.json'; policy.write_bytes(raw_policy)
                    board = root / 'board.json'; board.write_bytes(raw_board)
                    path = policy if target == 'policy' else board
                    if mode == 'hardlink': os.link(path, base / 'second-link.json')
                    if mode == 'oversized': path.write_bytes(path.read_bytes() + b' ' * 1_000_001)
                    if mode == 'ancestor-link':
                        alias = base / 'alias'; alias.symlink_to(root, target_is_directory=True)
                        if target == 'policy': policy = alias / path.name
                        else: board = alias / path.name
                    before = path.read_bytes()
                    with patch.object(gate, 'POLICY', policy), patch.object(gate, 'BOARD', board), \
                            redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(gate.main(), 1)
                    self.assertFalse(json.loads(output.getvalue())['ok'])
                    self.assertEqual(path.read_bytes(), before)

    def test_owner_is_only_interrupted_for_non_automatable_approval_classes(self):
        policy = json.loads(POLICY.read_text(encoding="utf-8"))
        self.assertTrue(all(row["approval_only"] for row in policy["approval_classes"].values()))
        self.assertEqual(policy["lines"][1]["owner_intervention"], [])
        self.assertEqual(policy["lines"][3]["owner_intervention"], [])
        self.assertIn("passphrase", policy["forbidden_owner_requests"])
        self.assertIn("manual_test_execution", policy["forbidden_owner_requests"])
        self.assertIn("human_creative_judgment", policy["lines"][-1]["owner_intervention"])


if __name__ == "__main__":
    unittest.main()
