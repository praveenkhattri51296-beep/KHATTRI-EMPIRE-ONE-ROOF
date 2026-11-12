#!/usr/bin/env python3
"""Validate active EP01 V2 evidence packets without turning preparation into approval."""
from __future__ import annotations
import hashlib,json,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PLAN=ROOT/"toonbaazi/production/episodes/tb-s01e01/evidence-readiness-v2.json";REPORT=ROOT/"reports/evidence-readiness.json"
def load(path):return json.loads(Path(path).read_text(encoding="utf-8"))
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def main()->int:
 plan=load(PLAN);fail=[];src=plan.get("sources",{})
 for name,spec in src.items():
  p=ROOT/spec.get("path","")
  if not p.is_file() or digest(p)!=spec.get("sha256"):fail.append(f"source hash drift: {name}")
 cues=load(ROOT/src["dialogue_cues"]["path"]);rows=cues.get("cues",[])
 cue_safe=len(rows)==src["dialogue_cues"]["cue_count"]==46 and len({x.get("scene") for x in rows})==src["dialogue_cues"]["scene_count"]==14 and dict(Counter(x.get("speaker") for x in rows))==src["dialogue_cues"]["speaker_counts"] and all(x.get("recording_state")=="not_recorded" and x.get("rights_state")=="unverified" for x in rows)
 if not cue_safe:fail.append("dialogue cue readiness drift")
 board=load(ROOT/src["scene_board"]["path"]);board_safe=board.get("runtime_seconds")==src["scene_board"]["runtime_seconds"]==510 and len(board.get("scenes",[]))==src["scene_board"]["scene_count"]==14
 if not board_safe:fail.append("scene-board readiness drift")
 anim=load(ROOT/src["animatic_plan"]["path"]);manifest=load(ROOT/src["animatic_assets"]["path"]);timing=load(ROOT/src["dialogue_timing"]["path"]);assets=load(ROOT/src["asset_production_board"]["path"]);subs=load(ROOT/src["scratch_subtitles"]["path"]);lang=load(ROOT/src["language_comparison"]["path"])
 assigned=[c for shot in anim.get("shots",[]) for c in shot.get("cues",[])]
 anim_safe=anim.get("status")=="active_blueprint_not_rendered" and len(anim.get("shots",[]))==src["animatic_plan"]["shot_count"]==42 and Counter(assigned)==Counter(x.get("id") for x in rows) and manifest.get("required_assets")==src["animatic_assets"]["asset_count"]==63 and timing.get("cue_count")==src["dialogue_timing"]["cue_count"]==46 and len(timing.get("pressure_shots",[]))==src["dialogue_timing"]["pressure_shots"]==0 and Counter(x.get("cue_id") for x in timing.get("cues",[]))==Counter(x.get("id") for x in rows) and len(assets.get("assets",[]))==src["asset_production_board"]["asset_count"]==63 and sum(assets.get("priority_counts",{}).values())==63 and subs.get("cue_count")==src["scratch_subtitles"]["cue_count"]==46 and subs.get("event_count")==src["scratch_subtitles"]["event_count"]==48 and subs.get("minimum_event_duration_seconds",0)>=1.2 and subs.get("maximum_estimated_characters_per_second",999)<=22 and subs.get("output_srt_sha256")==digest(ROOT/src["scratch_subtitles_srt"]["path"]) and all(v is False for v in subs.get("boundaries",{}).values()) and all(x.get("creation_state")=="not_created" and x.get("rights_state")=="unverified" for x in assets.get("assets",[])) and all(v is False for v in anim.get("boundaries",{}).values())
 if not anim_safe:fail.append("active V2 animatic readiness drift")
 language_safe=len(lang.get("comparisons",[]))==src["language_comparison"]["comparison_count"]==3 and all(x.get("selected_on_page")=="selective" for x in lang.get("comparisons",[])) and all(v is False for v in lang.get("boundaries",{}).values())
 if not language_safe:fail.append("language-pass readiness drift")
 contract=load(ROOT/src["receipt_contract"]["path"]);ready=plan.get("receipt_readiness",{});receipt_safe=set(ready)==set(contract.get("receipts",{})) and all(x.get("external_receipt_state")=="pending" and x.get("cannot_be_self_attested") is True for x in ready.values()) and ready.get("owner-approval.json",{}).get("owner_actionable_now") is False and set(ready.get("rights-clearance.json",{}).get("categories",{}))=={"script","visuals","voices","music","sfx","thumbnail"}
 if not receipt_safe:fail.append("receipt readiness premature or incomplete")
 boundary_safe=bool(plan.get("boundaries")) and all(v is False for v in plan["boundaries"].values())
 if not boundary_safe:fail.append("evidence readiness unsafe boundary")
 report={"version":2,"generated_at":datetime.now(timezone.utc).isoformat(),"episode":"tb-s01e01","active_lane":"v2_owner_directed_reconciliation","ok":not fail,"failures":fail,"prepared_packets":len(ready),"verified_receipts":0,"owner_actionable_now":False,"source_hashes_match":not any(x.startswith("source hash drift") for x in fail),"cue_manifest_match":cue_safe,"scene_board_match":board_safe,"animatic_blueprint_match":anim_safe,"language_pass_match":language_safe,"receipt_contract_match":receipt_safe,"boundaries_safe":boundary_safe,"runtime_seconds":510,"scene_count":14,"cue_count":46,"shot_count":42,"asset_count":63,"prior_versions_preserved":True,"truth":"Preparation reduces future manual work but does not prove performance, rights, render quality or owner approval."}
 REPORT.parent.mkdir(exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+"\n");print(json.dumps(report,indent=2));return 1 if fail else 0
if __name__=="__main__":sys.exit(main())
