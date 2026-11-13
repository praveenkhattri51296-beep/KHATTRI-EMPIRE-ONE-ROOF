import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class PreVoiceReadinessTests(unittest.TestCase):
 def test_exact_scope_is_verified_without_claiming_final_quality(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/pre_voice_readiness.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['score'],100);self.assertEqual(x['audio_state'],'NOT_GENERATED_FOR_THIS_GATE');self.assertEqual(x['voice_selection_state'],'PARTIAL_GOLU_IDENTITY_OWNER_LOCKED_KHATTRI_ROCKY_PENDING')
  self.assertIn('pre-voice preparation',x['scope'])
 def test_table_read_packet_is_bound_to_current_revision_four(self):
  x=json.loads((ROOT/'toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json').read_text())
  self.assertEqual(x['version'],2);self.assertEqual(x['candidate'],'Selected Version B — Production Revision 4');self.assertEqual(x['production_revision'],4);self.assertEqual(x['cue_count'],47)
 def test_every_final_claim_remains_false(self):
  x=json.loads((ROOT/'toonbaazi/production/episodes/tb-s01e01/pre-voice-readiness.json').read_text())
  self.assertTrue(all(v is False for v in x['boundaries'].values()))
  self.assertIn('cannot transfer',x['truth'])
if __name__=='__main__':unittest.main()
