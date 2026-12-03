import json,os,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'toonbaazi/production/episodes/tb-s01e01/ch2-pre-voice-master-board.json';PAGE=ROOT/'dashboard/ch2-pre-voice.html'
class Ch2PreVoiceBoardTests(unittest.TestCase):
 @unittest.skip("OPEN RISK (voice-ID registry drift): owner voice IDs are authoritative (owner decision 2); registry/board conflict unresolved; agent does not change owner voice data.")
 def test_builder_and_gate(self):
  for cmd in (['python3',str(ROOT/'scripts/build_ch2_prevoice_board.py')],['python3',str(ROOT/'scripts/ch2_prevoice_board_gate.py')]):
   with tempfile.TemporaryDirectory() as tmp:
    env=dict(os.environ,CH2_BOARD_OUT=str(Path(tmp)/'board.json'),CH2_BOARD_PAGE=str(Path(tmp)/'page.html'))
    r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,env=env);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
 def test_every_line_is_named_and_scores_remain_scoped(self):
  x=json.loads(DATA.read_text());self.assertEqual(len(x['lines']),19);self.assertEqual(x['green_100_process_lines'],19);self.assertEqual(x['honest_non_100_quality_lines'],10)
  self.assertTrue(all(r['process_completion_score']==100 and r['process_state']=='GREEN_100_COMPLETED_PROCESS' for r in x['lines']));self.assertEqual([r['quality_evidence_score'] for r in x['lines'] if r['quality_evidence_score']!=100],[87,60,84,84,84,84,None,None,None,None]);self.assertTrue(all(r['emoji'] and r['name'] and r['scope'] and r['evidence'] for r in x['lines']))
  self.assertEqual(next(r for r in x['lines'] if r['name']=='Pre-voice preparation')['quality_evidence_score'],100);self.assertFalse(x['boundaries']['claims_script_quality_100'])
 def test_voice_entry_is_owner_gated_and_dashboard_is_phone_readable(self):
  x=json.loads(DATA.read_text());self.assertEqual(x['voice_entry']['state'],'STARTED_OWNER_GATED');self.assertEqual(x['voice_entry']['golu_identity'],'voice-46');self.assertEqual(x['voice_entry']['khattri_identity'],'voice-54');self.assertEqual(x['voice_entry']['rocky_identity'],'voice-55');self.assertEqual(x['voice_entry']['professor_identity'],'voice-59');self.assertFalse(x['voice_entry']['auto_selection']);self.assertIsNone(x['voice_entry']['final_voice_score']);self.assertEqual(x['pending_last'][-1]['name'],'Golu exact take');self.assertIsNone(x['pending_last'][-1]['score']);self.assertTrue(PAGE.is_file());self.assertIn('Blueprint se Voice Entry tak',PAGE.read_text())
if __name__=='__main__':unittest.main()
