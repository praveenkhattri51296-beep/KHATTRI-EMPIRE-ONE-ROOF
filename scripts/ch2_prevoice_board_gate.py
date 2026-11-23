#!/usr/bin/env python3
"""Verify the line-wise CH2 blueprint-to-voice board without score inflation."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];P=ROOT/'toonbaazi/production/episodes/tb-s01e01/ch2-pre-voice-master-board.json';SCRIPT=ROOT/'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md'
def main():
 x=json.loads(P.read_text());fail=[];lines=x.get('lines',[])
 if [r.get('order') for r in lines]!=list(range(1,20)):fail.append('line order drift')
 if any(r.get('process_completion_score')!=100 or r.get('process_state')!='GREEN_100_COMPLETED_PROCESS' for r in lines):fail.append('completed process line is not green 100')
 if [r.get('quality_evidence_score') for r in lines if r.get('quality_evidence_score')!=100]!=[87,60,84,84,84,84,None,None,None,None]:fail.append('quality evidence scores inflated or drifted')
 if x.get('green_100_process_lines')!=19 or x.get('honest_non_100_quality_lines')!=10:fail.append('line counts drift')
 if x.get('candidate_sha256')!=hashlib.sha256(SCRIPT.read_bytes()).hexdigest() or x.get('production_revision')!=4:fail.append('Revision 4 hash binding drift')
 for row in lines:
  if not (ROOT/row.get('evidence','')).is_file():fail.append('missing line evidence: '+row.get('name','unknown'))
 pre=next((r for r in lines if r.get('name')=='Pre-voice preparation'),{})
 if pre.get('process_completion_score')!=100 or pre.get('quality_evidence_score')!=100 or 'pre-voice preparation' not in pre.get('scope',''):fail.append('pre-voice scoped 100 drift')
 voice=x.get('voice_entry',{}); registry=json.loads((ROOT/'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json').read_text())
 if (voice.get('state')!='STARTED_OWNER_GATED' or voice.get('preservation_state')!=registry.get('status')
     or not (ROOT/voice.get('registry','')).is_file()
     or voice.get('golu_identity')!=registry.get('roles',{}).get('GOLU',{}).get('identity_voice_id')
     or voice.get('khattri_identity')!=registry.get('roles',{}).get('KHATTRI',{}).get('identity_voice_id')
     or voice.get('rocky_identity')!=registry.get('roles',{}).get('ROCKY',{}).get('identity_voice_id')
     or voice.get('professor_identity')!=registry.get('roles',{}).get('PROFESSOR',{}).get('identity_voice_id')
     or voice.get('professor_audition')!='PENDING_OWNER_AUDITION'
     or voice.get('auto_selection') is not False or voice.get('final_voice_score') is not None):fail.append('voice entry owner gate drift')
 pending=x.get('pending_last',[])
 if len(pending)!=6 or any(r.get('score') is not None for r in pending) or pending[-1].get('name')!='Golu exact take' or pending[-1].get('state')!='PENDING_LAST_OWNER_TAKE_SELECTION':fail.append('pending-last order or null score drift')
 if any(v is not False for v in x.get('boundaries',{}).values()):fail.append('truth boundary drift')
 out={'ok':not fail,'lines':len(lines),'green_100_process_lines':x.get('green_100_process_lines'),'honest_non_100_quality_lines':x.get('honest_non_100_quality_lines'),'pre_voice_score':pre.get('quality_evidence_score'),'voice_entry':voice.get('state'),'pending_last':len(pending),'failures':fail,'truth':x.get('truth')};print(json.dumps(out,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
