#!/usr/bin/env python3
"""Verify parent workboard score arithmetic, continuity and fail-closed boundaries."""
from __future__ import annotations
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];P=ROOT/'config/ultimate-master-workboard.json'
def main():
 x=json.loads(P.read_text());fail=[];lines={r['name']:r for r in x.get('score_lines',[])}
 expected={'CH2 Toonbaazi mission readiness':36,'Backend integrity':100,'Recovery scoped readiness':100,'Arena improvement delivery':68,'Safe queue latest run':100}
 try:
  from scripts.ch1_owner_receipt_gate import evaluate as receipt_evaluate
 except ModuleNotFoundError:
  from ch1_owner_receipt_gate import evaluate as receipt_evaluate
 receipt, receipt_fail = receipt_evaluate(ROOT)
 pair=(lines.get('Overall mission completion',{}).get('earned'),lines.get('CH1 Unfortunately Human readiness',{}).get('earned'))
 if pair != (52,47) and not (pair == (63,83) and not receipt_fail and receipt.get('state') == 'VERIFIED_READ_ONLY_OWNER_CONTROL'):
  fail.append('CH1/mission score unsupported by current receipt')
 for name,val in expected.items():
  if lines.get(name,{}).get('earned')!=val:fail.append(name+' score drift')
 dims=x.get('arena_improvement',{}).get('dimensions',[])
 if len(dims)!=10 or sum(r.get('maximum',0) for r in dims)!=100 or sum(r.get('earned',0) for r in dims)!=68:fail.append('Arena improvement arithmetic drift')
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
if __name__=='__main__':sys.exit(main())
