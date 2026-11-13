import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'toonbaazi/production/master-workboard.json';PAGE=ROOT/'dashboard/master-workboard.html'
class MasterWorkboardTests(unittest.TestCase):
 def test_builder_covers_every_role(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/build_master_workboard.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(DATA.read_text());self.assertEqual(len(x['roles']),22);self.assertEqual(len({a['role'] for a in x['roles']}),22)
  self.assertTrue(all(a['task_id'] and a['current_task'] and a['score_name'] for a in x['roles']))
 def test_scores_name_scope_and_do_not_fake_execution(self):
  x=json.loads(DATA.read_text());scores={r['name']:r for r in x['project_scores']}
  self.assertEqual(scores['repository system integrity']['score'],100);self.assertEqual(scores['EP01 script editorial raw']['score'],93);self.assertEqual(scores['EP01 script reported']['score'],84)
  self.assertIsNone(scores['team execution']['score']);self.assertIsNone(scores['final voice performance']['score']);self.assertIsNone(scores['final episode']['score'])
  self.assertIsNone(x['team_execution_score']);self.assertTrue(all(a['task_execution_score'] is None for a in x['roles']));self.assertFalse(x['boundaries']['claims_all_scores_100'])
 def test_dashboard_is_linked(self):
  self.assertTrue(PAGE.is_file());self.assertIn('/master-workboard.html',(ROOT/'dashboard/index.html').read_text());self.assertIn('22-role work line',PAGE.read_text())
if __name__=='__main__':unittest.main()
