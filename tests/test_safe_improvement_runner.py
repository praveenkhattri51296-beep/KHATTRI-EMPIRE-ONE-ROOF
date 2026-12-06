import contextlib,hashlib,io,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scripts import safe_improvement_runner as runner
ROOT=Path(__file__).resolve().parents[1];CONFIG=ROOT/'config/safe-improvement-queue.json';REPORT=ROOT/'reports/safe-improvement-queue.json'
class SafeImprovementRunnerTests(unittest.TestCase):
 def test_queue_is_bounded_ordered_and_non_mutating(self):
  x=json.loads(CONFIG.read_text());self.assertEqual(len(x['tasks']),42);self.assertEqual([r['order'] for r in x['tasks']],list(range(1,43)));self.assertEqual(x['limits']['retries_per_task'],0);self.assertLessEqual(x['limits']['maximum_total_seconds'],240);self.assertTrue(all(v is False for v in x['boundaries'].values()))
 def test_dry_run_validates_allowlist(self):
  # Exercise the real pinned queue independently of checkout/Git availability.
  # Budget refusal is covered separately with the real gate in a non-Git fixture.
  with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner','--dry-run']),contextlib.redirect_stdout(io.StringIO()) as output:
   self.assertEqual(runner.main(),0)
  x=json.loads(output.getvalue());self.assertTrue(x['ok']);self.assertEqual(x['tasks'],42);self.assertEqual(x['retries'],0)
 def test_real_budget_gate_refuses_non_git_checkout_without_execution(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();q=json.loads(CONFIG.read_text())
   for task in q['tasks']:(root/task['command'][1]).touch()
   for flags in ([],['--dry-run']):
    with self.subTest(flags=flags),patch.object(runner,'ROOT',root),patch.object(runner,'_checkout_authorized',return_value=True),patch.object(sys,'argv',['runner',*flags]),contextlib.redirect_stdout(io.StringIO()) as output:
     # Do not mock subprocess: this must actually exercise Git's refusal.
     self.assertEqual(runner.main(),1)
    result=json.loads(output.getvalue())
    self.assertIn('snapshot budget preflight blocked queue',result['failures'])
    self.assertFalse((root/'reports/safe-improvement-queue.json').exists())
 def test_budget_refusal_never_starts_tasks_or_overwrites_report(self):
  for flags in ([],['--dry-run']):
   with self.subTest(flags=flags),tempfile.TemporaryDirectory() as temp:
    report=Path(temp)/'report.json';report.write_text('previous evidence')
    with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'REPORT',report),patch.object(runner,'snapshot_evaluate',return_value=({'ok':False},['fixture budget refusal'])),patch.object(sys,'argv',['runner',*flags]),patch.object(runner.subprocess,'run') as execute,contextlib.redirect_stdout(io.StringIO()) as output:
     self.assertEqual(runner.main(),1)
    execute.assert_not_called();self.assertEqual(report.read_text(),'previous evidence')
    self.assertIn('snapshot budget preflight blocked queue',json.loads(output.getvalue())['failures'])
 def test_task_environment_drops_credentials_and_disables_git_transport(self):
  with patch.dict(runner.os.environ,{'PATH':'/usr/bin:/bin','GITHUB_TOKEN':'fixture-private','AWS_SECRET_ACCESS_KEY':'fixture-private','GIT_CONFIG_GLOBAL':'/fixture/private','CONTROL_PLANE_STOP':'1','GIT_ALLOW_PROTOCOL':'https'},clear=True):
   env=runner._task_environment()
  self.assertNotIn('GITHUB_TOKEN',env);self.assertNotIn('AWS_SECRET_ACCESS_KEY',env)
  self.assertEqual(env['CONTROL_PLANE_STOP'],'1');self.assertEqual(env['GIT_ALLOW_PROTOCOL'],'')
  self.assertEqual(env['GIT_CONFIG_GLOBAL'],runner.os.devnull)
  self.assertEqual(env['GIT_TERMINAL_PROMPT'],'0');self.assertEqual(env['GIT_NO_LAZY_FETCH'],'1')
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
   with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',return_value=result) as execute,contextlib.redirect_stdout(io.StringIO()) as output:
    self.assertEqual(runner.main(),0)
   # Private/noisy output must not even be buffered before being discarded.
   kwargs=execute.call_args.kwargs
   for stream in ('stdin','stdout','stderr'):
    self.assertEqual(kwargs[stream],subprocess.DEVNULL)
   self.assertNotIn('capture_output',kwargs)
   self.assertGreater(kwargs['timeout'],0)
   self.assertLessEqual(kwargs['timeout'],5)
   text=report.read_text()+output.getvalue();self.assertNotIn('private-fixture-output',text);self.assertNotIn('private-fixture-error',text);self.assertIn('output withheld',text)
 def test_canonical_stop_inspection_and_late_stop_keep_credit(self):
  # Owner no-stop policy: STOP markers (even uninspectable or late) never
  # halt a queue run or withdraw credit.
  from types import SimpleNamespace
  for mode in ('inspection_denied','late_stop'):
   with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
    q={'tasks':[{'order':n,'id':str(n),'lane':'fixture','command':['python3','scripts/fixture.py']} for n in (1,2)],
       'limits':{'maximum_tasks_per_run':2,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
       'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
    data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
    checks=0
    def budget(*args):
     nonlocal checks
     checks+=1
     if mode=='late_stop' and checks==3:(root/'STOP').touch()
     return {'ok':True},[]
    original_lstat=Path.lstat
    def inspect(path,*args,**kwargs):
     if mode=='inspection_denied' and path==root/'STOP':raise PermissionError('synthetic inspection denial')
     return original_lstat(path,*args,**kwargs)
    with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',side_effect=budget),patch.object(Path,'lstat',inspect),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as execute,contextlib.redirect_stdout(io.StringIO()):
     self.assertEqual(runner.main(),0)
    self.assertEqual(execute.call_count,2)
    result=json.loads(report.read_text());self.assertEqual(result['tasks_passed'],2);self.assertEqual(result['run_score'],100)
    self.assertTrue(all(row['state']=='PASS' for row in result['results']))

 def test_report_replace_failure_preserves_previous_evidence_and_fails_closed(self):
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
   report=root/'report.json';report.write_bytes(b'previous-evidence-fixture')
   q={'tasks':[{'order':1,'id':'fixture','lane':'fixture','command':['python3','scripts/fixture.py']}],
      'limits':{'maximum_tasks_per_run':1,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
      'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
   with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'REPORT',report),patch.object(runner,'load_queue',return_value=(q,'0'*64)),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=0)),patch.object(runner.os,'replace',side_effect=OSError('private-fixture-path')),contextlib.redirect_stdout(io.StringIO()) as output:
    self.assertEqual(runner.main(),1)
   self.assertEqual(report.read_bytes(),b'previous-evidence-fixture')
   self.assertFalse(list(root.glob('.report.json.*.tmp')))
   result=json.loads(output.getvalue());self.assertFalse(result['ok'])
   self.assertEqual(result['failure'],'REPORT_WRITE_FAILED')
   self.assertNotIn('private-fixture-path',output.getvalue())

 def test_stop_file_does_not_prevent_later_queued_tasks(self):
  # Owner no-stop policy: a STOP file created by one child does not stop the queue.
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
   tasks=[{'order':n,'id':str(n),'lane':'fixture','command':['python3','scripts/fixture.py']} for n in (1,2)]
   q={'tasks':tasks,'limits':{'maximum_tasks_per_run':2,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
   data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
   def run(*args,**kwargs):
    (root/'STOP').touch();return SimpleNamespace(returncode=0,stdout='',stderr='')
   with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.object(sys,'argv',['runner']),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(runner.subprocess,'run',side_effect=run) as execute,contextlib.redirect_stdout(io.StringIO()):
    self.assertEqual(runner.main(),0)
   self.assertEqual(execute.call_count,2);self.assertEqual(json.loads(report.read_text())['results'][-1]['state'],'PASS')
 def test_final_task_stop_marker_keeps_credit(self):
  from types import SimpleNamespace
  for mode in ('file','environment','dangling_link'):
   with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
    q={'tasks':[{'order':1,'id':'fixture','lane':'fixture','command':['python3','scripts/fixture.py']}],
       'limits':{'maximum_tasks_per_run':1,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
       'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
    data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
    def execute(*args,**kwargs):
     if mode=='environment':runner.os.environ['CONTROL_PLANE_STOP']='stop'
     elif mode=='dangling_link':(root/'STOP').symlink_to(root/'absent-fixture')
     else:(root/'STOP').touch()
     return SimpleNamespace(returncode=0)
    with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',side_effect=execute) as run,contextlib.redirect_stdout(io.StringIO()):
     self.assertEqual(runner.main(),0)
    run.assert_called_once();result=json.loads(report.read_text())
    self.assertTrue(result['ok']);self.assertEqual(result['run_score'],100);self.assertEqual(result['tasks_passed'],1)
    self.assertEqual(len(result['results']),1);self.assertEqual(result['results'][0]['state'],'PASS')
 def test_real_child_stop_marker_does_not_stop_next_child_or_leak_output(self):
  # Owner no-stop policy: the next child still runs; output stays withheld.
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir()
   (root/'scripts/first.py').write_text("from pathlib import Path\nprint('private-child-fixture')\nPath('STOP').touch()\n")
   (root/'scripts/second.py').write_text("from pathlib import Path\nPath('unexpected-second-child').touch()\n")
   q={'tasks':[{'order':n,'id':name,'lane':'fixture','command':['python3','scripts/'+name+'.py']} for n,name in enumerate(('first','second'),1)],
      'limits':{'maximum_tasks_per_run':2,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
      'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
   data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
   # Real local Python children, no network/service/owner authorization claim.
   with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',return_value=({'ok':True},[])),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(sys,'argv',['runner']),contextlib.redirect_stdout(io.StringIO()) as output:
    self.assertEqual(runner.main(),0)
   self.assertTrue((root/'STOP').is_file());self.assertTrue((root/'unexpected-second-child').exists())
   result=json.loads(report.read_text());self.assertEqual(len(result['results']),2)
   self.assertTrue(all(row['state']=='PASS' for row in result['results']));self.assertEqual(result['tasks_passed'],2)
   self.assertNotIn('private-child-fixture',report.read_text()+output.getvalue())
 def test_oversized_and_deep_queue_inputs_never_start_tasks(self):
  variants=[b' '*(runner.MAX_QUEUE_BYTES+1),b'{"x":'+b'['*5000+b'0'+b']'*5000+b'}']
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'queue.json'
   for raw in variants:
    path.write_bytes(raw)
    with self.subTest(size=len(raw)),patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'CONFIG',path),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run') as execute,contextlib.redirect_stdout(io.StringIO()) as output:
     self.assertEqual(runner.main(),1)
    execute.assert_not_called();self.assertFalse(json.loads(output.getvalue())['ok'])
    self.assertNotIn(str(path),output.getvalue())
 def test_queue_read_is_bounded_even_if_metadata_understates_growth(self):
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'queue.json';path.write_text('{}')
   stream=io.BytesIO(b'x'*(runner.MAX_QUEUE_BYTES+100))
   with patch.object(runner,'CONFIG',path),patch.object(Path,'open',return_value=stream),patch.object(stream,'read',wraps=stream.read) as read:
    with self.assertRaisesRegex(ValueError,'size limit'):
     runner.load_queue()
    read.assert_called_once_with(runner.MAX_QUEUE_BYTES+1)
 def test_slow_preflight_rechecks_time_and_stop_before_task_start(self):
  from types import SimpleNamespace
  for preflight_seconds,stop in ((31,False),(29.5,False),(1,True)):
   with self.subTest(seconds=preflight_seconds,stop=stop),tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
    q={'tasks':[{'order':1,'id':'fixture','lane':'fixture','command':['python3','scripts/fixture.py']}],
       'limits':{'maximum_tasks_per_run':1,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
       'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
    data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
    clock=[0.0];checks=[0]
    def budget(*args):
     checks[0]+=1
     if checks[0]>1:
      clock[0]=preflight_seconds
      if stop:(root/'STOP').touch()
     return {'ok':True},[]
    with patch.object(runner,'_checkout_authorized',return_value=True),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',side_effect=budget),patch.object(runner.time,'monotonic',side_effect=lambda:clock[0]),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as execute,contextlib.redirect_stdout(io.StringIO()):
     rc=runner.main()
    row=json.loads(report.read_text())['results'][0]
    if preflight_seconds>=30:
     execute.assert_not_called();self.assertEqual(row['state'],'BUDGET_BLOCKED');self.assertEqual(rc,1)
    else:
     # Owner no-stop policy: a STOP marker never blocks a task start.
     execute.assert_called_once();self.assertEqual(execute.call_args.kwargs['timeout'],min(5.0,30.0-preflight_seconds));self.assertEqual(rc,0);self.assertEqual(row['state'],'PASS')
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
 def test_authorization_loss_before_or_after_task_withdraws_queue_credit(self):
  from types import SimpleNamespace
  for mode in ('preflight','task','final'):
   with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'scripts').mkdir();(root/'scripts/fixture.py').write_text('pass\n')
    q={'tasks':[{'order':1,'id':'fixture','lane':'fixture','command':['python3','scripts/fixture.py']}],
       'limits':{'maximum_tasks_per_run':1,'maximum_total_seconds':30,'maximum_seconds_per_task':5,'retries_per_task':0},
       'boundaries':{'publish':False},'score_name':'fixture','score_scope':'fixture','truth':'fixture'}
    data=json.dumps(q).encode();config=root/'queue.json';config.write_bytes(data);report=root/'report.json'
    authorized=True;checks=0
    def auth():
     nonlocal checks
     checks+=1
     return authorized and not (mode=='final' and checks>=4)
    def budget(*args):
     nonlocal authorized
     if mode=='preflight':authorized=False
     return {'ok':True},[]
    def execute(*args,**kwargs):
     nonlocal authorized
     if mode=='task':authorized=False
     return SimpleNamespace(returncode=0)
    with patch.object(runner,'_checkout_authorized',side_effect=auth),patch.object(runner,'ROOT',root),patch.object(runner,'CONFIG',config),patch.object(runner,'REPORT',report),patch.object(runner,'QUEUE_CONFIG_SHA256',hashlib.sha256(data).hexdigest()),patch.object(runner,'snapshot_evaluate',side_effect=budget),patch.dict(runner.os.environ,{'CONTROL_PLANE_STOP':'0'}),patch.object(sys,'argv',['runner']),patch.object(runner.subprocess,'run',side_effect=execute) as run,contextlib.redirect_stdout(io.StringIO()):
     self.assertEqual(runner.main(),1)
    result=json.loads(report.read_text());self.assertEqual(result['tasks_passed'],0);self.assertEqual(result['run_score'],0)
    self.assertEqual(result['results'][0]['state'],'AUTHORIZATION_CHANGED')
    self.assertEqual(run.call_count,0 if mode=='preflight' else 1)
if __name__=='__main__':unittest.main()
