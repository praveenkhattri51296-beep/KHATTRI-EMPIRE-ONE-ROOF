#!/usr/bin/env python3
"""Validate rendered, human-observed exact-candidate animatic QC evidence."""
from __future__ import annotations
import hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
ROOT=Path(__file__).resolve().parents[1];SHA=re.compile(r'^[a-f0-9]{64}$')
try:
 from scripts.rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
except ModuleNotFoundError:  # direct script execution
 from rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
def load(path):return _load_evidence(Path(path))
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def private_keys(value:Any,forbidden:set[str])->set[str]:
 return _forbidden_keys(value,forbidden)
def evaluate(root:Path=ROOT)->tuple[dict,list[str]]:
 contract=load(root/'toonbaazi/production/animatic-qc-review-contract.json');selection=load(root/contract['candidate_source']);plan_path=root/contract['plan_path'];packet_path=root/contract['review_packet_path'];plan=load(plan_path);packet=load(packet_path);receipt_path=root/contract['receipt_path'];fail=[];base={'version':1,'generated_at':datetime.now(timezone.utc).isoformat(),'episode':contract['episode'],'candidate_sha256':selection['active_script_sha256'],'animatic_qc_passed':False,'final_render_qc_proven':False,'audience_retention_proven':False,'publish_authorized':False}
 try:receipt_path.lstat()
 except FileNotFoundError:return {**base,'ok':True,'state':'PENDING_RENDERED_HUMAN_ANIMATIC_REVIEW','present':False,'failures':[],'truth':'The exact-candidate animatic QC intake is ready, but no rendered animatic and human-observation receipt exists. Missing evidence remains pending.'},[]
 except OSError:
  fail.append('receipt presence is unconfirmed');return {**base,'ok':False,'state':'BLOCKED','present':None,'failures':fail},fail
 try:r=load(receipt_path)
 except (OSError,ValueError):
  fail.append('animatic QC receipt is invalid JSON');return {**base,'ok':False,'state':'BLOCKED','present':True,'failures':fail},fail
 if type(r.get('schema')) is not int or r.get('schema')!=1 or r.get('episode')!=contract['episode'] or r.get('candidate_sha256')!=selection['active_script_sha256'] or r.get('production_revision')!=selection['production_revision']:fail.append('schema, episode or exact Revision 4 binding mismatch')
 if r.get('plan_sha256')!=digest(plan_path) or r.get('review_packet_sha256')!=digest(packet_path) or packet.get('plan_sha256')!=digest(plan_path):fail.append('animatic plan or review packet hash mismatch')
 for field in contract['required_true']:
  if r.get(field) is not True:fail.append(f'required animatic evidence is not true: {field}')
 rel=r.get('render_path');prefix=contract['render_path_prefix'];render=root/rel if isinstance(rel,str) and rel.startswith(prefix) and '..' not in Path(rel).parts else root/'__missing__'
 if not render.is_file() or not SHA.fullmatch(str(r.get('render_sha256',''))) or (render.is_file() and digest(render)!=r.get('render_sha256')) or (render.is_file() and render.stat().st_size!=r.get('render_bytes')):fail.append('render path, hash or byte count mismatch')
 if r.get('runtime_seconds')!=contract['required_runtime_seconds'] or plan.get('runtime_seconds')!=contract['required_runtime_seconds'] or r.get('mobile_viewport_width')!=contract['required_mobile_viewport_width']:fail.append('runtime or mobile viewport mismatch')
 reviewer=r.get('human_reviewer',{})
 if reviewer.get('watched_full_runtime') is not True or not all(isinstance(reviewer.get(key),str) and reviewer.get(key) for key in ('role','evidence_reference','device_class')):fail.append('human reviewer evidence is incomplete')
 passes=r.get('review_passes',{});required_passes=set(contract['required_review_passes'])
 if set(passes)!=required_passes or any(passes.get(key)!='PASS' for key in required_passes):fail.append('all five human animatic review passes must pass')
 expected=[shot['id'] for shot in plan['shots']];results=r.get('shot_results',[]);ids=[row.get('shot_id') for row in results if isinstance(row,dict)]
 if ids!=expected or len(results)!=contract['required_shot_count']:fail.append('42 ordered shot results do not match exact animatic plan')
 if any(row.get('render_observed') is not True or row.get('result')!='PASS' or row.get('mobile_legibility')!='PASS' or row.get('story_clarity')!='PASS' or row.get('pacing')!='PASS' or not isinstance(row.get('notes_reference'),str) or not row.get('notes_reference') for row in results if isinstance(row,dict)):fail.append('every exact shot must have complete human-observed PASS evidence')
 if r.get('dead_zone_ranges')!=[] or r.get('mobile_text_failures')!=[]:fail.append('unresolved dead zones or mobile text failures remain')
 hits=private_keys(r,set(contract['privacy_forbidden_fields']))
 if hits:fail.append('forbidden private fields present: '+','.join(sorted(hits)))
 if any(value is not False for value in contract['boundaries'].values()):fail.append('animatic QC boundary drift')
 ok=not fail
 return {**base,'ok':ok,'state':'VERIFIED' if ok else 'BLOCKED','present':True,'animatic_qc_passed':ok,'shots_verified':len(results) if ok else 0,'review_passes_verified':len(passes) if ok else 0,'failures':fail,'truth':'VERIFIED proves only exact-candidate rendered animatic human QC. It does not prove final render QC, audience retention, rights clearance, owner approval or publishing authority.'},fail
def main():
 report,fail=evaluate();print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
