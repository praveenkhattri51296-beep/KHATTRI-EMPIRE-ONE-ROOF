import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class SeasonEvolutionLockTests(unittest.TestCase):
 def test_named_governance_scope_only(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/season_evolution_lock.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['governance_score'],100)
  self.assertIsNone(x['creative_quality_score']);self.assertIsNone(x['audience_potential_score'])
  self.assertFalse(x['future_scripts_allowed_now']);self.assertEqual(x['future_character_candidates'],4)
 def test_title_and_character_boundaries(self):
  x=json.loads((ROOT/'toonbaazi/production/season-evolution-contract.json').read_text())
  self.assertTrue(x['title_agent']['separate_from_script_writer'])
  self.assertEqual(sum(x['title_agent']['scorecard_100'].values()),100)
  self.assertEqual(x['title_agent']['page_evidence_cap'],80)
  self.assertEqual(x['new_character_lab']['canon_promoted'],[])
  self.assertTrue(all(len(c['independent_relationships'])>=2 for c in x['new_character_lab']['candidates']))
if __name__=='__main__':unittest.main()
