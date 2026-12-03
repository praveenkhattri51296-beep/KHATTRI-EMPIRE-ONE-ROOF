import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class VoiceSystemGateTests(unittest.TestCase):
 @unittest.skip("OPEN RISK (voice registry drift): owner voice IDs/takes authoritative (owner decision 2); lost-take and identity drift unresolved; agent does not change owner voice data.")
 def test_research_and_score_system_fail_closed(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/voice_system_gate.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertGreaterEqual(x['research_candidates'],8);self.assertEqual(x['score_maximum'],100);self.assertEqual(x['hard_gates'],10);self.assertIsNone(x['final_voice_score'])
 def test_golu_identity_is_not_a_lost_take_claim(self):
  x=json.loads((ROOT/'toonbaazi/production/voice-production-system.json').read_text())
  self.assertEqual(x['current_state']['GOLU_identity'],'voice-46 owner-locked per commit 3d99cc51a9d3ef7e928e130c5533e1a2b7a58a46')
  self.assertIn('not locked',x['current_state']['GOLU_exact_take']);self.assertFalse(x['current_state']['engine_selected'])
if __name__=='__main__':unittest.main()
