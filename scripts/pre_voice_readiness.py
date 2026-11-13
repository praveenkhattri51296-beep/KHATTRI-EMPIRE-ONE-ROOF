#!/usr/bin/env python3
"""Verify exact-candidate preparation before any scratch voice test."""
from __future__ import annotations
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/'toonbaazi/production/episodes/tb-s01e01';P=EP/'pre-voice-readiness.json'
def load(p):return json.loads(p.read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 x=load(P);script=EP/'ultimate-battle/version-b-event-level.md';fail=[];checks=x.get('checks',[])
 if len(checks)!=10 or sum(r.get('points',0) for r in checks)!=100 or not all(r.get('passed') is True for r in checks):fail.append('check score drift')
 if x.get('candidate_sha256')!=sha(script):fail.append('candidate hash drift')
 for row in checks:
  if not (ROOT/row.get('evidence','')).is_file():fail.append('missing evidence: '+row.get('id','unknown'))
 cues=load(EP/'active-dialogue-cues.json');timing=load(EP/'active-dialogue-timing.json');lang=load(ROOT/'toonbaazi/production/language-bible.json');variants=load(EP/'active-language-pass.json');evaluation=load(ROOT/'toonbaazi/production/evaluation-system.json');table_read=load(EP/'active-table-read-packet.json')
 if cues.get('source_sha256')!=x.get('candidate_sha256') or cues.get('cue_count')!=47:fail.append('dialogue extraction drift')
 if timing.get('cue_count')!=47 or timing.get('pressure_shots')!=[]:fail.append('timing readiness drift')
 if not lang.get('original_slang_protocol',{}).get('allowed') or 'foreign_language' not in lang.get('language_identity',{}):fail.append('language rules incomplete')
 if len(variants.get('comparisons',[]))!=3:fail.append('language variants incomplete')
 if 'scoring_panel' not in evaluation:fail.append('score panel missing')
 if table_read.get('version')!=2 or table_read.get('candidate')!='Selected Version B — Production Revision 4' or table_read.get('production_revision')!=4 or table_read.get('candidate_sha256')!=x.get('candidate_sha256') or table_read.get('cue_count')!=47:fail.append('table-read packet revision/hash drift')
 if x.get('audio_state')!='NOT_GENERATED_FOR_THIS_GATE' or x.get('voice_selection_state')!='PARTIAL_GOLU_IDENTITY_OWNER_LOCKED_KHATTRI_ROCKY_PENDING':fail.append('voice state overstated')
 if any(v is not False for v in x.get('boundaries',{}).values()):fail.append('truth boundary drift')
 score=100 if not fail else 0
 if x.get('score')!=score or x.get('maximum')!=100:fail.append('reported score drift')
 out={'ok':not fail,'scope':x.get('scope'),'score':score,'maximum':100,'candidate_sha256':sha(script),'audio_state':x.get('audio_state'),'voice_selection_state':x.get('voice_selection_state'),'failures':fail,'truth':x.get('truth')}
 print(json.dumps(out,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
