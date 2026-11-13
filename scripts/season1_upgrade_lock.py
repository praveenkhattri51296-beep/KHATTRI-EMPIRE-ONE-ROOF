#!/usr/bin/env python3
"""Verify Season 1 remains active, EP01-first and honest about unknowable performance."""
from __future__ import annotations
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def load(p):return json.loads((ROOT/p).read_text(encoding='utf-8'))
def main():
 c=load('toonbaazi/production/season1-upgrade-contract.json');eps=load('toonbaazi/episodes.json')['jobs'];fail=[]
 checks={'season1_active':c.get('status')=='ACTIVE_SEASON_PRIORITY_EP01_FIRST','twelve_registered':len(eps)==12 and all(e.get('season')==1 for e in eps),'ep01_only_active':c['roadmap']['active_episode']=='tb-s01e01' and c['roadmap']['full_later_scripts_allowed_now'] is False,'season2_deferred':c['roadmap']['season2_state']=='DEFERRED_NOT_ACTIVE','title_bot_separate':c['title_bot']['separate_role']=='packaging_lab','khattri_not_compulsory':c['title_bot']['khattri_name_required'] is False,'hashtags_separate':c['title_bot']['hashtags_separate'] is True,'no_pre_script_score':c['title_bot']['score_before_exact_script'] is None,'ctr_unknown':c['ctr_prepublication']['prediction_score'] is None and 'CTR' in c['ctr_prepublication']['cannot_know_before_publication'],'scope_honest':c['score_scope']['contract_completeness']==100 and all(c['score_scope'][k] is None for k in ('season1_creative_quality','ctr','audience_potential','release_readiness'))}
 for k,v in checks.items():
  if not v:fail.append(k)
 report={'ok':not fail,'scope':'season1_upgrade_governance','contract_completeness_score':100 if not fail else None,'registered_episodes':len(eps),'active_episode':c['roadmap']['active_episode'],'season2_state':c['roadmap']['season2_state'],'season1_creative_quality_score':None,'ctr':None,'audience_potential_score':None,'failures':fail,'truth':'100 is contract completeness only. Season quality, CTR, audience potential and release readiness require separate real evidence.'}
 print(json.dumps(report,indent=2,ensure_ascii=False));return 0 if not fail else 1
if __name__=='__main__':raise SystemExit(main())
