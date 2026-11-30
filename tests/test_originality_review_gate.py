import json,shutil,tempfile,unittest
from pathlib import Path
from scripts.originality_review_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
class OriginalityReviewGateTests(unittest.TestCase):
 def test_missing_review_is_pending_not_pass(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertEqual(report['state'],'PENDING_INDEPENDENT_REVIEW');self.assertFalse(report['independent_originality_passed']);self.assertFalse(report['publish_authorized'])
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
  for rel in ('toonbaazi/production/originality-review-contract.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json'):
   p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,p)
  contract=json.loads((root/'toonbaazi/production/originality-review-contract.json').read_text());selection=json.loads((root/contract['candidate_source']).read_text());p=root/contract['receipt_path'];p.parent.mkdir(parents=True)
  receipt={'schema':1,'episode':'tb-s01e01','candidate_sha256':selection['active_script_sha256'],'independent_reviewer':True,'script_reviewed':True,'reference_distance_passed':True,'dialogue_search_completed':True,'reviewer':{'human_independent':True,'is_owner':False,'is_author':False,'conflict_disclosed':True,'reviewer_role':'independent_originality_reviewer','evidence_reference':'owner-vault-review-ref'},'methods':{k:'PASS' for k in contract['required_methods']},'findings':[],'conclusion':'PASS'};p.write_text(json.dumps(receipt));return root,p,receipt
 def test_complete_privacy_minimal_independent_review_can_verify(self):
  with tempfile.TemporaryDirectory() as temp:
   root,_,_=self.fixture(temp);report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED');self.assertTrue(report['independent_originality_passed']);self.assertEqual(report['methods_passed'],7);self.assertFalse(report['publish_authorized'])
 def test_self_review_or_unresolved_high_finding_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,p,r=self.fixture(temp);r['reviewer']['human_independent']=False;r['reviewer']['is_author']=True;r['findings']=[{'id':'F1','severity':'HIGH','state':'OPEN','evidence_reference':'phrase-search-ref'}];p.write_text(json.dumps(r));report,fail=evaluate(root)
  self.assertTrue(any('independence' in x for x in fail));self.assertTrue(any('unresolved high/critical' in x for x in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_invalid_open_finding_ids_block_without_crashing(self):
  for finding_id in (None, 3, False, [], {}):
   with self.subTest(finding_id=finding_id), tempfile.TemporaryDirectory() as temp:
    root,p,r=self.fixture(temp);r['findings']=[{'id':finding_id,'severity':'HIGH','state':'OPEN','evidence_reference':'synthetic-ref'}];p.write_text(json.dumps(r));report,fail=evaluate(root)
    self.assertTrue(any('id missing' in item for item in fail));self.assertEqual(report['state'],'BLOCKED');self.assertEqual(report['unresolved_high_critical'],1);self.assertFalse(report['publish_authorized'])
 def test_private_reviewer_fields_are_rejected(self):
  with tempfile.TemporaryDirectory() as temp:
   root,p,r=self.fixture(temp);r['reviewer_email']='private@example.test';p.write_text(json.dumps(r));report,fail=evaluate(root)
  self.assertTrue(any('forbidden private fields' in x for x in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
