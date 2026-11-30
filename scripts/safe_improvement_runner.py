#!/usr/bin/env python3
"""Run the bounded allowlisted safe improvement queue sequentially."""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,sys,time
from datetime import datetime,timezone
from pathlib import Path
try:
 from scripts.snapshot_budget_gate import evaluate as snapshot_evaluate
except ModuleNotFoundError:
 from snapshot_budget_gate import evaluate as snapshot_evaluate
ROOT=Path(__file__).resolve().parents[1];CONFIG=ROOT/'config/safe-improvement-queue.json';REPORT=ROOT/'reports/safe-improvement-queue.json'
if __package__ in (None, ''):
 sys.path.insert(0, str(ROOT))
from autopilot.safety import stop_requested
from autopilot.operations import atomic_json
# Review and update this independently maintained pin whenever the queue contract changes.
# It detects configuration drift, not malicious changes to the runner itself or task contents.
QUEUE_CONFIG_SHA256='23187cf116b7deba66903e73d03589015f9e7bd297e1df4e385e12ef2cda141d'
def unique_object(pairs):
 out={}
 for key,value in pairs:
  if key in out:raise ValueError('duplicate JSON object member')
  out[key]=value
 return out
MAX_QUEUE_BYTES=256*1024

def load_queue():
 if CONFIG.is_symlink() or not CONFIG.is_file():raise ValueError('queue contract missing or unsafe')
 if CONFIG.stat().st_size>MAX_QUEUE_BYTES:raise ValueError('queue contract size limit')
 with CONFIG.open('rb') as stream:data=stream.read(MAX_QUEUE_BYTES+1)
 if len(data)>MAX_QUEUE_BYTES:raise ValueError('queue contract size limit')
 digest=hashlib.sha256(data).hexdigest()
 # Parse before checking the digest so duplicate members are always rejected.
 q=json.loads(data,object_pairs_hook=unique_object)
 if digest!=QUEUE_CONFIG_SHA256:raise ValueError('queue contract checksum differs from reviewed pin')
 return q,digest

OWNER_PROPOSAL_SHA256 = "52e9f1a0ed32c528972670834ef6a7643c1da1a6b01b71cd0c52496826c77a1a"
OWNER_ORIGINAL_ALLOWLIST_SHA256 = "0a475b69e944d2b568976c4d2b43d7d724a85e707c8433feb9ff49238d2009ba"

def _checkout_authorized():
    try:
        try:
            from scripts import owner_validation_authorization as owner_review
        except ModuleNotFoundError:
            import owner_validation_authorization as owner_review
        return owner_review.runtime_authorized(ROOT, require_clean=False)
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        return False





def _task_environment():
    allowed = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR", "RUNNER_TEMP", "PYTHONPATH",
               "CI", "GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "GITHUB_WORKSPACE", "GITHUB_SHA", "GITHUB_REF",
               "OWNER_VALIDATION_CONTEXT", "OWNER_VALIDATION_HEAD", "OWNER_VALIDATION_REPOSITORY",
               "OWNER_VALIDATION_PR", "CONTROL_PLANE_STOP", "SNAPSHOT_BASE", "PYTEST_DISABLE_PLUGIN_AUTOLOAD")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.setdefault("PATH", "/usr/bin:/bin")
    env.update({'PYTHONDONTWRITEBYTECODE':'1', "GIT_NO_LAZY_FETCH": "1",
                "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1",
                "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": ""})
    return env

def main():
 if _checkout_authorized() is not True:
  print(json.dumps({
   'ok': False,
   'failure': 'EXACT_HEAD_CHECKOUT_NOT_AUTHORIZED',
   'tasks_completed': 0,
   'checkout_authorized': False,
   'historical_areas_inspected': False,
   'protected_blob_contents_read': False,
   'platform_managed_logs': 'NOT_VERIFIED_PLATFORM_MANAGED',
  }, sort_keys=True))
  return 1
 ap=argparse.ArgumentParser();ap.add_argument('--dry-run',action='store_true');a=ap.parse_args();fail=[]
 try:q,config_digest=load_queue();tasks=q['tasks'];lim=q['limits']
 except (OSError,ValueError,KeyError,TypeError,RecursionError):
  print(json.dumps({'ok':False,'failures':['queue contract is missing, invalid, ambiguous, unsafe or differs from reviewed pin']},indent=2));return 1
 if not isinstance(tasks,list) or not tasks or not isinstance(lim,dict) or not isinstance(q.get('boundaries'),dict):
  print(json.dumps({'ok':False,'failures':['queue contract has invalid structure']},indent=2));return 1
 if not all(isinstance(x,dict) for x in tasks) or [x.get('order') for x in tasks]!=list(range(1,len(tasks)+1)):fail.append('task order drift')
 if (type(lim.get('maximum_tasks_per_run')) is not int or len(tasks)!=lim['maximum_tasks_per_run'] or
     type(lim.get('maximum_total_seconds')) is not int or not 0<lim['maximum_total_seconds']<=240 or
     type(lim.get('maximum_seconds_per_task')) is not int or not 0<lim['maximum_seconds_per_task']<=35 or
     type(lim.get('retries_per_task')) is not int or lim['retries_per_task']!=0):fail.append('queue budget/retry drift')
 for x in tasks:
  c=x.get('command') if isinstance(x,dict) else None
  if not isinstance(c,list) or len(c)<2 or not all(isinstance(v,str) for v in c) or c[0]!='python3':
   fail.append('unsafe task command');continue
  target=Path(c[1]);full=ROOT/target
  if len(target.parts)!=2 or target.parts[0]!='scripts' or target.suffix!='.py' or target.name in ('.','..') or (ROOT/'scripts').is_symlink() or full.is_symlink() or not full.is_file() or full.resolve().parent!=(ROOT/'scripts').resolve():fail.append('unsafe or missing task target')
 if not q['boundaries'] or any(v is not False for v in q['boundaries'].values()):fail.append('unsafe queue boundary')
 budget,budget_fail=snapshot_evaluate(ROOT,os.environ.get('SNAPSHOT_BASE') or None)
 if budget_fail:fail.append('snapshot budget preflight blocked queue')
 if fail:
  print(json.dumps({'ok':False,'failures':fail,'snapshot_budget':budget},indent=2));return 1
 if a.dry_run:
  print(json.dumps({'ok':True,'dry_run':True,'tasks':len(tasks),'maximum_total_seconds':lim['maximum_total_seconds'],'retries':0,'commands':[' '.join(x['command']) for x in tasks]},indent=2));return 0
 start=time.monotonic();rows=[]
 for task in tasks:
  if stop_requested(ROOT)[0]:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'STOPPED','exit_code':None,'seconds':0,'output_tail':'control plane stopped'});break
  _,budget_fail=snapshot_evaluate(ROOT,os.environ.get('SNAPSHOT_BASE') or None)
  if budget_fail:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'BUDGET_BLOCKED','exit_code':None,'seconds':0,'output_tail':'snapshot budget exceeded; task not started'});continue
  if stop_requested(ROOT)[0]:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'STOPPED','exit_code':None,'seconds':0,'output_tail':'control plane stopped'});break
  # Authorization is a continuing prerequisite, not a start-only permit.
  if _checkout_authorized() is not True:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'AUTHORIZATION_CHANGED','exit_code':None,'seconds':0,'output_tail':'checkout authorization changed; task not started'});break
  # The snapshot preflight may itself consume time. Use its completion time,
  # not a stale preflight-start value, when deciding whether a task may start.
  elapsed=time.monotonic()-start
  if elapsed>=lim['maximum_total_seconds']:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'BUDGET_BLOCKED','exit_code':None,'seconds':0,'output_tail':'total run budget reached'});continue
  t=time.monotonic()
  try:
   # Only exit status is used. Do not buffer unbounded or private task output
   # in memory, and do not allow unattended tasks to wait on inherited stdin.
   r=subprocess.run([sys.executable,*task['command'][1:]],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=_task_environment(),timeout=min(lim['maximum_seconds_per_task'],lim['maximum_total_seconds']-elapsed))
   state='PASS' if r.returncode==0 else 'QUARANTINED_FAILED_THIS_RUN'
   # A STOP arriving in the final task must withdraw credit too: there may be
   # no next iteration to observe it. This is not mid-task cancellation.
   stopped=(stop_requested(ROOT)[0])
   authorized=_checkout_authorized() is True
   if not authorized:state='AUTHORIZATION_CHANGED'
   if stopped:state='STOPPED'
   # Task output can contain protected information. Never persist or publish it.
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':state,'exit_code':r.returncode,'seconds':round(time.monotonic()-t,3),'output_tail':'control plane stopped' if stopped else 'output withheld'})
   if stopped or not authorized:break
  except subprocess.TimeoutExpired:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'QUARANTINED_TIMEOUT_THIS_RUN','exit_code':None,'seconds':round(time.monotonic()-t,3),'output_tail':'task exceeded its time budget'})
  except OSError:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'QUARANTINED_FAILED_THIS_RUN','exit_code':None,'seconds':round(time.monotonic()-t,3),'output_tail':'task could not be started'})
 # Withdraw all success credit if authorization disappeared at any boundary,
 # even if a later observation would otherwise appear eligible again.
 authorization_lost=any(x['state']=='AUTHORIZATION_CHANGED' for x in rows)
 if _checkout_authorized() is not True:authorization_lost=True
 if authorization_lost:
  for row in rows:
   if row['state']=='PASS':
    row['state']='AUTHORIZATION_CHANGED';row['output_tail']='checkout authorization changed; success credit withdrawn'
 # STOP is sticky within a run, including an inspection failure or a signal
 # first observed after earlier tasks passed. Do not retain stale success credit.
 stopped_run=any(x['state']=='STOPPED' for x in rows) or stop_requested(ROOT)[0]
 if stopped_run:
  for row in rows:
   if row['state']=='PASS':
    row['state']='STOPPED';row['output_tail']='control plane stopped; success credit withdrawn'
 passed=sum(x['state']=='PASS' for x in rows);run_score=round(100*passed/len(tasks));ok=passed==len(tasks)
 report={'version':1,'generated_at_utc':datetime.now(timezone.utc).isoformat(),'config_sha256':config_digest,'score_name':q['score_name'],'score_scope':q['score_scope'],'run_score':run_score,'maximum':100,'tasks_configured':len(tasks),'tasks_passed':passed,'seconds':round(time.monotonic()-start,3),'ok':ok,'results':rows,'boundaries':q['boundaries'],'truth':q['truth']}
 try:
  atomic_json(REPORT,report)
 except (OSError,ValueError,TypeError,RecursionError):
  print(json.dumps({'ok':False,'failure':'REPORT_WRITE_FAILED','report_updated':False},sort_keys=True))
  return 1
 print(json.dumps({'ok':ok,'score_name':report['score_name'],'run_score':run_score,'tasks_passed':passed,'tasks_configured':len(tasks),'seconds':report['seconds'],'report':str(REPORT.relative_to(ROOT))},indent=2));return 0 if ok else 1
if __name__=='__main__':sys.exit(main())
