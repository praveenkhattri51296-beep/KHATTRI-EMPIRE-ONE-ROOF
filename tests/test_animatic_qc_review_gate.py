import hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from scripts.animatic_qc_review_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
class AnimaticQcReviewGateTests(unittest.TestCase):
 def test_missing_receipt_is_pending_not_render_or_observation(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertEqual(report['state'],'PENDING_RENDERED_HUMAN_ANIMATIC_REVIEW');self.assertFalse(report['animatic_qc_passed']);self.assertFalse(report['final_render_qc_proven']);self.assertFalse(report['audience_retention_proven'])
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
  for rel in ('toonbaazi/production/animatic-qc-review-contract.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json','toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json','toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json'):
   path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,path)
  contract=json.loads((root/'toonbaazi/production/animatic-qc-review-contract.json').read_text());selection=json.loads((root/contract['candidate_source']).read_text());plan_path=root/contract['plan_path'];packet_path=root/contract['review_packet_path'];plan=json.loads(plan_path.read_text());render=root/(contract['render_path_prefix']+'review.mp4');render.parent.mkdir(parents=True);render.write_bytes(b'rendered animatic fixture');receipt_path=root/contract['receipt_path'];receipt_path.parent.mkdir(parents=True,exist_ok=True)
  receipt={'schema':1,'episode':'tb-s01e01','candidate_sha256':selection['active_script_sha256'],'production_revision':selection['production_revision'],'plan_sha256':hashlib.sha256(plan_path.read_bytes()).hexdigest(),'review_packet_sha256':hashlib.sha256(packet_path.read_bytes()).hexdigest(),**{key:True for key in contract['required_true']},'render_path':str(render.relative_to(root)).replace('\\','/'),'render_sha256':hashlib.sha256(render.read_bytes()).hexdigest(),'render_bytes':render.stat().st_size,'runtime_seconds':510,'mobile_viewport_width':360,'human_reviewer':{'watched_full_runtime':True,'role':'animatic_qc_reviewer','evidence_reference':'review-session-01','device_class':'phone'},'review_passes':{key:'PASS' for key in contract['required_review_passes']},'shot_results':[{'shot_id':shot['id'],'render_observed':True,'result':'PASS','mobile_legibility':'PASS','story_clarity':'PASS','pacing':'PASS','notes_reference':'note-'+shot['id']} for shot in plan['shots']],'dead_zone_ranges':[],'mobile_text_failures':[]};receipt_path.write_text(json.dumps(receipt));return root,receipt_path,receipt
 def test_complete_render_and_42_human_observed_shots_can_verify(self):
  with tempfile.TemporaryDirectory() as temp:
   root,_,_=self.fixture(temp);report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED');self.assertEqual(report['shots_verified'],42);self.assertEqual(report['review_passes_verified'],5);self.assertFalse(report['publish_authorized'])
 def test_unobserved_shot_or_dead_zone_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['shot_results'][0]['render_observed']=False;r['dead_zone_ranges']=[{'start':10,'end':20}];path.write_text(json.dumps(r));report,fail=evaluate(root)
  self.assertTrue(any('complete human-observed PASS' in item for item in fail));self.assertTrue(any('dead zones' in item for item in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_render_hash_or_private_field_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['render_sha256']='0'*64;r['reviewer_email']='private@example.test';path.write_text(json.dumps(r));report,fail=evaluate(root)
  self.assertTrue(any('hash or byte count' in item for item in fail));self.assertTrue(any('forbidden private fields' in item for item in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
