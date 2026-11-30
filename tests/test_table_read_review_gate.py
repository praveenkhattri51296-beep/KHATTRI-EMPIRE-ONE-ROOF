import hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from scripts.table_read_review_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
class TableReadReviewGateTests(unittest.TestCase):
 def test_missing_receipt_is_pending_not_spoken_evidence(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertEqual(report['state'],'PENDING_RECORDED_HUMAN_TABLE_READ');self.assertFalse(report['table_read_passed']);self.assertFalse(report['final_voice_quality_proven'])
 def test_receipt_schema_requires_exact_integer_version(self):
  for version in (True, 1.0, '1', None, 0, 2):
   with self.subTest(version=version), tempfile.TemporaryDirectory() as temp:
    root,path,receipt=self.fixture(temp)
    receipt['schema']=version;path.write_text(json.dumps(receipt))
    report,fail=evaluate(root)
    self.assertTrue(any('schema' in item for item in fail))
    self.assertEqual(report['state'],'BLOCKED')
    self.assertFalse(report['publish_authorized'])
 def fixture(self,temp):
  root=Path(temp)
  for rel in ('toonbaazi/production/table-read-review-contract.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json','toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json'):
   path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,path)
  contract=json.loads((root/'toonbaazi/production/table-read-review-contract.json').read_text());selection=json.loads((root/contract['candidate_source']).read_text());packet_path=root/contract['packet_path'];packet=json.loads(packet_path.read_text());recording=root/(contract['recording_path_prefix']+'session.wav');recording.parent.mkdir(parents=True);recording.write_bytes(b'consented table read fixture');receipt_path=root/contract['receipt_path'];receipt_path.parent.mkdir(parents=True,exist_ok=True);cues=[cue['id'] for scene in packet['scenes'] for cue in scene['cues']]
  receipt={'schema':1,'episode':'tb-s01e01','candidate_sha256':selection['active_script_sha256'],'production_revision':selection['production_revision'],'packet_sha256':hashlib.sha256(packet_path.read_bytes()).hexdigest(),**{key:True for key in contract['required_true']},'session_recording_path':str(recording.relative_to(root)).replace('\\','/'),'session_recording_sha256':hashlib.sha256(recording.read_bytes()).hexdigest(),'session_recording_bytes':recording.stat().st_size,'speaker_consents':[{'speaker':speaker,'consent_verified':True,'scope':'internal_table_read','evidence_reference':'consent-'+speaker.lower()} for speaker in contract['required_speakers']],'human_listener':{'listened_full_session':True,'role':'table_read_reviewer','evidence_reference':'listening-session-01'},'cue_results':[{'cue_id':cue,'result':'PASS','human_listened':True,'notes_reference':'note-'+cue} for cue in cues],'revision_decision':'LOCK_CURRENT'};receipt_path.write_text(json.dumps(receipt));return root,receipt_path,receipt
 def test_complete_consent_recording_and_47_listened_cues_can_verify(self):
  with tempfile.TemporaryDirectory() as temp:
   root,_,_=self.fixture(temp);report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED');self.assertEqual(report['cue_results_verified'],47);self.assertEqual(report['speaker_consents_verified'],4);self.assertFalse(report['publish_authorized'])
 def test_missing_consent_or_unlistened_cue_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['speaker_consents'][0]['consent_verified']=False;r['cue_results'][0]['human_listened']=False;r['revision_decision']='REVISE_SCRIPT';path.write_text(json.dumps(r));report,fail=evaluate(root)
  self.assertTrue(any('consent coverage' in item for item in fail));self.assertTrue(any('human-listened PASS' in item for item in fail));self.assertTrue(any('does not lock' in item for item in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_recording_hash_and_private_fields_block(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['session_recording_sha256']='0'*64;r['performer_email']='private@example.test';path.write_text(json.dumps(r));report,fail=evaluate(root)
  self.assertTrue(any('hash or byte count' in item for item in fail));self.assertTrue(any('forbidden private fields' in item for item in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
