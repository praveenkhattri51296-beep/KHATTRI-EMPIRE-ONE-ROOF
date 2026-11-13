import hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from scripts.rights_clearance_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
def sha(data:bytes)->str:return hashlib.sha256(data).hexdigest()
class RightsClearanceGateTests(unittest.TestCase):
 def test_missing_receipt_is_pending_not_clearance(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertEqual(report['state'],'PENDING');self.assertFalse(report['full_rights_cleared']);self.assertFalse(report['publish_authorized'])
 def make_root(self,temp):
  root=Path(temp)
  for rel in ('toonbaazi/production/rights-clearance-contract.json','toonbaazi/production/episodes/tb-s01e01/active-selection.json'):
   p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,p)
  ev=root/'toonbaazi/output/tb-s01e01/evidence';ev.mkdir(parents=True)
  selection=json.loads((root/'toonbaazi/production/episodes/tb-s01e01/active-selection.json').read_text())
  categories=['script','visuals','voices','music','sfx','thumbnail'];assets=[];items=[]
  for cat in categories:
   aid=f'{cat}-01';h=sha(aid.encode());assets.append({'asset_id':aid,'category':cat,'sha256':h})
   basis={'script':'owner_original','visuals':'owner_original','voices':'performer_consent','music':'owner_original','sfx':'recorded_original','thumbnail':'owner_original'}[cat]
   item={'asset_id':aid,'category':cat,'sha256':h,'basis':basis,'evidence_reference':f'owner-vault-ref-{cat}','commercial_youtube':True,'intended_territory_covered':True,'derivative_use_allowed':True,'checked_at':'2026-11-13T00:00:00Z','verifier_role':'policy_rights_reviewer'}
   if cat=='voices':item.update({'exact_take_id':'take-01','performer_or_model_identity_reference':'consent-ref-identity','consent_or_model_license_reference':'consent-ref-scope','reference_voice_consent_required':False,'reference_voice_consent_verified':False})
   items.append(item)
  inventory={'schema':1,'episode':'tb-s01e01','assets':assets};inv=ev/'final-inventory.json';inv.write_text(json.dumps(inventory))
  receipt={'schema':1,'episode':'tb-s01e01','candidate_sha256':selection['active_script_sha256'],'categories':{c:True for c in categories},'final_inventory_path':'toonbaazi/output/tb-s01e01/evidence/final-inventory.json','final_inventory_sha256':sha(inv.read_bytes()),'items':items}
  (ev/'rights-clearance.json').write_text(json.dumps(receipt));return root,receipt
 def test_exact_inventory_and_commercial_evidence_can_verify_without_publish(self):
  with tempfile.TemporaryDirectory() as temp:
   root,_=self.make_root(temp);report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED');self.assertEqual(report['items_verified'],6);self.assertTrue(report['full_rights_cleared']);self.assertFalse(report['publish_authorized'])
 def test_inventory_gap_private_field_or_voice_consent_gap_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,receipt=self.make_root(temp);receipt['performer_email']='private@example.test';receipt['items'][2]['reference_voice_consent_required']=True
   (root/'toonbaazi/output/tb-s01e01/evidence/rights-clearance.json').write_text(json.dumps(receipt));report,fail=evaluate(root)
  self.assertFalse(report['ok']);self.assertTrue(any('forbidden private fields' in x for x in fail));self.assertTrue(any('reference consent unverified' in x for x in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_inventory_path_traversal_is_rejected(self):
  with tempfile.TemporaryDirectory() as temp:
   root,receipt=self.make_root(temp);receipt['final_inventory_path']='../../state/private.json';(root/'toonbaazi/output/tb-s01e01/evidence/rights-clearance.json').write_text(json.dumps(receipt));report,fail=evaluate(root)
  self.assertIn('final inventory missing or hash mismatch',fail);self.assertFalse(report['full_rights_cleared'])
if __name__=='__main__':unittest.main()
