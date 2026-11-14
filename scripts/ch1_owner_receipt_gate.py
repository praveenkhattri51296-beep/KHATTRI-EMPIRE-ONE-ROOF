#!/usr/bin/env python3
"""Validate privacy-minimal CH1 read-only owner-control evidence without OAuth access."""
from __future__ import annotations
import json,re,sys
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
ROOT=Path(__file__).resolve().parents[1]
CHANNEL_ID=re.compile(r'^UC[A-Za-z0-9_-]{22}$')
REQUIRED_SCOPE='https://www.googleapis.com/auth/youtube.readonly'
REQUIRED_EVIDENCE_FLAGS=frozenset({'exact_handle_verified','exact_channel_id_pinned','youtube_readonly_scope_verified','youtube_write_scope_absent','portable_verifier_v10_executed','oauth_token_revoked'})
MAX_RECEIPT_AGE_DAYS=90
PRIVATE_PIN=Path('state/ch1-independent-channel-pin.json')
ALLOWED_FIELDS={'schema','observed_at','handle','channel_id','verified_scopes','exact_handle_verified','exact_channel_id_pinned','youtube_readonly_scope_verified','youtube_write_scope_absent','portable_verifier_v10_executed','oauth_token_revoked','verifier_build_id','channel_identity_evidence_reference','execution_evidence_reference'}
FORBIDDEN={'token','access_token','refresh_token','credentials','passphrase','client_secret','oauth_code','authorization_header','cookie','private_conversation','personal_filename'}
def unique_object(pairs):
 out={}
 for key,value in pairs:
  if key in out:raise ValueError('duplicate JSON object member')
  out[key]=value
 return out
def load(path):
 return json.loads(Path(path).read_text(encoding='utf-8'),object_pairs_hook=unique_object)
def forbidden_keys(value:Any)->set[str]:
 out=set()
 if isinstance(value,dict):
  for key,item in value.items():
   if key.lower() in FORBIDDEN:out.add(key)
   out|=forbidden_keys(item)
 elif isinstance(value,list):
  for item in value:out|=forbidden_keys(item)
 return out
def parse_time(value):
 try:
  dt=datetime.fromisoformat(str(value).replace('Z','+00:00'));return dt if dt.tzinfo else None
 except (TypeError,ValueError):return None
def evaluate(root:Path=ROOT,now:datetime|None=None)->tuple[dict,list[str]]:
 now=now or datetime.now(timezone.utc);fail=[]
 base={'version':1,'generated_at':now.isoformat(),'channel':None,'expected_handle':None,'proves_write_authority':False,'authorizes_branding_change':False,'authorizes_publish':False}
 try:contract=load(root/'config/ch1-control-contract.json')
 except (OSError,ValueError):
  fail.append('owner control contract is unreadable, invalid or has duplicate JSON object members');return {**base,'ok':False,'state':'BLOCKED','present':None,'failures':fail},fail
 if not isinstance(contract,dict) or any(not isinstance(contract.get(key),str) or not contract[key] for key in ('optional_owner_receipt','channel','expected_handle','verifier_build_id')):
  fail.append('owner control contract is incomplete or invalid');return {**base,'ok':False,'state':'BLOCKED','present':None,'failures':fail},fail
 path=root/contract['optional_owner_receipt'];base.update(channel=contract['channel'],expected_handle=contract['expected_handle'])
 required=contract.get('receipt_required_true')
 if not isinstance(required,list) or not all(isinstance(field,str) for field in required) or len(required)!=len(REQUIRED_EVIDENCE_FLAGS) or set(required)!=REQUIRED_EVIDENCE_FLAGS:
  fail.append('owner receipt required evidence contract drift')
 if type(contract.get('owner_receipt_maximum_age_days')) is not int or contract['owner_receipt_maximum_age_days']!=MAX_RECEIPT_AGE_DAYS:
  fail.append('owner receipt maximum age contract drift')
 if fail:return {**base,'ok':False,'state':'BLOCKED','present':path.is_file(),'failures':fail},fail
 expected_id=contract.get('expected_channel_id')
 pin_path=root/PRIVATE_PIN
 if pin_path.exists() or pin_path.is_symlink():
  try:
   if pin_path.is_symlink() or not pin_path.is_file():raise ValueError('invalid pin file')
   pin=load(pin_path)
   if not isinstance(pin,dict) or set(pin)!={'schema','handle','channel_id','source'} or type(pin['schema']) is not int or pin['schema']!=1 or pin['handle']!=contract['expected_handle'] or pin['source']!='owner-confirmed-youtube-studio-advanced-settings' or not isinstance(pin['channel_id'],str) or not CHANNEL_ID.fullmatch(pin['channel_id']):raise ValueError('invalid pin')
   if expected_id is not None and expected_id!=pin['channel_id']:raise ValueError('conflicting pins')
   expected_id=pin['channel_id']
  except (OSError,ValueError):fail.append('independent owner pin is unreadable, invalid, ambiguous or conflicts with contract')
 if expected_id is not None and (not isinstance(expected_id,str) or not CHANNEL_ID.fullmatch(expected_id)):fail.append('expected channel ID pin is malformed')
 if fail:return {**base,'ok':False,'state':'BLOCKED','present':path.is_file(),'failures':fail},fail
 if not path.is_file():return {**base,'ok':True,'state':'PENDING_OWNER_RECEIPT','present':False,'failures':[],'truth':'No owner-control receipt exists. Missing owner evidence remains pending and no OAuth or channel control is inferred.'},[]
 try:r=load(path)
 except (OSError,ValueError):
  fail.append('owner receipt is invalid or has duplicate JSON object members');return {**base,'ok':False,'state':'BLOCKED','present':True,'failures':fail},fail
 if not isinstance(r,dict):
  fail.append('owner receipt must be a JSON object');return {**base,'ok':False,'state':'BLOCKED','present':True,'failures':fail},fail
 if set(r)!=ALLOWED_FIELDS:fail.append('owner receipt fields are incomplete or unexpected')
 if type(r.get('schema')) is not int or r.get('schema')!=2 or r.get('handle')!=contract['expected_handle'] or r.get('verifier_build_id')!=contract['verifier_build_id']:fail.append('schema, verifier build or exact handle mismatch')
 if not CHANNEL_ID.fullmatch(str(r.get('channel_id',''))):fail.append('exact YouTube channel ID format is invalid')
 if expected_id is not None and r.get('channel_id')!=expected_id:fail.append('channel ID does not match independently configured pin')
 scopes=r.get('verified_scopes')
 if scopes!=[REQUIRED_SCOPE]:fail.append('verified scopes must contain only youtube.readonly')
 for field in contract['receipt_required_true']:
  if r.get(field) is not True:fail.append(f'required owner evidence is not true: {field}')
 observed=parse_time(r.get('observed_at'))
 if observed is None:fail.append('observed_at must be timezone-aware ISO-8601')
 else:
  age=(now-observed.astimezone(timezone.utc)).total_seconds()/86400
  if age<0 or age>contract['owner_receipt_maximum_age_days']:fail.append('owner receipt is future-dated or stale')
 for field in ('channel_identity_evidence_reference','execution_evidence_reference'):
  if not isinstance(r.get(field),str) or not r.get(field) or len(r[field])>200:fail.append(f'{field} is missing or invalid')
 private=forbidden_keys(r)
 if private:fail.append('forbidden private fields present: '+','.join(sorted(private)))
 ok=not fail; pinned=expected_id is not None and ok
 state='BLOCKED' if fail else 'VERIFIED_READ_ONLY_OWNER_CONTROL' if pinned else 'PENDING_INDEPENDENT_CHANNEL_ID_PIN'
 return {**base,'ok':ok,'state':state,'present':True,'channel_id_pinned':pinned,'readonly_scope_only':ok,'failures':fail,'truth':'Receipt assertions are not independently authenticated. Verification requires a separately configured exact channel ID pin. A pending pin never permits progression, write, branding change or publishing.'},fail
def main():
 report,fail=evaluate();print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
