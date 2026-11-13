#!/usr/bin/env python3
"""Fail-closed exact-asset rights clearance gate for active EP01."""
from __future__ import annotations
import hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
ROOT=Path(__file__).resolve().parents[1];CONTRACT=ROOT/'toonbaazi/production/rights-clearance-contract.json';REPORT=ROOT/'reports/rights-clearance-gate.json';SHA=re.compile(r'^[a-f0-9]{64}$')
def load(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def forbidden_keys(value:Any,forbidden:set[str])->set[str]:
 hits=set()
 if isinstance(value,dict):
  for k,v in value.items():
   if k in forbidden:hits.add(k)
   hits|=forbidden_keys(v,forbidden)
 elif isinstance(value,list):
  for v in value:hits|=forbidden_keys(v,forbidden)
 return hits
def evaluate(root:Path=ROOT)->tuple[dict,list[str]]:
 contract=load(root/'toonbaazi/production/rights-clearance-contract.json');selection=load(root/contract['candidate_source']);receipt_path=root/contract['receipt_path'];fail=[]
 base={'version':1,'generated_at':datetime.now(timezone.utc).isoformat(),'episode':contract['episode'],'candidate_sha256':selection['active_script_sha256'],'full_rights_cleared':False,'publish_authorized':False}
 if not receipt_path.is_file():
  return {**base,'ok':True,'state':'PENDING','present':False,'items_verified':0,'failures':[],'truth':'No exact-asset rights receipt exists. Missing evidence remains pending, not clearance.'},[]
 try:r=load(receipt_path)
 except (OSError,ValueError):
  fail.append('rights receipt is invalid JSON');return {**base,'ok':False,'state':'BLOCKED','present':True,'items_verified':0,'failures':fail},fail
 required=set(contract['required_categories']);categories=r.get('categories',{})
 if r.get('schema')!=1 or r.get('episode')!=contract['episode'] or r.get('candidate_sha256')!=selection['active_script_sha256']:fail.append('schema, episode or exact candidate mismatch')
 if set(categories)!=required or any(categories.get(k) is not True for k in required):fail.append('all six category declarations must be exactly true')
 inv_rel=r.get('final_inventory_path');safe_prefix='toonbaazi/output/tb-s01e01/evidence/';inv_path=root/inv_rel if isinstance(inv_rel,str) and inv_rel.startswith(safe_prefix) and '..' not in Path(inv_rel).parts else root/'__missing__';inv=None
 if not inv_path.is_file() or not SHA.fullmatch(r.get('final_inventory_sha256','')) or (inv_path.is_file() and digest(inv_path)!=r.get('final_inventory_sha256')):fail.append('final inventory missing or hash mismatch')
 else:
  try:inv=load(inv_path)
  except ValueError:fail.append('final inventory invalid JSON')
 items=r.get('items',[]);req_fields=set(contract['required_item_fields']);voice_fields=set(contract['voice_item_additional_fields']);seen={};valid=0
 if not isinstance(items,list) or not items:fail.append('rights items are missing');items=[]
 forbidden=set(contract['privacy_forbidden_fields']);hits=forbidden_keys(r,forbidden)
 if hits:fail.append('forbidden private fields present: '+','.join(sorted(hits)))
 for i,item in enumerate(items):
  if not isinstance(item,dict):fail.append(f'item {i} is not an object');continue
  missing=req_fields-set(item)
  if missing:fail.append(f"item {i} missing fields: {','.join(sorted(missing))}");continue
  aid=item.get('asset_id');cat=item.get('category');basis=item.get('basis')
  if not isinstance(aid,str) or not aid or aid in seen:fail.append(f'item {i} asset id missing or duplicate')
  else:seen[aid]=item
  if cat not in required or basis not in contract['allowed_basis'].get(cat,[]):fail.append(f'item {i} category or basis invalid')
  if not SHA.fullmatch(item.get('sha256','')):fail.append(f'item {i} hash invalid')
  if not all(item.get(k) is True for k in ('commercial_youtube','intended_territory_covered','derivative_use_allowed')):fail.append(f'item {i} commercial scope incomplete')
  if not all(isinstance(item.get(k),str) and item.get(k) for k in ('evidence_reference','checked_at','verifier_role')):fail.append(f'item {i} evidence metadata incomplete')
  if cat=='voices':
   if voice_fields-set(item):fail.append(f'item {i} voice evidence incomplete')
   elif item['reference_voice_consent_required'] is True and item['reference_voice_consent_verified'] is not True:fail.append(f'item {i} required reference consent unverified')
  valid+=1
 if isinstance(inv,dict):
  assets=inv.get('assets',[]);inventory={x.get('asset_id'):x for x in assets if isinstance(x,dict)}
  if not assets or len(inventory)!=len(assets):fail.append('final inventory assets missing or duplicate')
  if set(inventory)!=set(seen):fail.append('rights items do not exactly cover final inventory')
  for aid,row in inventory.items():
   item=seen.get(aid,{})
   if row.get('sha256')!=item.get('sha256') or row.get('category')!=item.get('category'):fail.append(f'inventory binding mismatch: {aid}')
 else:fail.append('final inventory cannot be verified')
 ok=not fail
 return {**base,'ok':ok,'state':'VERIFIED' if ok else 'BLOCKED','present':True,'items_verified':valid if ok else 0,'full_rights_cleared':ok,'failures':fail,'truth':'VERIFIED binds every final inventory asset to exact-candidate, commercial-scope and evidence references; it never replaces owner approval or publish authorization.'},fail
def main():
 report,fail=evaluate();REPORT.parent.mkdir(exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return 1 if fail else 0
if __name__=='__main__':raise SystemExit(main())
