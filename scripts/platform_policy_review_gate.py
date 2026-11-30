#!/usr/bin/env python3
"""Validate dated official platform-policy evidence for the exact EP01 candidate."""
from __future__ import annotations
import json,sys
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parents[1]
try:
 from scripts.rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
except ModuleNotFoundError:  # direct script execution
 from rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
def load(path):return _load_evidence(Path(path))
def parse_time(value):
 try:
  dt=datetime.fromisoformat(str(value).replace('Z','+00:00'));return dt if dt.tzinfo else None
 except (TypeError,ValueError):return None
def forbidden_keys(value:Any,forbidden:set[str])->set[str]:
 return _forbidden_keys(value,forbidden)
def evaluate(root:Path=ROOT,now:datetime|None=None)->tuple[dict,list[str]]:
 now=now or datetime.now(timezone.utc);contract=load(root/'toonbaazi/production/platform-policy-review-contract.json');selection=load(root/contract['candidate_source']);path=root/contract['receipt_path'];fail=[]
 base={'version':1,'generated_at':now.isoformat(),'episode':contract['episode'],'candidate_sha256':selection['active_script_sha256'],'current_official_policy_passed':False,'publish_authorized':False,'monetization_guaranteed':False}
 try:path.lstat()
 except FileNotFoundError:return {**base,'ok':True,'state':'PENDING_OFFICIAL_POLICY_REVIEW','present':False,'failures':[],'truth':'The policy intake process is ready, but no dated official-source receipt exists. Missing evidence remains pending, never passed.'},[]
 except OSError:
  fail.append('receipt presence is unconfirmed');return {**base,'ok':False,'state':'BLOCKED','present':None,'failures':fail},fail
 try:r=load(path)
 except (OSError,ValueError):
  fail.append('platform-policy receipt is invalid JSON');return {**base,'ok':False,'state':'BLOCKED','present':True,'failures':fail},fail
 if type(r.get('schema')) is not int or r.get('schema')!=1 or r.get('episode')!=contract['episode'] or r.get('candidate_sha256')!=selection['active_script_sha256']:fail.append('schema, episode or exact Revision 4 hash mismatch')
 for field in contract['required_true']:
  if r.get(field) is not True:fail.append(f'required evidence is not true: {field}')
 sources=r.get('sources',[]);required=set(contract['required_source_topics']);topics=[]
 if not isinstance(sources,list):fail.append('sources must be a list');sources=[]
 for i,row in enumerate(sources):
  if not isinstance(row,dict):fail.append(f'source {i} is not an object');continue
  topic=row.get('topic');topics.append(topic);url=urlparse(str(row.get('url','')));checked=parse_time(row.get('checked_at'))
  if url.scheme!='https' or url.hostname not in contract['official_https_hosts']:fail.append(f'source {i} is not an allowlisted official HTTPS URL')
  if not isinstance(row.get('title'),str) or not row.get('title') or not isinstance(row.get('evidence_reference'),str) or not row.get('evidence_reference'):fail.append(f'source {i} title or evidence reference missing')
  if checked is None:fail.append(f'source {i} checked_at is invalid')
  else:
   age=(now-checked.astimezone(timezone.utc)).total_seconds()/86400
   if age<0 or age>contract['maximum_source_age_days']:fail.append(f'source {i} is future-dated or stale')
 if set(topics)!=required or len(topics)!=len(required):fail.append('required official source topics are missing or duplicated')
 assessments=r.get('assessments',{});needed=set(contract['required_assessments'])
 if set(assessments)!=needed or any(assessments.get(key)!='PASS' for key in needed):fail.append('all required policy assessments must pass')
 conflicts=r.get('conflicts',[])
 if not isinstance(conflicts,list):fail.append('conflicts must be a list');conflicts=[]
 if any(not isinstance(row,dict) for row in conflicts):fail.append('conflict entries must be objects')
 unresolved=[row for row in conflicts if isinstance(row,dict) and row.get('state')!='RESOLVED']
 if unresolved:fail.append('unresolved policy conflicts remain')
 if r.get('conclusion')!='PASS':fail.append('policy conclusion is not PASS')
 private=forbidden_keys(r,set(contract['privacy_forbidden_fields']))
 if private:fail.append('forbidden private fields present: '+','.join(sorted(private)))
 if any(value is not False for value in contract['boundaries'].values()):fail.append('platform-policy boundary drift')
 ok=not fail
 return {**base,'ok':ok,'state':'VERIFIED' if ok else 'BLOCKED','present':True,'current_official_policy_passed':ok,'sources_verified':len(sources),'assessments_passed':sum(value=='PASS' for value in assessments.values()),'unresolved_conflicts':len(unresolved),'failures':fail,'truth':'VERIFIED proves only a dated review against the recorded official policy pages. It does not guarantee monetization, rights, final quality, owner approval or publishing authority.'},fail
def main():
 report,fail=evaluate();print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
