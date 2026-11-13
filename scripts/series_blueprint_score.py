#!/usr/bin/env python3
"""Verify the scoped Toonbaazi blueprint ambition score."""
from __future__ import annotations
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 x=json.loads((ROOT/'toonbaazi/production/series-blueprint-score.json').read_text(encoding='utf-8'));fail=[];rub=x.get('rubric',{});raw=0;maximum=0
 for name,row in rub.items():
  maximum+=row.get('maximum',0);raw+=row.get('score',0)
  if not (ROOT/row.get('evidence','')).is_file():fail.append(name+': evidence missing')
  if not 0<=row.get('score',-1)<=row.get('maximum',-1):fail.append(name+': invalid score')
 if maximum!=100:fail.append('rubric maximum is not 100')
 if raw!=x.get('raw_score') or x.get('reported_score')!=min(raw,x.get('evidence_cap',0)):fail.append('score arithmetic/cap drift')
 if x.get('reported_score')>=100:fail.append('blueprint improperly claims 100')
 if len(x.get('missing_for_100',[]))<5:fail.append('missing evidence hidden')
 report={'ok':not fail,'scope':x.get('scope'),'score':x.get('reported_score'),'maximum':100,'status':x.get('status'),'evidence_cap':x.get('evidence_cap'),'missing_for_100':x.get('missing_for_100'),'failures':fail,'truth':x.get('truth')}
 print(json.dumps(report,indent=2,ensure_ascii=False));return 0 if not fail else 1
if __name__=='__main__':raise SystemExit(main())
