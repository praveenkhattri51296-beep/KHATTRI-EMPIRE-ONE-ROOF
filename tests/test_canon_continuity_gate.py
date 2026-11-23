import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import canon_continuity_gate as gate

ROOT = Path(__file__).resolve().parents[1]


class CanonContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        source = json.loads((ROOT / 'config/canon-continuity-registry.json').read_text())
        paths = {'config/canon-continuity-registry.json', 'config/strict-line-progression.json',
                 'toonbaazi/production/episodes/tb-s01e01/active-selection.json',
                 'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json',
                 'config/toonbaazi-channel-lock.json',
                 'toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json'} | {x['source'] for x in source['entries']}
        for rel in paths:
            dest = self.root / rel; dest.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(ROOT / rel, dest)
        self.path = self.root / 'config/canon-continuity-registry.json'; self.data = source
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        subprocess.run(['git', 'add', '.'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test' + '@' + 'example.invalid', 'commit', '-qm', 'initial'], cwd=self.root, check=True)
        self.future = {'id': 'FUTURE-IDEA-1', 'category': 'series', 'statement': 'Possible future series',
                       'status': 'DRAFT', 'source': 'OWNER_PROPOSAL_UNVERIFIED', 'version': '1',
                       'owner_approval_required_for_change': True, 'supersession_history': [], 'affected_scope': 'future'}

    def save(self):
        self.path.write_text(json.dumps(self.data))

    def test_baseline_matches_existing_contracts_without_activating_future(self):
        self.data['future_intake'] = [self.future]; self.save()
        report, failures = gate.evaluate(self.root)
        self.assertFalse(failures); self.assertFalse(report['future_activation_authorized']); self.assertEqual(report['future_records'], 1)

    def test_line1_owner_clarification_is_traceable_and_later_lines_pending(self):
        order = next(row for row in self.data['entries'] if row['id'] == 'CANON-ORDER')
        self.assertIn('Line 1 is the repository receipt lock', order['statement'])
        self.assertIn('Lines 2–5', order['statement'])
        self.assertEqual(len(order['supersession_history']), 1)
        self.assertIn('3ce00465d409a4e3b1ef9575c240a744f1548a1a23b304b83481fe39eef0a73f', order['supersession_history'][0])
        self.assertFalse(gate.evaluate(self.root)[1])

    def test_missing_duplicate_or_overwritten_baseline_fails(self):
        for mutate in ('missing', 'duplicate', 'statement'):
            with self.subTest(mutate=mutate):
                self.data = json.loads((ROOT / 'config/canon-continuity-registry.json').read_text())
                if mutate == 'missing': self.data['entries'].pop()
                if mutate == 'duplicate': self.data['entries'][1] = copy.deepcopy(self.data['entries'][0])
                if mutate == 'statement': self.data['entries'][0]['statement'] = 'rewritten history'
                self.save(); self.assertTrue(gate.evaluate(self.root)[1])

    def test_future_activation_rejected_voice_and_private_data_block(self):
        for change in ({'status':'APPROVED_CANON'}, {'status':'LOCKED_CANON'}, {'status':'VERIFIED'},
                       {'statement':'Select voice-06'}, {'statement':'contact owner' + '@' + 'example.com'}, {'id':''},
                       {'source':'approved'}, {'owner_approval_required_for_change':False}):
            with self.subTest(change=change):
                self.data['future_intake'] = [{**self.future, **change}]; self.save(); self.assertTrue(gate.evaluate(self.root)[1])
        self.data['future_intake'] = [self.future, self.future]; self.save(); self.assertTrue(gate.evaluate(self.root)[1])

    def test_conflicting_revision_reserved_activation_and_voice_reuse_fail(self):
        for rel, edit in [
            ('config/strict-line-progression.json', lambda x: x['future_intake']['instagram'].update(state='ACTIVE')),
            ('toonbaazi/production/episodes/tb-s01e01/active-selection.json', lambda x: x.update(production_revision=5)),
            ('toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json', lambda x: x['roles']['GOLU'].update(identity_voice_id='voice-06')),
        ]:
            with self.subTest(rel=rel):
                path = self.root / rel; old = path.read_bytes(); data = json.loads(old); edit(data); path.write_text(json.dumps(data))
                self.assertTrue(gate.evaluate(self.root)[1]); path.write_bytes(old)

    def test_committed_future_history_must_not_be_overwritten(self):
        self.data['future_intake'] = [self.future]; self.save()
        subprocess.run(['git', 'add', 'config/canon-continuity-registry.json'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test' + '@' + 'example.invalid', 'commit', '-qm', 'proposal'], cwd=self.root, check=True)
        self.assertFalse(gate.evaluate(self.root)[1])
        self.data['future_intake'] = []; self.save(); self.assertTrue(gate.evaluate(self.root)[1])
        self.data['future_intake'] = [{**self.future, 'statement': 'rewritten'}]; self.save(); self.assertTrue(gate.evaluate(self.root)[1])
        amendment = {**self.future, 'id': 'FUTURE-IDEA-2', 'status': 'SUPERSEDED', 'supersession_history': ['FUTURE-IDEA-1']}
        self.data['future_intake'] = [self.future, amendment]; self.save(); self.assertFalse(gate.evaluate(self.root)[1])

    def test_duplicate_json_member_and_oversize_are_rejected(self):
        self.path.write_text('{"schema_version":1,"schema_version":1}')
        self.assertTrue(gate.evaluate(self.root)[1])
        self.path.write_bytes(b'x' * (gate.MAX_BYTES + 1)); self.assertTrue(gate.evaluate(self.root)[1])


if __name__ == '__main__':
    unittest.main()
