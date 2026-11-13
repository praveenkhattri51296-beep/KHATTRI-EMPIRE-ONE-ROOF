import json,shutil,tempfile,unittest
from pathlib import Path
from scripts.recovery_delta_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
class RecoveryDeltaGateTests(unittest.TestCase):
 def test_current_repository_delta_is_counted_without_cloud_access(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertTrue(report['ok']);self.assertTrue(report['source_is_ancestor']);self.assertGreater(report['commits_after_backup'],0);self.assertGreater(report['changed_tracked_paths'],0);self.assertRegex(report['delta_manifest_sha256'],r'^[a-f0-9]{64}$');self.assertFalse(report['paths_or_contents_disclosed']);self.assertFalse(report['protected_drive_read']);self.assertFalse(report['cloud_mutation']);self.assertFalse(report['backup_refresh_performed']);self.assertFalse(report['full_disaster_recovery_proven'])
 def test_stale_backup_crossing_threshold_requests_owner_attention_only(self):
  report,fail=evaluate(ROOT);self.assertFalse(fail);self.assertEqual(report['state'],'ATTENTION_BACKUP_REFRESH_OWNER_GATED');self.assertTrue(report['owner_attention_required']);self.assertFalse(report['backup_commit_is_current'])
 def test_source_or_boundary_drift_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp)
   for rel in ('config/recovery-delta-contract.json','state/google-drive-owner-vault-backup-2026-11-13.json'):
    path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/rel,path)
   p=root/'config/recovery-delta-contract.json';x=json.loads(p.read_text());x['expected_source_commit']='0'*40;x['boundaries']['cloud_mutation']=True;p.write_text(json.dumps(x));report,fail=evaluate(root)
  self.assertTrue(any('locked backup receipt' in item for item in fail));self.assertTrue(any('boundary drift' in item for item in fail));self.assertEqual(report['state'],'BLOCKED')
if __name__=='__main__':unittest.main()
