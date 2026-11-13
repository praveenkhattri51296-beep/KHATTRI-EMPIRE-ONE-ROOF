import json,shutil,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from scripts.ch1_owner_receipt_gate import evaluate,REQUIRED_SCOPE
ROOT=Path(__file__).resolve().parents[1];NOW=datetime(2026,11,11,tzinfo=timezone.utc)
class Ch1OwnerReceiptGateTests(unittest.TestCase):
 def fixture(self,temp):
  root=Path(temp);contract_path=root/'config/ch1-control-contract.json';contract_path.parent.mkdir(parents=True);shutil.copy2(ROOT/'config/ch1-control-contract.json',contract_path);contract=json.loads(contract_path.read_text());path=root/contract['optional_owner_receipt'];path.parent.mkdir(parents=True)
  contract['expected_channel_id']='UCabcdefghijklmnopqrstuv';contract_path.write_text(json.dumps(contract))
  receipt={'schema':2,'observed_at':'2026-11-11T00:00:00Z','handle':'@unfortunatelyhuman_','channel_id':'UCabcdefghijklmnopqrstuv','verified_scopes':[REQUIRED_SCOPE],'exact_handle_verified':True,'exact_channel_id_pinned':True,'youtube_readonly_scope_verified':True,'youtube_write_scope_absent':True,'portable_verifier_v10_executed':True,'oauth_token_revoked':True,'verifier_build_id':'ch1-portable-v10-stdlib-pkce-ephemeral-token','channel_identity_evidence_reference':'owner-vault-channel-readback','execution_evidence_reference':'owner-vault-v10-run'};path.write_text(json.dumps(receipt));return root,path,receipt
 def test_missing_receipt_is_pending_without_control_claim(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);p=root/'config/ch1-control-contract.json';p.parent.mkdir(parents=True);shutil.copy2(ROOT/'config/ch1-control-contract.json',p);report,fail=evaluate(root,NOW)
  self.assertFalse(fail);self.assertEqual(report['state'],'PENDING_OWNER_RECEIPT');self.assertFalse(report['proves_write_authority']);self.assertFalse(report['authorizes_publish'])
 def test_exact_fresh_readonly_receipt_can_verify(self):
  with tempfile.TemporaryDirectory() as temp:
   root,_,_=self.fixture(temp);report,fail=evaluate(root,NOW)
  self.assertFalse(fail);self.assertEqual(report['state'],'VERIFIED_READ_ONLY_OWNER_CONTROL');self.assertTrue(report['readonly_scope_only']);self.assertFalse(report['authorizes_branding_change'])
 def test_missing_or_mismatched_pin_never_verifies(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);cp=root/'config/ch1-control-contract.json';c=json.loads(cp.read_text());c.pop('expected_channel_id');cp.write_text(json.dumps(c));report,fail=evaluate(root,NOW)
   self.assertFalse(fail);self.assertEqual(report['state'],'PENDING_INDEPENDENT_CHANNEL_ID_PIN');self.assertFalse(report['channel_id_pinned'])
   c['expected_channel_id']='UCzyxwvutsrqponmlkjihgfe';cp.write_text(json.dumps(c));report,fail=evaluate(root,NOW)
   self.assertTrue(fail);self.assertEqual(report['state'],'BLOCKED')
 def test_future_timestamp_is_never_fixed(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['observed_at']=(NOW+timedelta(seconds=1)).isoformat();path.write_text(json.dumps(r));before=path.read_bytes();report,fail=evaluate(root,NOW)
   self.assertTrue(fail);self.assertEqual(report['state'],'BLOCKED');self.assertEqual(before,path.read_bytes())
 def test_write_scope_stale_or_future_receipt_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['verified_scopes'].append('https://www.googleapis.com/auth/youtube');r['observed_at']=(NOW-timedelta(days=91)).isoformat();path.write_text(json.dumps(r));report,fail=evaluate(root,NOW)
  self.assertTrue(any('only youtube.readonly' in item for item in fail));self.assertTrue(any('stale' in item for item in fail));self.assertEqual(report['state'],'BLOCKED')
 def test_non_object_json_blocks_cleanly(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,_=self.fixture(temp);path.write_text('[]');report,fail=evaluate(root,NOW)
  self.assertTrue(fail);self.assertEqual(report['state'],'BLOCKED')
 def test_nested_private_field_and_channel_id_drift_block(self):
  with tempfile.TemporaryDirectory() as temp:
   root,path,r=self.fixture(temp);r['channel_id']='not-a-channel';r['credentials']={'access_token':'secret'};path.write_text(json.dumps(r));report,fail=evaluate(root,NOW)
  self.assertTrue(any('channel ID' in item for item in fail));self.assertTrue(any('forbidden private fields' in item for item in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
