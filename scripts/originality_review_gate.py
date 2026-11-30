#!/usr/bin/env python3
"""Validate independent exact-candidate originality evidence without self-review."""
from __future__ import annotations
import json,sys
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
ROOT=Path(__file__).resolve().parents[1]
try:
 from scripts.rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
except ModuleNotFoundError:  # direct script execution
 from rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
def load(p):return _load_evidence(Path(p))
def keys(value:Any,forbidden:set[str])->set[str]:
 return _forbidden_keys(value,forbidden)
def evaluate(root:Path=ROOT)->tuple[dict,list[str]]:
 contract=load(root/'toonbaazi/production/originality-review-contract.json');selection=load(root/contract['candidate_source']);path=root/contract['receipt_path'];fail=[]
 base={'version':1,'generated_at':datetime.now(timezone.utc).isoformat(),'episode':contract['episode'],'candidate_sha256':selection['active_script_sha256'],'independent_originality_passed':False,'publish_authorized':False}
 try:path.lstat()
 except FileNotFoundError:return {**base,'ok':True,'state':'PENDING_INDEPENDENT_REVIEW','present':False,'failures':[],'truth':'The intake contract is ready, but no independent review receipt exists. Missing evidence is pending, not a pass.'},[]
 except OSError:
  fail.append('receipt presence is unconfirmed');return {**base,'ok':False,'state':'BLOCKED','present':None,'failures':fail},fail
 try:r=load(path)
 except (OSError,ValueError):
  fail.append('originality receipt is invalid JSON');return {**base,'ok':False,'state':'BLOCKED','present':True,'failures':fail},fail
 if type(r.get('schema')) is not int or r.get('schema')!=1 or r.get('episode')!=contract['episode'] or r.get('candidate_sha256')!=selection['active_script_sha256']:fail.append('schema, episode or exact Revision 4 hash mismatch')
 for field in contract['required_boolean_fields']:
  if r.get(field) is not True:fail.append(f'required evidence is not true: {field}')
 reviewer=r.get('reviewer',{})
 if reviewer.get('human_independent') is not True or reviewer.get('is_owner') is not False or reviewer.get('is_author') is not False or reviewer.get('conflict_disclosed') is not True:fail.append('reviewer independence declaration is incomplete')
 if not all(isinstance(reviewer.get(k),str) and reviewer.get(k) for k in ('reviewer_role','evidence_reference')):fail.append('privacy-minimal reviewer evidence reference missing')
 methods=r.get('methods',{});required=set(contract['required_methods'])
 if set(methods)!=required or any(methods.get(k)!='PASS' for k in required):fail.append('all required originality methods must pass')
 findings=r.get('findings',[])
 if not isinstance(findings,list):fail.append('findings must be a list');findings=[]
 unresolved=[];seen=set()
 for i,row in enumerate(findings):
  if not isinstance(row,dict):fail.append(f'finding {i} is not an object');continue
  fid=row.get('id')
  if not isinstance(fid,str) or not fid or fid in seen:fail.append(f'finding {i} id missing or duplicate')
  else:seen.add(fid)
  if row.get('severity') not in contract['allowed_finding_severity'] or row.get('state') not in contract['allowed_finding_state'] or not isinstance(row.get('evidence_reference'),str) or not row.get('evidence_reference'):fail.append(f'finding {i} metadata invalid')
  if row.get('severity') in {'HIGH','CRITICAL'} and row.get('state')=='OPEN':unresolved.append(fid if isinstance(fid,str) else f'finding {i}')
 if unresolved:fail.append('unresolved high/critical findings: '+','.join(unresolved))
 if r.get('conclusion')!='PASS':fail.append('independent conclusion is not PASS')
 private=keys(r,set(contract['privacy_forbidden_fields']))
 if private:fail.append('forbidden private fields present: '+','.join(sorted(private)))
 if any(v is not False for v in contract.get('boundaries',{}).values()):fail.append('originality contract boundary drift')
 ok=not fail
 return {**base,'ok':ok,'state':'VERIFIED' if ok else 'BLOCKED','present':True,'independent_originality_passed':ok,'methods_passed':sum(v=='PASS' for v in methods.values()),'findings':len(findings),'unresolved_high_critical':len(unresolved),'failures':fail,'truth':'VERIFIED proves only the named independent exact-expression review. It does not prove final quality, rights, policy compliance, audience outcome, owner approval or publishing authority.'},fail
def main():
 r,f=evaluate();print(json.dumps(r,indent=2,ensure_ascii=False));return 1 if f else 0
if __name__=='__main__':sys.exit(main())
