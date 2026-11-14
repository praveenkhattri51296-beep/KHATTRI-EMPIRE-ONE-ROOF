import contextlib,hashlib,io,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scripts import safe_improvement_runner as runner
ROOT=Path(__file__).resolve().parents[1];CONFIG=ROOT/'config/safe-improvement-queue.json';REPORT=ROOT/'reports/safe-improvement-queue.json'
class SafeImprovementRunnerTests(unittest.TestCase):
 def test_queue_is_bounded_ordered_and_non_mutating(self):
  x=json.loads(CONFIG.read_text());self.assertEqual(len(x['tasks']),42);self.assertEqual([r['order'] for r in x['tasks']],list(range(1,43)));self.assertEqual(x['limits']['retries_per_task'],0);self.assertLessEqual(x['limits']['maximum_total_seconds'],240);self.assertTrue(all(v is False for v in x['boundaries'].values()))
 def test_dry_run_validates_allowlist(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/safe_improvement_runner.py'),'--dry-run'],cwd=ROOT,capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout);self.assertTrue(x['ok']);self.assertEqual(x['tasks'],42);self.assertEqual(x['retries'],0)
 def test_recorded_full_run_has_named_scope(self):
  x=json.loads(REPORT.read_text());self.assertEqual(x['score_name'],'safe queue run score');self.assertEqual(x['run_score'],100);self.assertEqual(x['tasks_passed'],42);self.assertTrue(x['ok']);self.assertIn('not creative quality',x['score_scope'])
 def test_unreviewed_queue_changes_and_duplicate_json_never_execute(self):
  original=CONFIG.read_text();queue=json.loads(original)
  changed=json.loads(original);changed['tasks'][0]['command']=['python3','scripts/ultimate_workboard_gate.py','--unexpected']
  variants=[json.dumps(changed),original.replace('"version": 1,','"version": 1, "version": 1,'),'{',json.dumps({**queue,'boundaries':{}})]
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'queue.json'
   for raw in variants:
    with self.subTest(raw=raw[:40]):
     path.write_text(raw)
     with patch.object(runner,'CONFIG',path),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
      self.assertEqual(runner.main(),1);run.assert_not_called()
 def test_traversal_and_budget_drift_block_even_if_pin_is_updated(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();path=root/'queue.json';q=json.loads(CONFIG.read_text())
   for task in q['tasks']:(root/task['command'][1]).touch()
   variants=[]
   x=json.loads(json.dumps(q));x['tasks'][0]['command'][1]='scripts/../other.py';variants.append(x)
   x=json.loads(json.dumps(q));x['limits']['maximum_total_seconds']=241;variants.append(x)
   x=json.loads(json.dumps(q));x['limits']['maximum_seconds_per_task']=True;variants.append(x)
   for x in variants:
    with self.subTest(x=x['limits']):
     data=json.dumps(x).encode();path.write_bytes(data)
     with patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',path),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
      self.assertEqual(runner.main(),1);run.assert_not_called()
 def test_symlinked_queue_and_task_are_rejected(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();q=json.loads(CONFIG.read_text())
   for task in q['tasks']:(root/task['command'][1]).touch()
   target=root/q['tasks'][0]['command'][1];target.unlink();target.symlink_to(root/q['tasks'][1]['command'][1])
   path=root/'queue.json';path.write_bytes(CONFIG.read_bytes())
   for current in (path,root/'link.json'):
    if current!=path:current.symlink_to(path)
    with self.subTest(symlink=current!=path),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',current),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
     self.assertEqual(runner.main(),1);run.assert_not_called()
if __name__=='__main__':unittest.main()
