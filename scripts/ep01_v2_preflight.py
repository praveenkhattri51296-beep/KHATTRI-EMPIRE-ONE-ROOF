#!/usr/bin/env python3
"""Fail-closed validation for the active EP01 V2 reconciliation package."""
from __future__ import annotations
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/"toonbaazi/production/episodes/tb-s01e01";REPORT=ROOT/"reports/ep01-v2-preflight.json"
def load(n):return json.loads((EP/n).read_text(encoding="utf-8"))
def sha(n):return hashlib.sha256((EP/n).read_bytes()).hexdigest()
def main()->int:
 fail=[];sel=load("episode-canon-v2.json");board=load("scene-board-v2.json");cues=load("dialogue-cues-v2.json");plan=load("animatic-plan-v2.json");timing=load("dialogue-timing-v2.json");subs=load("subtitles-hinglish-scratch-v2.json");manifest=load("animatic-asset-manifest-v2.json");assets=load("asset-production-board-v2.json");lang=load("language-pass-comparison-v2.json");pack=load("packaging-tournament-v2.json")
 script="script-v2.md"
 if sel.get("active_script_sha256")!=sha(script) or cues.get("source_sha256")!=sha(script) or board.get("source_sha256")!=sha(script):fail.append("active script hash drift")
 if sel.get("status")!="owner_directed_reconciliation_active_final_story_approval_pending":fail.append("active selection state drift")
 preserved={"script-v1.md","ultimate-battle/version-a-foundation-perfected.md","ultimate-battle/version-b-event-level.md"}
 if not preserved.issubset({str(p.relative_to(EP)) for p in EP.rglob("*") if p.is_file()}):fail.append("preserved predecessor missing")
 scenes=board.get("scenes",[]);shots=plan.get("shots",[]);rows=cues.get("cues",[]);timed=timing.get("cues",[])
 if board.get("runtime_seconds")!=510 or len(scenes)!=14 or scenes[0].get("start")!=0 or scenes[-1].get("end")!=510 or any(a.get("end")!=b.get("start") for a,b in zip(scenes,scenes[1:])):fail.append("scene timeline invalid")
 if plan.get("runtime_seconds")!=510 or plan.get("shot_count")!=42 or len(shots)!=42 or any(x.get("frames")!=(x.get("end")-x.get("start"))*30 for x in shots):fail.append("42-shot plan invalid")
 cue_ids=[x.get("id") for x in rows];assigned=[cid for x in shots for cid in x.get("cues",[])]
 if cues.get("cue_count")!=46 or len(cue_ids)!=46 or sorted(cue_ids)!=sorted(assigned) or len(set(assigned))!=46:fail.append("cue coverage invalid")
 if timing.get("cue_count")!=46 or len(timed)!=46 or timing.get("pressure_shots")!=[]:fail.append("scratch timing invalid")
 if subs.get("cue_count")!=46 or subs.get("event_count")!=48 or subs.get("maximum_characters_per_line")!=42 or subs.get("maximum_lines_per_event")!=2 or subs.get("minimum_event_duration_seconds",0)<1.2 or subs.get("maximum_estimated_characters_per_second",999)>22 or subs.get("output_srt_sha256")!=sha("subtitles-hinglish-scratch-v2.srt"):fail.append("subtitle package invalid")
 if manifest.get("required_assets")!=63 or len(manifest.get("assets",[]))!=63 or len(assets.get("assets",[]))!=63 or sum(assets.get("priority_counts",{}).values())!=63:fail.append("asset package invalid")
 if any(x.get("creation_state")!="not_created" or x.get("rights_state")!="unverified" for x in assets.get("assets",[])):fail.append("asset truth boundary drift")
 if len(lang.get("comparisons",[]))!=3 or {x.get("selected_on_page") for x in lang.get("comparisons",[])}!={"selective"} or lang.get("boundaries",{}).get("claims_table_read_winner") is not False:fail.append("language comparison invalid")
 script_text=(EP/script).read_text(encoding="utf-8")
 for line in ("Ye bakchodi band kar.","Iski bakwaas script todni hai.","Bhaad mein ja."):
  if line not in script_text:fail.append("selected language line missing: "+line)
 if pack.get("evidence_cap")!=80 or pack.get("recommended_pair",{}).get("state")!="page_recommendation_not_owner_approved" or pack.get("boundaries",{}).get("claims_audience_sample") is not False:fail.append("packaging truth boundary invalid")
 boundaries=[sel.get("boundaries",{}),plan.get("boundaries",{}),manifest.get("boundaries",{}),lang.get("boundaries",{}),pack.get("boundaries",{})]
 if any(any(v is not False for v in b.values()) for b in boundaries):fail.append("false readiness boundary")
 report={"version":1,"episode":"tb-s01e01","ok":not fail,"failures":fail,"active_script_sha256":sha(script),"runtime_seconds":510,"scenes":len(scenes),"shots":len(shots),"cues":len(rows),"timing_pressure_shots":len(timing.get("pressure_shots",[])),"subtitle_events":subs.get("event_count"),"assets":len(assets.get("assets",[])),"asset_priority_counts":assets.get("priority_counts"),"language_comparisons":len(lang.get("comparisons",[])),"prior_versions_preserved":True,"final_story_approved":False,"artwork_exists":False,"audio_exists":False,"release_ready":False,"truth":"V2 is the active owner-directed production-reconciliation lane, not final approval or completed production."}
 REPORT.parent.mkdir(exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2));return 1 if fail else 0
if __name__=="__main__":sys.exit(main())
