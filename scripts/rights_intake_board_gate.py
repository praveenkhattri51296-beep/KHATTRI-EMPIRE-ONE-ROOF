#!/usr/bin/env python3
"""Verify rights-intake routing while preserving all missing-evidence nulls."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/'toonbaazi/production/episodes/tb-s01e01'
def load(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def main():
 board=load(EP/'rights-evidence-intake-board.json');assets=load(EP/'active-asset-board.json');selection=load(EP/'active-selection.json');contract=load(ROOT/'toonbaazi/production/rights-clearance-contract.json');fail=[];rows=board.get('planned_visual_assets',[])
 if board.get('candidate_sha256')!=selection['active_script_sha256'] or board.get('production_revision')!=selection['production_revision']:fail.append('exact candidate binding drift')
 if board.get('source_asset_board_sha256')!=sha(EP/'active-asset-board.json') or board.get('rights_contract_sha256')!=sha(ROOT/'toonbaazi/production/rights-clearance-contract.json'):fail.append('rights intake source hash drift')
 expected={row['id'] for row in assets['assets']}
 declared_count=board.get('planned_visual_count')
 if (len(assets['assets'])!=63 or len(expected)!=63 or len(rows)!=63
     or type(declared_count) is not int or declared_count!=63
     or {row.get('planned_asset_id') for row in rows}!=expected):
  fail.append('planned visual rights coverage drift')
 if any(row.get('category')!='visuals' or row.get('creation_state')!='not_created' or row.get('provenance_state')!='missing' or row.get('rights_state')!='unverified' or row.get('state')!='PENDING_ASSET_CREATION_AND_PROVENANCE' for row in rows):fail.append('planned asset truth state inflated')
 null_fields=('final_asset_sha256','lawful_basis','evidence_reference','commercial_youtube','intended_territory_covered','derivative_use_allowed')
 if any(any(row.get(field) is not None for field in null_fields) for row in rows):fail.append('missing exact-asset rights evidence was fabricated')
 categories=board.get('categories',[])
 if [row.get('category') for row in categories]!=contract['required_categories'] or any(row.get('state')!='PENDING_EXACT_FINAL_ASSET_EVIDENCE' for row in categories):fail.append('six-category routing drift')
 if any('policy_rights' not in row.get('responsible_roles',[]) for row in categories):fail.append('policy-rights team routing missing')
 if board.get('process_completion_score')!=100 or board.get('final_clearance_score') is not None or board.get('verified_rights_items')!=0 or board.get('team_execution_score') is not None:fail.append('process/final score boundary drift')
 if any(value is not False for value in board.get('boundaries',{}).values()):fail.append('rights intake claim boundary drift')
 report={'ok':not fail,'process_completion_score':board.get('process_completion_score'),'planned_visual_assets':len(rows),'categories':len(categories),'verified_rights_items':board.get('verified_rights_items'),'final_clearance_score':board.get('final_clearance_score'),'failures':fail,'truth':board.get('truth')};print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
