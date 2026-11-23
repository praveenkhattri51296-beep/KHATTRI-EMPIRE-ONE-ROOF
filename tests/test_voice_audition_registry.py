import hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from scripts.voice_audition_registry_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
class VoiceAuditionRegistryTests(unittest.TestCase):
 def test_current_registry_preserves_identity_truth_without_audio_claim(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertEqual(report['state'],'FULL_CAST_IDENTITY_LOCK_AUDITIONS_PENDING');self.assertEqual(report['takes_present'],0);self.assertEqual(report['roles']['GOLU'],'OWNER_LOCKED_IDENTITY_CONFIRMED');self.assertEqual(report['roles']['KHATTRI'],'OWNER_LOCKED_IDENTITY_CONFIRMED');self.assertEqual(report['roles']['ROCKY'],'OWNER_LOCKED_IDENTITY_CONFIRMED');self.assertEqual(report['roles']['PROFESSOR'],'PENDING_OWNER_AUDITION');self.assertIsNone(report['final_voice_score']);self.assertEqual(len(report['rejected_voice_ids']),6)
  registry=json.loads((ROOT/'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json').read_text())
  self.assertIn('PROFESSOR voice-59 audition remains pending',registry['truth'])
  self.assertIn('Exact takes and rights remain pending',registry['truth'])
 def fixture(self,temp,voice='voice-12'):
  root=Path(temp)
  for rel in ('toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json','toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json'):
   p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,p)
  audio=root/'toonbaazi/output/tb-s01e01/voice-auditions/khattri-01.wav';audio.parent.mkdir(parents=True);audio.write_bytes(b'RIFF-safe-test-audio')
  reg_path=root/'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json';reg=json.loads(reg_path.read_text());reg['takes']=[{'take_id':'khattri-01','role':'KHATTRI','voice_id':voice,'audio_path':'toonbaazi/output/tb-s01e01/voice-auditions/khattri-01.wav','audio_sha256':hashlib.sha256(audio.read_bytes()).hexdigest(),'audio_bytes':audio.stat().st_size,'audition_text_sha256':hashlib.sha256(b'canonical line').hexdigest(),'language':'hi-IN','engine':'owner-selected-provider','model_or_checkpoint':'registered-voice-id','settings':{'pace':'default'},'consent_state':'PENDING','commercial_rights_state':'PENDING','owner_decision':'SHORTLISTED'}];reg_path.write_text(json.dumps(reg));return root
 def test_shortlisted_take_is_hash_and_metadata_bound_without_auto_selection(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.fixture(temp);report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['state'],'AUDITIONS_VERIFIED');self.assertEqual(report['takes_verified'],1);self.assertIsNone(report['final_voice_score'])
 def test_rejected_auto_voice_cannot_enter_registry(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.fixture(temp,voice='voice-06');report,fail=evaluate(root)
  self.assertTrue(any('rejected voice invalid' in x for x in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_exact_take_selection_requires_consent_and_rights(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.fixture(temp);p=root/'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json';x=json.loads(p.read_text());x['takes'][0]['owner_decision']='EXACT_TAKE_SELECTED';p.write_text(json.dumps(x));report,fail=evaluate(root)
  self.assertTrue(any('lacks rights/consent' in x for x in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
