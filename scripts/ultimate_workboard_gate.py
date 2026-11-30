#!/usr/bin/env python3
"""Verify parent workboard score arithmetic, continuity and fail-closed boundaries."""
from __future__ import annotations
import json,sys
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];P=ROOT/'config/ultimate-master-workboard.json'
if __package__ in (None, ''):sys.path.insert(0,str(ROOT))
from scripts.v1_release_evidence import _read, _object
STATUS_MAX_BYTES=1_000_000
def _load_status_report():
 path=ROOT/'reports/ultimate-status.json'
 try:
  raw,_=_read(path,STATUS_MAX_BYTES)
  value=_object(raw)
 except (OSError,UnicodeError,ValueError,RecursionError):return None
 if not isinstance(value,dict):return None
 # A JSON object alone is not usable score evidence. Refuse malformed inputs
 # before board arithmetic or any dependent receipt/authority inspection.
 for key in ('mission_completion_score','system_integrity_score'):
  if type(value.get(key)) is not int or not 0<=value[key]<=100:return None
 breakdown=value.get('mission_breakdown')
 if not isinstance(breakdown,dict):return None
 for key in ('ch1','toonbaazi','recovery'):
  row=breakdown.get(key)
  if not isinstance(row,dict):return None
  earned=row.get('earned');possible=row.get('possible')
  if (type(earned) is not int or type(possible) is not int
      or not 0<=earned<=possible or possible<=0):return None
 return value
def _load_board():
 raw,_=_read(P.absolute(),STATUS_MAX_BYTES)
 board=_object(raw)
 rows=board.get('score_lines')
 if not isinstance(rows,list) or not rows:raise ValueError('invalid score lines')
 names=set()
 for row in rows:
  if not isinstance(row,dict):raise ValueError('invalid score line')
  name=row.get('name')
  if not isinstance(name,str) or not name.strip() or name in names:raise ValueError('ambiguous score line')
  names.add(name)
  earned=row.get('earned');possible=row.get('possible')
  if (type(earned) is not int or type(possible) is not int
      or not 0<=earned<=possible or possible<=0):raise ValueError('invalid score domain')
 return board

def _main():
 status=_load_status_report()
 if status is None:
  print(json.dumps({'ok':False,'failures':['current ultimate-status report is missing, unsafe, oversized, or invalid'],'truth':'Gate stopped without regenerating reports or running child audits.'},indent=2,ensure_ascii=False));return 1
 x=_load_board();fail=[];lines={r['name']:r for r in x['score_lines']}
 breakdown=status['mission_breakdown']
 expected={'CH2 Toonbaazi mission readiness':round(100*breakdown['toonbaazi']['earned']/breakdown['toonbaazi']['possible']),'Backend integrity':status['system_integrity_score'],'Recovery scoped readiness':round(100*breakdown['recovery']['earned']/breakdown['recovery']['possible']),'Arena improvement delivery':66}
 # These rows compare percentage numerators, not arbitrary fraction scores.
 # Matching earned points with a different denominator misstates readiness.
 percentage_names=set(expected)|{'Overall mission completion','CH1 Unfortunately Human readiness','Safe queue recorded snapshot'}
 if any(lines.get(name,{}).get('possible')!=100 for name in percentage_names):
  fail.append('workboard percentage denominator must remain 100')
 try:
  from scripts.ch1_owner_receipt_gate import evaluate as receipt_evaluate
 except ModuleNotFoundError:
  from ch1_owner_receipt_gate import evaluate as receipt_evaluate
 receipt, receipt_fail = receipt_evaluate(ROOT)
 pair=(lines.get('Overall mission completion',{}).get('earned'),lines.get('CH1 Unfortunately Human readiness',{}).get('earned'))
 expected_pair=(status['mission_completion_score'],round(100*breakdown['ch1']['earned']/breakdown['ch1']['possible']))
 if pair != expected_pair:
  fail.append('mission/CH1 score differs from the current status evidence')
 for name,val in expected.items():
  if lines.get(name,{}).get('earned')!=val:fail.append(name+' score drift')
 queue=lines.get('Safe queue recorded snapshot',{})
 passed=queue.get('tasks_passed'); configured=queue.get('tasks_configured'); earned=queue.get('earned')
 try:
  timestamp=datetime.fromisoformat(queue.get('recorded_at_utc','').replace('Z','+00:00'))
  timestamp_valid=timestamp.utcoffset() is not None
 except (TypeError,ValueError,AttributeError):
  timestamp_valid=False
 counts_valid=type(passed) is int and type(configured) is int and 0<=passed<=configured and configured>0
 if (not counts_valid or type(earned) is not int or queue.get('possible')!=100 or not timestamp_valid
     or (counts_valid and (earned!=round(100*passed/configured) or queue.get('state')!=f'SNAPSHOT NOT LIVE · {passed}/{configured} CHECKS'))):
  fail.append('safe queue snapshot must have consistent counts, a timestamp and a not-live label')
 dims=x.get('arena_improvement',{}).get('dimensions',[])
 if len(dims)!=10 or sum(r.get('maximum',0) for r in dims)!=100 or sum(r.get('earned',0) for r in dims)!=66:fail.append('Arena improvement arithmetic drift')
 work_lines=x.get('work_lines',[])
 if lines.get('CH2 Toonbaazi mission readiness',{}).get('state')!='PENDING_LAST_PRESERVED_PLANNING':fail.append('CH2 score presentation conflicts with strict progression')
 if len(work_lines)!=7 or len(x.get('scheduled',[]))!=6:fail.append('parent work line coverage drift')
 bridge=next((row for row in work_lines if row.get('name')=='Laptop Owner-Approved Bridge'),{})
 if bridge.get('score')!=0 or bridge.get('process_completion')!=100 or bridge.get('process_state')!='CONTRACT_READY_NO_DEVICE_AGENT_NO_REMOTE_ACCESS':fail.append('laptop bridge truth drift')
 if not work_lines or work_lines[-1].get('name')!='CH2 Toonbaazi — Pending Last':fail.append('CH2 is not pending last')
 for p in x.get('continuity',{}).get('must_read',[]):
  if not (ROOT/p).is_file():fail.append('missing continuity authority: '+p)
 if x.get('toonbaazi_role_count')!=22:fail.append('Toonbaazi role coverage drift')
 if any(v is not False for v in x.get('boundaries',{}).values()):fail.append('unsafe or overstated parent boundary')
 out={'ok':not fail,'scores':{k:v['earned'] for k,v in lines.items()},'arena_dimensions':len(dims),'work_lines':len(x.get('work_lines',[])),'toonbaazi_roles':x.get('toonbaazi_role_count'),'failures':fail,'truth':x.get('truth')};print(json.dumps(out,indent=2,ensure_ascii=False));return 1 if fail else 0
def main():
 try:return _main()
 except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,OverflowError):
  print(json.dumps({'ok':False,'failures':['parent workboard input is unavailable, malformed or unsafe'],
                    'truth':'No report regeneration or approval performed.'}));return 1
if __name__=='__main__':sys.exit(main())
