import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class SeriesBlueprintScoreTests(unittest.TestCase):
 def test_score_is_scoped_arithmetic_and_honest(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/series_blueprint_score.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['score'],87);self.assertEqual(x['maximum'],100)
  self.assertEqual(x['evidence_cap'],90);self.assertGreaterEqual(len(x['missing_for_100']),5)
 def test_not_channel_outcome_claim(self):
  x=json.loads((ROOT/'toonbaazi/production/series-blueprint-score.json').read_text())
  self.assertIn('not channel outcome',x['score_type'])
  self.assertIn('CTR',x['truth']);self.assertLess(x['reported_score'],100)
if __name__=='__main__':unittest.main()
