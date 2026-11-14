import contextlib,hashlib,io,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scripts import safe_improvement_runner as runner
ROOT=Path(__file__).resolve().parents[1];CONFIG=ROOT/'config/safe-improvement-queue.json';REPORT=ROOT/'reports/safe-improvement-queue.json'
class SafeImprovementRunnerTests(unittest.TestCase):
 def test_queue_is_bounded_ordered_and_non_mutating(self):
  x=json.loads(CONFIG.read_text());self.assertEqual(len(x['tasks']),42);self.assertEqual([r['order'] for r in x['tasks']],list(range(1,43)));self.assertEqual(x['limits']['retries_per_task'],0);self.assertLessEqual(x['limits']['maximum_total_seconds'],240);self.assertTrue(all(v is False for v in x['boundaries'].values()))
 def test_dry_run_validates_allowlist(self):
  # The live-owner bootstrap is tested separately; exercise the real queue and
  # budget here without requiring GitHub access from the offline unit suite.
  with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(sys,'argv',['runner','--dry-run']),contextlib.redirect_stdout(io.StringIO()) as output:
   self.assertEqual(runner.main(),0)
  x=json.loads(output.getvalue());self.assertTrue(x['ok']);self.assertEqual(x['tasks'],42);self.assertEqual(x['retries'],0)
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
     with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'CONFIG',path),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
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
     with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',path),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
      self.assertEqual(runner.main(),1);run.assert_not_called()
 def test_task_output_is_never_persisted_or_emitted(self):
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
   q={'tasks':[{'order':1,'id':'fixture','lane':'fixture','command':['python3','scripts/fixture.py']}],
      'limits':{'maximum_tasks_per_run':1,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
      'boundaries':{'publish':False},'score_name':'fixture score','score_scope':'fixture only','truth':'fixture'}
   data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
   result=SimpleNamespace(returncode=0,stdout='private-fixture-output',stderr='private-fixture-error')
   with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',return_value=result),contextlib.redirect_stdout(io.StringIO()) as output:
    self.assertEqual(runner.main(),0)
   text=report.read_text()+output.getvalue();self.assertNotIn('private-fixture-output',text);self.assertNotIn('private-fixture-error',text);self.assertIn('output withheld',text)
 def test_stop_file_prevents_later_queued_tasks(self):
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
   tasks=[{'order':n,'id':str(n),'lane':'fixture','command':['python3','scripts/fixture.py']} for n in (1,2)]
   q={'tasks':tasks,'limits':{'maximum_tasks_per_run':2,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
   data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
   def run(*args,**kwargs):
    (root/'STOP').touch();return SimpleNamespace(returncode=0,stdout='',stderr='')
   with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(runner.subprocess,'run',side_effect=run) as execute,contextlib.redirect_stdout(io.StringIO()):
    self.assertEqual(runner.main(),1)
   execute.assert_called_once();self.assertEqual(json.loads(report.read_text())['results'][-1]['state'],'STOPPED')
 def test_symlinked_queue_and_task_are_rejected(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();q=json.loads(CONFIG.read_text())
   for task in q['tasks']:(root/task['command'][1]).touch()
   target=root/q['tasks'][0]['command'][1];target.unlink();target.symlink_to(root/q['tasks'][1]['command'][1])
   path=root/'queue.json';path.write_bytes(CONFIG.read_bytes())
   for current in (path,root/'link.json'):
    if current!=path:current.symlink_to(path)
    with self.subTest(symlink=current!=path),patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',current),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
     self.assertEqual(runner.main(),1);run.assert_not_called()
if __name__=='__main__':unittest.main()
