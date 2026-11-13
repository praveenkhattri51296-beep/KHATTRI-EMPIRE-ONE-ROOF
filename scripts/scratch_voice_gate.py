#!/usr/bin/env python3
"""Fail closed on EP01 scratch voice truth and exact file hashes."""
from __future__ import annotations
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/'toonbaazi/production/episodes/tb-s01e01';D=EP/'scratch-table-read'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 x=json.loads((D/'receipt.json').read_text(encoding='utf-8'));fail=[];script=EP/'ultimate-battle/version-b-event-level.md';clips=x.get('clips',[])
 if x.get('candidate_sha256')!=sha(script):fail.append('candidate hash drift')
 if len(clips)!=8 or x.get('technical_summary',{}).get('clips')!=8:fail.append('clip count drift')
 for row in clips:
  p=D/row.get('file','')
  if not p.is_file() or p.stat().st_size<1000 or sha(p)!=row.get('sha256'):fail.append('clip missing/hash drift: '+row.get('file','unknown'))
  if row.get('human_listening_state')!='pending' or row.get('performance_disposition') is not None:fail.append('listening evidence overstated')
  if row.get('voice_assignment')!='auto_assigned_after_owner_skipped_audition_not_owner_selected':fail.append('voice selection overstated')
 if x.get('score') is not None:fail.append('performance score manufactured')
 if any(v is not False for v in x.get('boundaries',{}).values()):fail.append('truth boundary drift')
 out={'ok':not fail,'scope':x.get('scope'),'clips':len(clips),'candidate_sha256':sha(script),'human_listening':False,'table_read_passed':False,'performance_score':None,'failures':fail,'truth':x.get('truth')}
 print(json.dumps(out,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
