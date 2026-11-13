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
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--dry-run',action='store_true');a=ap.parse_args();q=json.loads(CONFIG.read_text());tasks=q['tasks'];fail=[]
 if [x['order'] for x in tasks]!=list(range(1,len(tasks)+1)):fail.append('task order drift')
 lim=q['limits'];
 if len(tasks)>lim['maximum_tasks_per_run'] or lim['retries_per_task']!=0:fail.append('queue budget/retry drift')
 allowed={tuple(x['command']) for x in tasks}
 for x in tasks:
  c=x['command']
  if tuple(c) not in allowed or len(c)<2 or c[0]!='python3' or not c[1].startswith('scripts/') or not (ROOT/c[1]).is_file():fail.append('unsafe command: '+x.get('id','unknown'))
 if any(v is not False for v in q['boundaries'].values()):fail.append('unsafe queue boundary')
 budget,budget_fail=snapshot_evaluate(ROOT,os.environ.get('SNAPSHOT_BASE') or None)
 if budget_fail:fail.append('snapshot budget preflight blocked queue')
 if fail:
  print(json.dumps({'ok':False,'failures':fail,'snapshot_budget':budget},indent=2));return 1
 if a.dry_run:
  print(json.dumps({'ok':True,'dry_run':True,'tasks':len(tasks),'maximum_total_seconds':lim['maximum_total_seconds'],'retries':0,'commands':[' '.join(x['command']) for x in tasks]},indent=2));return 0
 start=time.monotonic();rows=[]
 for task in tasks:
  elapsed=time.monotonic()-start
  _,budget_fail=snapshot_evaluate(ROOT,os.environ.get('SNAPSHOT_BASE') or None)
  if budget_fail:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'BUDGET_BLOCKED','exit_code':None,'seconds':0,'output_tail':'snapshot budget exceeded; task not started'});continue
  if elapsed>=lim['maximum_total_seconds']:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'BUDGET_BLOCKED','exit_code':None,'seconds':0,'output_tail':'total run budget reached'});continue
  t=time.monotonic()
  try:
   r=subprocess.run(task['command'],cwd=ROOT,text=True,capture_output=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=min(lim['maximum_seconds_per_task'],lim['maximum_total_seconds']-elapsed))
   output=(r.stdout+'\n'+r.stderr).strip();state='PASS' if r.returncode==0 else 'QUARANTINED_FAILED_THIS_RUN'
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':state,'exit_code':r.returncode,'seconds':round(time.monotonic()-t,3),'output_tail':output[-1200:]})
  except subprocess.TimeoutExpired as e:
   rows.append({'order':task['order'],'id':task['id'],'lane':task['lane'],'state':'QUARANTINED_TIMEOUT_THIS_RUN','exit_code':None,'seconds':round(time.monotonic()-t,3),'output_tail':str(e)[-1200:]})
 passed=sum(x['state']=='PASS' for x in rows);run_score=round(100*passed/len(tasks));ok=passed==len(tasks)
 report={'version':1,'generated_at_utc':datetime.now(timezone.utc).isoformat(),'config_sha256':digest(CONFIG),'score_name':q['score_name'],'score_scope':q['score_scope'],'run_score':run_score,'maximum':100,'tasks_configured':len(tasks),'tasks_passed':passed,'seconds':round(time.monotonic()-start,3),'ok':ok,'results':rows,'boundaries':q['boundaries'],'truth':q['truth']}
 REPORT.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n');print(json.dumps({'ok':ok,'score_name':report['score_name'],'run_score':run_score,'tasks_passed':passed,'tasks_configured':len(tasks),'seconds':report['seconds'],'report':str(REPORT.relative_to(ROOT))},indent=2));return 0 if ok else 1
if __name__=='__main__':sys.exit(main())
