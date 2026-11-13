#!/usr/bin/env python3
"""Verify the line-wise CH2 blueprint-to-voice board without score inflation."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];P=ROOT/'toonbaazi/production/episodes/tb-s01e01/ch2-pre-voice-master-board.json';SCRIPT=ROOT/'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md'
def main():
 x=json.loads(P.read_text());fail=[];lines=x.get('lines',[])
 if [r.get('order') for r in lines]!=list(range(1,16)):fail.append('line order drift')
 if [r.get('score') for r in lines if r.get('score')!=100]!=[87,60,84,84,84,84]:fail.append('evidence-capped scores inflated or drifted')
 if x.get('green_100_lines')!=9 or x.get('honest_non_100_lines')!=6:fail.append('line counts drift')
 if x.get('candidate_sha256')!=hashlib.sha256(SCRIPT.read_bytes()).hexdigest() or x.get('production_revision')!=4:fail.append('Revision 4 hash binding drift')
 for row in lines:
  if not (ROOT/row.get('evidence','')).is_file():fail.append('missing line evidence: '+row.get('name','unknown'))
 pre=next((r for r in lines if r.get('name')=='Pre-voice preparation'),{})
 if pre.get('score')!=100 or pre.get('state')!='GREEN' or 'pre-voice preparation' not in pre.get('scope',''):fail.append('pre-voice scoped 100 drift')
 voice=x.get('voice_entry',{})
 if voice.get('state')!='STARTED_OWNER_GATED' or voice.get('preservation_state')!='READY_TO_PRESERVE_OWNER_AUDITIONS_NO_AUDIO_RECORDED' or not (ROOT/voice.get('registry','')).is_file() or voice.get('golu_identity')!='voice-05' or voice.get('auto_selection') is not False or voice.get('final_voice_score') is not None:fail.append('voice entry owner gate drift')
 if len(x.get('external_evidence_blocks',[]))!=3 or any(r.get('score') is not None for r in x['external_evidence_blocks']):fail.append('missing evidence received a fabricated score')
 if any(v is not False for v in x.get('boundaries',{}).values()):fail.append('truth boundary drift')
 out={'ok':not fail,'lines':len(lines),'green_100_lines':x.get('green_100_lines'),'honest_non_100_lines':x.get('honest_non_100_lines'),'pre_voice_score':pre.get('score'),'voice_entry':voice.get('state'),'failures':fail,'truth':x.get('truth')};print(json.dumps(out,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
