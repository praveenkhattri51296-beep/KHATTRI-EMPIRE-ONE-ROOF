import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Season1UpgradeLockTests(unittest.TestCase):
 def test_governance_can_legitimately_score_100_without_scoring_art(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/season1_upgrade_lock.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['contract_completeness_score'],100)
  self.assertEqual(x['registered_episodes'],12);self.assertEqual(x['active_episode'],'tb-s01e01')
  self.assertEqual(x['season2_state'],'DEFERRED_NOT_ACTIVE')
  self.assertIsNone(x['season1_creative_quality_score']);self.assertIsNone(x['ctr']);self.assertIsNone(x['audience_potential_score'])
 def test_title_ctr_and_character_rules_are_fail_closed(self):
  x=json.loads((ROOT/'toonbaazi/production/season1-upgrade-contract.json').read_text())
  self.assertFalse(x['title_bot']['khattri_name_required'])
  self.assertTrue(x['title_bot']['hashtags_separate'])
  self.assertIsNone(x['title_bot']['score_before_exact_script'])
  self.assertIsNone(x['ctr_prepublication']['prediction_score'])
  self.assertFalse(x['roadmap']['full_later_scripts_allowed_now'])
  self.assertIn('Rahul',x['character_strategy']);self.assertIn('Simran',x['character_strategy']);self.assertIn('Bunty',x['character_strategy'])
if __name__=='__main__':unittest.main()
