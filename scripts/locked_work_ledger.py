#!/usr/bin/env python3
"""Verify permanent locked-work recall and pending-chain integrity."""
from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main()->int:
 p=argparse.ArgumentParser();p.add_argument('--verify',action='store_true');p.parse_args()
 ledger=json.loads((ROOT/'config/locked-work-ledger.json').read_text(encoding='utf-8'))
 memory=json.loads((ROOT/'config/owner-operating-memory.json').read_text(encoding='utf-8'))
 failures=[]; rows=ledger.get('locked_work',[]); ids=[x.get('id') for x in rows]
 if len(rows)<9 or len(ids)!=len(set(ids)): failures.append('locked-work ledger missing or duplicate IDs')
 if ledger.get('recall_phrase')!='locked work dikhao': failures.append('recall phrase drift')
 if ledger.get('recall_aliases',{}).get('CH2')!='Active internal subproject under ULTIMATE EXTREME GOD-TIER: TOONBAAZI ULTIMATE EXTREME GOD TIER; public identity remains Toonbaazi.': failures.append('CH2 current-project hierarchy drift')
 if any(not x.get('emoji','').endswith('🔒✅') for x in rows): failures.append('locked item emoji drift')
 policy=ledger.get('unlock_policy',{})
 for key in ('silent_unlock_forbidden','automatic_unlock_forbidden','exact_lock_id_required','impact_preview_required','new_receipt_required'):
  if policy.get(key) is not True: failures.append('unlock policy drift: '+key)
 pending=memory.get('numbered_pending',[])
 if [x.get('number') for x in pending]!=list(range(1,len(pending)+1)): failures.append('pending chain drift')
 truth=json.loads((ROOT/'toonbaazi/truth.json').read_text(encoding='utf-8'))
 active=(ROOT/truth['active_episode']['script_path']).read_bytes()
 expected=hashlib.sha256(active).hexdigest()
 candidate=next((x for x in rows if x.get('id')=='ep01_active_candidate'),{})
 if candidate.get('candidate_sha256')!=expected: failures.append('active candidate hash drift')
 page=(ROOT/'dashboard/lock-screen.html').read_text(encoding='utf-8')
 for marker in ('🏆 ULTIMATE','🔒✅ LOCKED WORK','⏳ PENDING WORK','locked work dikhao'):
  if marker not in page: failures.append('lock-screen marker missing: '+marker)
 report={'ok':not failures,'locked_items':len(rows),'pending_items':len(pending),'recall_phrase':ledger.get('recall_phrase'),'active_candidate_sha256':expected,'failures':failures}
 print(json.dumps(report,indent=2,ensure_ascii=False));return 0 if not failures else 1
if __name__=='__main__': raise SystemExit(main())
