#!/usr/bin/env python3
"""Verify the non-canon Season 2 treatment lab stays original, balanced and fail-closed."""
from __future__ import annotations
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 x=json.loads((ROOT/'toonbaazi/development/season-2-treatment-lab.json').read_text(encoding='utf-8'));fail=[];eps=x.get('episodes',[])
 if len(eps)!=6:fail.append('six treatment runway required')
 ids=[e.get('id') for e in eps];titles=[e.get('working_title') for e in eps]
 if len(ids)!=len(set(ids)) or len(titles)!=len(set(titles)):fail.append('duplicate treatment id/title')
 required={'id','working_title','title_state','lead_engine','premise','khattri_use','character_change','fair_hook','title_brief'}
 if any(not required<=set(e) for e in eps):fail.append('treatment schema incomplete')
 if any(e.get('title_state')!='working_label_not_title_agent_winner' for e in eps):fail.append('working title promoted without evidence')
 if sum('Khattri' in t for t in titles)>0:fail.append('Khattri made compulsory in titles')
 hand=x.get('title_agent_handoff',{})
 if hand.get('required_per_episode')!=12 or hand.get('khattri_name_required') is not False or hand.get('hashtags_scored_separately') is not True or hand.get('winner_requires_rendered_mobile_test') is not True:fail.append('title-agent handoff drift')
 b=x.get('boundaries',{})
 if any(v is not False for v in b.values()):fail.append('non-canon boundary drift')
 if x.get('reference_distance',{}).get('external_research_complete') is not False:fail.append('external research manufactured')
 report={'ok':not fail,'scope':'season2_treatment_preparation','treatments':len(eps),'working_titles':len(titles),'khattri_named_titles':sum('Khattri' in t for t in titles),'scripts_written':b.get('scripts_written'),'creative_quality_score':None,'audience_score':None,'failures':fail,'truth':'Passing verifies treatment preparation and boundaries only; it does not score creative quality, predict audience response or approve Season 2.'}
 print(json.dumps(report,indent=2,ensure_ascii=False));return 0 if not fail else 1
if __name__=='__main__':raise SystemExit(main())
