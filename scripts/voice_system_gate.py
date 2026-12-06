#!/usr/bin/env python3
"""Verify Toonbaazi voice research and reproducible casting boundaries."""
from __future__ import annotations
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def load(p):return json.loads((ROOT/p).read_text(encoding='utf-8'))
def main():
 r=load('toonbaazi/production/voice-engine-research.json');s=load('toonbaazi/production/voice-production-system.json');c=load('toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json');registry=load('toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json');fail=[]
 rows=r.get('candidates',[]);names={x.get('name'):x for x in rows}
 if len(rows)<8:fail.append('research coverage too small')
 if names.get('F5-TTS',{}).get('disposition')!='REJECT_PRETRAINED_FOR_COMMERCIAL_PRODUCTION':fail.append('F5 non-commercial checkpoint risk hidden')
 if names.get('Chatterbox Multilingual V3 plus Hindi language pack',{}).get('disposition')!='PRIMARY_RESEARCH_CANDIDATE_NOT_INSTALLED':fail.append('Chatterbox state overstated')
 if any(v is not False for v in r.get('boundaries',{}).values()):fail.append('engine research claims adoption')
 if r.get('runtime_preflight',{}).get('local_decision')!='BLOCKED_NOT_SAFE_TO_INSTALL':fail.append('unsafe local engine adoption')
 if sum(s.get('voice_score_100',{}).values())!=100 or len(s.get('voice_score_100',{}))!=10:fail.append('voice score arithmetic drift')
 if len(s.get('hard_gates',[]))!=10:fail.append('voice hard gates incomplete')
 policy=s.get('owner_selection_policy',{})
 if policy.get('owner_is_only_voice_identity_selector') is not True or policy.get('auto_assigned_on_skip')!='REJECT_IMMEDIATELY' or policy.get('auto_assigned_may_enter_candidate_registry') is not False or policy.get('auto_assigned_may_generate_character_audio') is not False or policy.get('assistant_may_lock_without_owner_selection') is not False:fail.append('owner-only voice selection drift')
 if s.get('current_state',{}).get('final_voice_score') is not None:fail.append('final voice score manufactured')
 if any(v is not False for v in s.get('boundaries',{}).values()):fail.append('voice system boundary drift')
 golu=c.get('cast',{}).get('GOLU',{})
 registry_golu=registry.get('roles',{}).get('GOLU',{})
 if (not golu.get('voice_id') or golu.get('identity_state') not in {'OWNER_CONFIRMED_LOCKED','OWNER_LOCKED_IDENTITY_CONFIRMED'}
     or golu.get('exact_performance_take_locked') not in (True,False)
     or (golu.get('exact_performance_take_locked') is True and not isinstance(golu.get('locked_file'),dict))
     or golu.get('voice_id')!=registry_golu.get('identity_voice_id')
     or registry_golu.get('exact_take_id') is not None):fail.append('Golu identity/take distinction drift')
 out={'ok':not fail,'research_candidates':len(rows),'score_dimensions':len(s.get('voice_score_100',{})),'score_maximum':sum(s.get('voice_score_100',{}).values()),'hard_gates':len(s.get('hard_gates',[])),'golu_identity':golu.get('voice_id'),'golu_exact_take_locked':golu.get('exact_performance_take_locked'),'final_voice_score':s.get('current_state',{}).get('final_voice_score'),'failures':fail,'truth':s.get('truth')}
 print(json.dumps(out,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
