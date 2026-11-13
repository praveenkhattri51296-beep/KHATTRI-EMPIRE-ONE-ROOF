import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'config/ultimate-master-workboard.json';PAGE=ROOT/'dashboard/ultimate-workboard.html'
class UltimateWorkboardTests(unittest.TestCase):
 def test_builder_and_gate(self):
  for cmd in (['python3',str(ROOT/'scripts/build_ultimate_workboard.py')],['python3',str(ROOT/'scripts/ultimate_workboard_gate.py')]):
   r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
 def test_parent_scores_and_arena_dimensions_are_honest(self):
  x=json.loads(DATA.read_text());scores={r['name']:r['earned'] for r in x['score_lines']}
  self.assertEqual(scores['Overall mission completion'],52);self.assertEqual(scores['CH1 Unfortunately Human readiness'],47);self.assertEqual(next(r for r in x['work_lines'] if r['name']=='CH1 Owner Control')['process_completion'],100);self.assertEqual(next(r for r in x['work_lines'] if r['name']=='CH1 Owner Control')['process_state'],'PORTABLE_V10_SECURE_REPLACEMENT_READY');self.assertEqual(scores['CH2 Toonbaazi mission readiness'],36);self.assertEqual(scores['Backend integrity'],100);self.assertEqual(next(r for r in x['work_lines'] if r['name']=='Backend Safety')['process_state'],'NODE24_ACTION_PIN_MIGRATION_COMPLETE');self.assertEqual(scores['Recovery scoped readiness'],100);self.assertEqual(next(r for r in x['work_lines'] if r['name']=='Recovery')['process_state'],'COMMITTED_BACKUP_DELTA_ACCOUNTING_READY');self.assertEqual(next(r for r in x['work_lines'] if r['name']=='Storage Hygiene')['process_state'],'BYTECODE_PREVENTION_AND_RESIDUE_GATE_ACTIVE');self.assertEqual(next(r for r in x['work_lines'] if r['name']=='Rights and Security')['process_completion'],100);self.assertIsNone(next(r for r in x['work_lines'] if r['name']=='Rights and Security')['score']);bridge=next(r for r in x['work_lines'] if r['name']=='Laptop Owner-Approved Bridge');self.assertEqual(bridge['process_completion'],100);self.assertEqual(bridge['score'],0);self.assertEqual(bridge['process_state'],'CONTRACT_READY_NO_DEVICE_AGENT_NO_REMOTE_ACCESS');self.assertEqual(scores['Arena improvement delivery'],68)
  self.assertEqual(sum(r['maximum'] for r in x['arena_improvement']['dimensions']),100);self.assertEqual(sum(r['earned'] for r in x['arena_improvement']['dimensions']),68);self.assertFalse(x['boundaries']['claims_overall_100'])
  self.assertEqual(scores['Safe queue latest run'],100);self.assertIn('34/34 CHECKS',next(r for r in x['score_lines'] if r['name']=='Safe queue latest run')['state'])
 def test_continuity_storage_and_dashboard(self):
  x=json.loads(DATA.read_text());self.assertEqual(x['toonbaazi_role_count'],22);self.assertEqual(len(x['work_lines']),7);self.assertIn('__pycache__ directories',x['storage']['safe_junk']);self.assertIn('CH1 Unfortunately Human',json.dumps(x));self.assertFalse(x['boundaries']['claims_laptop_bridge_live']);self.assertEqual(x['work_lines'][-1]['name'],'CH2 Toonbaazi — Pending Last')
  self.assertTrue(PAGE.is_file());self.assertIn('/ultimate-workboard.html',(ROOT/'dashboard/index.html').read_text())
if __name__=='__main__':unittest.main()
