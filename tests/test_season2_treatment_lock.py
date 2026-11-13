import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Season2TreatmentLockTests(unittest.TestCase):
 def test_treatments_are_complete_but_unscored(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/season2_treatment_lock.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['treatments'],6);self.assertEqual(x['khattri_named_titles'],0)
  self.assertFalse(x['scripts_written']);self.assertIsNone(x['creative_quality_score']);self.assertIsNone(x['audience_score'])
 def test_reference_and_approval_claims_stay_false(self):
  x=json.loads((ROOT/'toonbaazi/development/season-2-treatment-lab.json').read_text())
  self.assertFalse(x['reference_distance']['external_research_complete'])
  self.assertTrue(all(v is False for v in x['boundaries'].values()))
  self.assertTrue(x['title_agent_handoff']['hashtags_scored_separately'])
  self.assertEqual(x['title_agent_handoff']['required_per_episode'],12)
if __name__=='__main__':unittest.main()
