#!/usr/bin/env python3
"""Validate EP01 evidence packets without turning preparation into approval."""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PLAN=ROOT/"toonbaazi/production/episodes/tb-s01e01/evidence-readiness-v1.json"
REPORT=ROOT/"reports/evidence-readiness.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    plan=load(PLAN);failures=[]
    sources=plan.get("sources",{})
    for name,spec in sources.items():
        path=ROOT/spec.get("path","")
        if not path.is_file() or digest(path)!=spec.get("sha256"):
            failures.append(f"source hash drift: {name}")

    cues=load(ROOT/sources.get("dialogue_cues",{}).get("path","missing"))
    cue_rows=cues.get("cues",[])
    cue_safe=(
        len(cue_rows)==sources.get("dialogue_cues",{}).get("cue_count")==53
        and len({row.get("scene") for row in cue_rows})==sources.get("dialogue_cues",{}).get("scene_count")==10
        and dict(Counter(row.get("speaker") for row in cue_rows))==sources.get("dialogue_cues",{}).get("speaker_counts")
        and all(row.get("recording_state")=="not_recorded" and row.get("rights_state")=="unverified" for row in cue_rows)
    )
    if not cue_safe: failures.append("dialogue cue readiness drift")

    board=load(ROOT/sources.get("scene_board",{}).get("path","missing"))
    board_safe=(
        board.get("runtime_seconds")==sources.get("scene_board",{}).get("runtime_seconds")==480
        and len(board.get("scenes",[]))==sources.get("scene_board",{}).get("scene_count")==10
    )
    if not board_safe: failures.append("scene-board readiness drift")

    animatic=load(ROOT/sources.get("animatic_plan",{}).get("path","missing"))
    animatic_assets=load(ROOT/sources.get("animatic_assets",{}).get("path","missing"))
    dialogue_timing=load(ROOT/sources.get("dialogue_timing",{}).get("path","missing"))
    asset_board=load(ROOT/sources.get("asset_production_board",{}).get("path","missing"))
    scratch_subtitles=load(ROOT/sources.get("scratch_subtitles",{}).get("path","missing"))
    assigned=[cue for shot in animatic.get("shots",[]) for cue in shot.get("cues",[])]
    animatic_safe=(
        animatic.get("status")=="animatic_blueprint_not_rendered"
        and len(animatic.get("shots",[]))==sources.get("animatic_plan",{}).get("shot_count")==30
        and Counter(assigned)==Counter(row.get("id") for row in cue_rows)
        and animatic_assets.get("asset_count")==sources.get("animatic_assets",{}).get("asset_count")==52
        and dialogue_timing.get("cue_count")==sources.get("dialogue_timing",{}).get("cue_count")==53
        and len(dialogue_timing.get("pressure_shots",[]))==sources.get("dialogue_timing",{}).get("pressure_shots")==0
        and Counter(row.get("cue_id") for row in dialogue_timing.get("cues",[]))==Counter(row.get("id") for row in cue_rows)
        and all(row.get("timing_state")=="scratch_estimate_not_performance_evidence" and row.get("recording_state")=="not_recorded" and row.get("rights_state")=="unverified" for row in dialogue_timing.get("cues",[]))
        and asset_board.get("asset_count")==sources.get("asset_production_board",{}).get("asset_count")==52
        and sum(asset_board.get("priority_counts",{}).values())==52
        and scratch_subtitles.get("cue_count")==sources.get("scratch_subtitles",{}).get("cue_count")==53
        and scratch_subtitles.get("event_count")==sources.get("scratch_subtitles",{}).get("event_count")==62
        and scratch_subtitles.get("status")=="scratch_subtitles_not_human_reviewed"
        and scratch_subtitles.get("minimum_event_duration_seconds",0)>=1.2
        and scratch_subtitles.get("maximum_estimated_characters_per_second",999)<=22
        and all(value is False for value in scratch_subtitles.get("boundaries",{}).values())
        and all(row.get("production_state")=="not_started" and row.get("rights_state")=="unverified" and row.get("final_use_allowed") is False for row in asset_board.get("assets",[]))
        and all(row.get("production_state")=="required_not_created" and row.get("rights_state")=="unverified" and row.get("final_use_allowed") is False for row in animatic_assets.get("assets",[]))
        and all(value is False for value in animatic.get("boundaries",{}).values())
    )
    if not animatic_safe: failures.append("animatic blueprint readiness drift")

    contract=load(ROOT/sources.get("receipt_contract",{}).get("path","missing"))
    required_receipts=set(contract.get("receipts",{}))
    readiness=plan.get("receipt_readiness",{})
    receipt_safe=(
        set(readiness)==required_receipts
        and all(row.get("external_receipt_state")=="pending" and row.get("cannot_be_self_attested") is True for row in readiness.values())
        and readiness.get("owner-approval.json",{}).get("owner_actionable_now") is False
        and set(readiness.get("rights-clearance.json",{}).get("categories",{}))=={"script","visuals","voices","music","sfx","thumbnail"}
    )
    if not receipt_safe: failures.append("receipt readiness is missing, premature or overclaimed")

    boundaries=plan.get("boundaries",{})
    boundary_safe=bool(boundaries) and all(value is False for value in boundaries.values())
    if not boundary_safe: failures.append("evidence readiness boundaries authorize or claim unsafe work")

    report={
        "version":1,
        "generated_at":datetime.now(timezone.utc).isoformat(),
        "episode":plan.get("episode"),
        "ok":not failures,
        "failures":failures,
        "prepared_packets":len(readiness),
        "verified_receipts":0,
        "owner_actionable_now":False,
        "source_hashes_match":not any(item.startswith("source hash drift") for item in failures),
        "cue_manifest_match":cue_safe,
        "scene_board_match":board_safe,
        "animatic_blueprint_match":animatic_safe,
        "receipt_contract_match":receipt_safe,
        "boundaries_safe":boundary_safe,
        "truth":"Preparation reduces future manual work but does not prove performance, rights, render quality or owner approval.",
    }
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 1 if failures else 0


if __name__=="__main__":
    sys.exit(main())
