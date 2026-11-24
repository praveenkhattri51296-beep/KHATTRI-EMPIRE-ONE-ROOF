import json,shutil,tempfile,unittest
from pathlib import Path
from scripts.storage_hygiene_gate import evaluate
ROOT=Path(__file__).resolve().parents[1]
class StorageHygieneGateTests(unittest.TestCase):
 def root(self,temp):
  root=Path(temp);path=root/'config/storage-hygiene-contract.json';path.parent.mkdir(parents=True);shutil.copy2(ROOT/'config/storage-hygiene-contract.json',path);return root
 def test_clean_tree_passes_without_deletion(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.root(temp);(root/'state').mkdir();(root/'state/protected.db').write_text('keep');(root/'reports').mkdir();(root/'reports/evidence.json').write_text('{}');report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['state'],'CLEAN');self.assertEqual(report['residue_items'],0);self.assertFalse(report['automatic_deletion_performed']);self.assertFalse(report['protected_data_touched'])
 def test_exact_cache_residue_blocks_but_is_not_deleted(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.root(temp);cache=root/'scripts/__pycache__';cache.mkdir(parents=True);bytecode=cache/'x.pyc';bytecode.write_bytes(b'cache');report,fail=evaluate(root);self.assertTrue(cache.exists());self.assertTrue(bytecode.exists())
  self.assertIn('reproducible cache residue detected',fail);self.assertEqual(report['state'],'ATTENTION_REPRODUCIBLE_RESIDUE');self.assertGreaterEqual(report['residue_items'],1)
 def test_ignored_repository_metadata_and_local_venv_caches_are_outside_scope(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.root(temp)
   for cache in (root/'.git/__pycache__',root/'.venv/lib/python3.12/site-packages/__pycache__'):
    cache.mkdir(parents=True);(cache/'x.pyc').write_bytes(b'cache')
   report,fail=evaluate(root)
  self.assertFalse(fail);self.assertEqual(report['residue_items'],0)
 def test_unapproved_ignored_root_cannot_hide_source_cache(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.root(temp);path=root/'config/storage-hygiene-contract.json';x=json.loads(path.read_text());x['ignored_roots'].append('scripts');path.write_text(json.dumps(x))
   cache=root/'scripts/__pycache__';cache.mkdir(parents=True);(cache/'x.pyc').write_bytes(b'cache');report,fail=evaluate(root)
   self.assertTrue(cache.joinpath('x.pyc').is_file())
  self.assertIn('storage ignored-root boundary drift',fail);self.assertFalse(report['ok'])
 def test_ci_and_scheduled_runner_prevent_python_bytecode(self):
  workflow=(ROOT/'.github/workflows/control-plane.yml').read_text();upload=(ROOT/'.github/workflows/upload.yml').read_text();runner=(ROOT/'scripts/safe_improvement_runner.py').read_text()
  self.assertIn('PYTHONDONTWRITEBYTECODE: "1"',workflow);self.assertIn('PYTHONDONTWRITEBYTECODE: "1"',upload);self.assertIn("'PYTHONDONTWRITEBYTECODE':'1'",runner)
 def test_automation_or_protected_boundary_drift_blocks(self):
  with tempfile.TemporaryDirectory() as temp:
   root=self.root(temp);path=root/'config/storage-hygiene-contract.json';x=json.loads(path.read_text());x['automation']['automatic_file_deletion']=True;x['boundaries']['evidence_deletion']=True;path.write_text(json.dumps(x));report,fail=evaluate(root)
  self.assertTrue(any('automation boundary' in item for item in fail));self.assertTrue(any('protected storage boundary' in item for item in fail));self.assertFalse(report['ok'])
if __name__=='__main__':unittest.main()
