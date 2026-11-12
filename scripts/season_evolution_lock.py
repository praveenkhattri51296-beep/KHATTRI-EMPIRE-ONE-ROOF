#!/usr/bin/env python3
"""Verify EP01 registry truth and fail-closed future-season evolution rules."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def load(p):return json.loads((ROOT/p).read_text(encoding='utf-8'))
def main():
 failures=[];truth=load('toonbaazi/truth.json');episodes=load('toonbaazi/episodes.json');contract=load('toonbaazi/production/season-evolution-contract.json')
 ep=next((x for x in episodes['jobs'] if x['slug']=='tb-s01e01'),{})
 script=ROOT/truth['active_episode']['script_path'];digest=hashlib.sha256(script.read_bytes()).hexdigest()
 checks={'ep01_active_runtime_510':ep.get('active_runtime_sec')==510,'ep01_active_hash':ep.get('active_script_sha256')==digest,'ep01_stage3_status':ep.get('status')=='selected_version_b_active_stage3_blocked','title_score_100':sum(contract['title_agent']['scorecard_100'].values())==100,'title_page_cap_80':contract['title_agent']['page_evidence_cap']==80,'khattri_not_compulsory_title':'omit unless' in contract['title_agent']['khattri_name_default'],'future_scripts_fail_closed':contract['script_generation_gate']['full_later_season_scripts_allowed_now'] is False,'no_candidate_promoted':contract['new_character_lab']['canon_promoted']==[]}
 required={'name','function','motive','flaw','competence','vulnerability','dialogue_rhythm','comic_engine','khattri_relationship','independent_relationships'}
 candidates=contract['new_character_lab']['candidates'];checks['candidate_schema']=len(candidates)>=4 and all(required<=set(x) and len(x['independent_relationships'])>=2 for x in candidates);checks['unique_candidate_names']=len({x['name'] for x in candidates})==len(candidates)
 for k,v in checks.items():
  if not v:failures.append(k)
 report={'ok':not failures,'scope':'registry_and_season_evolution_governance','governance_score':100 if not failures else None,'creative_quality_score':None,'audience_potential_score':None,'ep01':{'title':ep.get('title'),'runtime_seconds':ep.get('active_runtime_sec'),'status':ep.get('status'),'sha256':digest},'future_character_candidates':len(candidates),'future_scripts_allowed_now':contract['script_generation_gate']['full_later_season_scripts_allowed_now'],'failures':failures,'truth':'A passing 100 is governance completeness for this named contract only. It is not a title, character, script, season, audience or release score.'}
 print(json.dumps(report,indent=2,ensure_ascii=False));return 0 if not failures else 1
if __name__=='__main__':raise SystemExit(main())
