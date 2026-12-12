import json,shutil,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from scripts.platform_policy_review_gate import evaluate
ROOT=Path(__file__).resolve().parents[1];NOW=datetime(2026,11,11,tzinfo=timezone.utc)
class PlatformPolicyReviewGateTests(unittest.TestCase):
 def test_missing_receipt_is_pending_not_pass(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp)
   for rel in ('toonbaazi/production/platform-policy-review-contract.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json'):
    path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,path)
   report,fail=evaluate(root,NOW)
  self.assertFalse(fail);self.assertEqual(report['state'],'PENDING_OFFICIAL_POLICY_REVIEW');self.assertFalse(report['current_official_policy_passed']);self.assertFalse(report['publish_authorized'])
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
  for rel in ('toonbaazi/production/platform-policy-review-contract.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json'):
   path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,path)
  contract=json.loads((root/'toonbaazi/production/platform-policy-review-contract.json').read_text());selection=json.loads((root/contract['candidate_source']).read_text());receipt_path=root/contract['receipt_path'];receipt_path.parent.mkdir(parents=True)
  sources=[{'topic':topic,'url':'https://support.google.com/youtube/answer/'+str(1000+i),'title':topic.replace('_',' '),'checked_at':'2026-11-11T00:00:00Z','evidence_reference':'policy-snapshot-'+str(i)} for i,topic in enumerate(contract['required_source_topics'])]
  receipt={'schema':1,'episode':contract['episode'],'candidate_sha256':selection['active_script_sha256'],**{key:True for key in contract['required_true']},'sources':sources,'assessments':{key:'PASS' for key in contract['required_assessments']},'conflicts':[],'conclusion':'PASS'};receipt_path.write_text(json.dumps(receipt));return root,receipt_path,receipt
 def test_complete_current_official_review_can_verify(self):
  with tempfile.TemporaryDirectory() as temp:
   root,_,_=self.fixture(temp);report,fail=evaluate(root,NOW)
  self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED');self.assertEqual(report['sources_verified'],5);self.assertEqual(report['assessments_passed'],6);self.assertFalse(report['monetization_guaranteed'])
 def test_third_party_or_stale_source_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,receipt=self.fixture(temp);receipt['sources'][0]['url']='https://example.com/summary';receipt['sources'][1]['checked_at']=(NOW-timedelta(days=46)).isoformat();path.write_text(json.dumps(receipt));report,fail=evaluate(root,NOW)
  self.assertTrue(any('official HTTPS' in item for item in fail));self.assertTrue(any('stale' in item for item in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_malformed_conflicts_never_verify(self):
  for conflict in (None, 'RESOLVED', [], 1, True):
   with self.subTest(conflict=conflict), tempfile.TemporaryDirectory() as temp:
    root,path,receipt=self.fixture(temp);receipt['conflicts']=[conflict];path.write_text(json.dumps(receipt))
    report,fail=evaluate(root,NOW)
    self.assertTrue(fail);self.assertEqual(report['state'],'BLOCKED');self.assertFalse(report['current_official_policy_passed'])
 def test_resolved_conflict_remains_accepted(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,receipt=self.fixture(temp);receipt['conflicts']=[{'id':'P1','state':'RESOLVED'}];path.write_text(json.dumps(receipt))
   report,fail=evaluate(root,NOW)
   self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED');self.assertFalse(report['publish_authorized'])
 def test_unresolved_conflict_and_private_fields_block(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,receipt=self.fixture(temp);receipt['conflicts']=[{'id':'P1','state':'OPEN'}];receipt['reviewer_email']='private@example.test';path.write_text(json.dumps(receipt));report,fail=evaluate(root,NOW)
  self.assertTrue(any('unresolved' in item for item in fail));self.assertTrue(any('forbidden private fields' in item for item in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
