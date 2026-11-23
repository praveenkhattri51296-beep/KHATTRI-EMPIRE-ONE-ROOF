#!/usr/bin/env python3
"""Verify owner-gated voice audition preservation and rejected-ID boundaries."""
from __future__ import annotations
import hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];REG=ROOT/'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json';SEL=ROOT/'toonbaazi/production/episodes/tb-s01e01/active-selection.json';CAST=ROOT/'toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json';SHA=re.compile(r'^[a-f0-9]{64}$');ROLES={'GOLU','KHATTRI','ROCKY','PROFESSOR'};REJECTED={f'voice-{i:02d}' for i in range(6,12)}
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def evaluate(root:Path=ROOT)->tuple[dict,list[str]]:
 reg=json.loads((root/REG.relative_to(ROOT)).read_text());sel=json.loads((root/SEL.relative_to(ROOT)).read_text());casting=json.loads((root/CAST.relative_to(ROOT)).read_text());fail=[];roles=reg.get('roles',{});takes=reg.get('takes',[]);required=set(reg.get('required_take_fields',[]));audio_root=reg.get('audio_root','')+'/'
 if reg.get('candidate_sha256')!=sel.get('active_script_sha256') or sel.get('production_revision')!=4:fail.append('active candidate/revision binding drift')
 cast=casting.get('cast',{});expected_roles={'GOLU','KHATTRI','ROCKY','PROFESSOR'}
 if set(roles)!=expected_roles or set(cast)!=expected_roles:fail.append('cast role set drift')
 for role in ('GOLU','KHATTRI','ROCKY'):
  if (roles.get(role,{}).get('identity_voice_id')!=cast.get(role,{}).get('voice_id')
      or roles.get(role,{}).get('identity_state')!='OWNER_LOCKED_IDENTITY_CONFIRMED'
      or cast.get(role,{}).get('identity_state')!='OWNER_LOCKED_IDENTITY_CONFIRMED'
      or roles.get(role,{}).get('exact_take_id') is not None
      or cast.get(role,{}).get('exact_performance_take_locked') is not False):
   fail.append(f'{role} identity/take state drift')
 if (roles.get('PROFESSOR',{}).get('identity_voice_id')!=cast.get('PROFESSOR',{}).get('voice_id')
     or roles.get('PROFESSOR',{}).get('identity_state')!='PENDING_OWNER_AUDITION'
     or cast.get('PROFESSOR',{}).get('identity_state')!='PENDING_OWNER_AUDITION'
     or roles.get('PROFESSOR',{}).get('exact_take_id') is not None):
  fail.append('Professor audition/take state drift')
 if set(reg.get('rejected_voice_ids',[]))!=REJECTED:fail.append('rejected auto/skipped voice set drift')
 boundaries=reg.get('boundaries',{})
 for key in ('auto_select_voice','auto_promote_skipped_voice','claims_audio_exists','claims_exact_take_locked','claims_voice_rights','claims_final_voice_score','authorizes_publish'):
  if boundaries.get(key) is not False:fail.append('voice registry boundary drift')
 if boundaries.get('claims_full_cast') is not (casting.get('status')=='FULL_CAST_IDENTITY_LOCK'):fail.append('full-cast identity scope drift')
 seen=set();verified=0
 for i,take in enumerate(takes):
  if not isinstance(take,dict) or required-set(take):fail.append(f'take {i} required fields missing');continue
  tid=take.get('take_id');role=take.get('role');voice=take.get('voice_id');rel=take.get('audio_path','')
  if not isinstance(tid,str) or not tid or tid in seen:fail.append(f'take {i} id missing or duplicate')
  else:seen.add(tid)
  if role not in ROLES or voice in REJECTED:fail.append(f'take {i} role or rejected voice invalid')
  if not isinstance(rel,str) or not rel.startswith(audio_root) or '..' in Path(rel).parts:fail.append(f'take {i} audio path unsafe');path=root/'__missing__'
  else:path=root/rel
  if not path.is_file() or not SHA.fullmatch(take.get('audio_sha256','')) or (path.is_file() and digest(path)!=take.get('audio_sha256')) or (path.is_file() and path.stat().st_size!=take.get('audio_bytes')):fail.append(f'take {i} audio file/hash/bytes mismatch')
  if not SHA.fullmatch(take.get('audition_text_sha256','')):fail.append(f'take {i} text hash invalid')
  if not all(isinstance(take.get(k),str) and take.get(k) for k in ('language','engine','model_or_checkpoint','consent_state','commercial_rights_state')) or not isinstance(take.get('settings'),dict):fail.append(f'take {i} reproducibility metadata incomplete')
  if take.get('owner_decision') not in reg.get('owner_decisions',[]):fail.append(f'take {i} owner decision invalid')
  if take.get('owner_decision')=='EXACT_TAKE_SELECTED' and (take.get('consent_state')!='VERIFIED' or take.get('commercial_rights_state')!='VERIFIED'):fail.append(f'take {i} exact selection lacks rights/consent')
  verified+=1
 report={'version':1,'ok':not fail,'state':'FULL_CAST_IDENTITY_LOCK_AUDITIONS_PENDING' if not takes and not fail else 'AUDITIONS_VERIFIED' if not fail else 'BLOCKED','candidate_sha256':reg.get('candidate_sha256'),'roles':{k:v.get('identity_state') for k,v in roles.items()},'takes_present':len(takes),'takes_verified':verified if not fail else 0,'rejected_voice_ids':sorted(REJECTED),'final_voice_score':None,'failures':fail,'truth':'This gate proves preservation metadata and owner-selection boundaries only. It cannot select a speaker, recreate a lost take, establish performance quality or authorize cloning/publishing.'};return report,fail
def main():
 r,f=evaluate();print(json.dumps(r,indent=2,ensure_ascii=False));return 1 if f else 0
if __name__=='__main__':sys.exit(main())
