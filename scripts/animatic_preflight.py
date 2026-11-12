#!/usr/bin/env python3
"""Validate the EP01 animatic blueprint and build its rights-honest asset manifest."""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"
PLAN = EPISODE / "animatic-plan-v1.json"
BOARD = EPISODE / "scene-board.json"
CUES = EPISODE / "dialogue-cues-v1.json"
ASSETS = EPISODE / "animatic-asset-manifest-v1.json"
TIMING = EPISODE / "dialogue-timing-v1.json"
ASSET_BOARD = EPISODE / "asset-production-board-v1.json"
SUBTITLE_MANIFEST = EPISODE / "subtitles-hinglish-scratch-v1.json"
SUBTITLE_SRT = EPISODE / "subtitles-hinglish-scratch-v1.srt"
REPORT = ROOT / "reports/animatic-preflight.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def asset_kind(asset_id: str) -> str:
    prefix = asset_id.split("_", 1)[0]
    return {
        "BG": "background",
        "CHAR": "character_pose_or_performance",
        "PROP": "prop_or_interface",
        "FX": "effect",
        "CROWD": "crowd_design",
        "IMAGE": "story_insert",
        "TITLE": "title_card",
    }.get(prefix, "unclassified")


def main() -> int:
    plan, board, cues = load(PLAN), load(BOARD), load(CUES)
    failures: list[str] = []
    shots = plan.get("shots", [])
    scenes = board.get("scenes", [])
    scene_map = {row["id"]: row for row in scenes}

    if plan.get("episode") != board.get("episode") or plan.get("runtime_seconds") != board.get("runtime_seconds"):
        failures.append("plan and scene board identity/runtime drift")
    if plan.get("status") != "animatic_blueprint_not_rendered":
        failures.append("animatic status overclaims production")
    if len(shots) != 30 or len({row.get("id") for row in shots}) != len(shots):
        failures.append("expected 30 uniquely identified shots")

    expected_start = 0
    shot_counts: Counter[str] = Counter()
    assigned_cues: list[str] = []
    for shot in shots:
        scene_id = shot.get("scene")
        start, end = shot.get("start"), shot.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or start != expected_start or end <= start:
            failures.append(f"non-contiguous or invalid timing: {shot.get('id')}")
            break
        expected_start = end
        scene = scene_map.get(scene_id)
        if not scene or start < scene["start"] or end > scene["end"]:
            failures.append(f"shot outside scene boundary: {shot.get('id')}")
        if end - start > 20:
            failures.append(f"shot exceeds 20-second animatic ceiling: {shot.get('id')}")
        if len(shot.get("screen_text", [])) > plan.get("editorial_rules", {}).get("maximum_simultaneous_screen_lines"):
            failures.append(f"screen text overload: {shot.get('id')}")
        if not shot.get("framing") or not shot.get("action") or not shot.get("assets"):
            failures.append(f"shot lacks production direction: {shot.get('id')}")
        shot_counts[scene_id] += 1
        assigned_cues.extend(shot.get("cues", []))

    if expected_start != board.get("runtime_seconds"):
        failures.append("shot plan does not end at exact episode runtime")
    if set(shot_counts) != set(scene_map) or any(shot_counts[scene] != 3 for scene in scene_map):
        failures.append("every scene must have exactly three animatic shots")

    expected_cues = [row.get("id") for row in cues.get("cues", [])]
    if Counter(assigned_cues) != Counter(expected_cues):
        failures.append("dialogue cue assignment is incomplete or duplicated")
    cue_scene = {row.get("id"): row.get("scene") for row in cues.get("cues", [])}
    for shot in shots:
        if any(cue_scene.get(cue) != shot.get("scene") for cue in shot.get("cues", [])):
            failures.append(f"cross-scene cue assignment: {shot.get('id')}")

    boundaries = plan.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("animatic boundaries are missing or unsafe")

    timing = load(TIMING)
    timing_rows = timing.get("cues", [])
    timing_by_shot: dict[str, list[dict]] = {}
    for row in timing_rows:
        timing_by_shot.setdefault(row.get("shot"), []).append(row)
    timing_safe = (
        timing.get("status") == "scratch_timing_not_recorded"
        and timing.get("source_plan_sha256") == digest(PLAN)
        and timing.get("source_cues_sha256") == digest(CUES)
        and Counter(row.get("cue_id") for row in timing_rows) == Counter(expected_cues)
        and not timing.get("pressure_shots")
        and bool(timing.get("boundaries"))
        and all(value is False for value in timing.get("boundaries", {}).values())
    )
    shot_by_id = {shot.get("id"): shot for shot in shots}
    for shot_id, rows in timing_by_shot.items():
        shot = shot_by_id.get(shot_id)
        ordered = sorted(rows, key=lambda row: row.get("target_start", -1))
        if not shot or any(row.get("target_start", 0) < shot["start"] or row.get("target_end", 0) > shot["end"] or row.get("target_end", 0) <= row.get("target_start", 0) for row in ordered):
            timing_safe = False
        if any(left.get("target_end", 0) > right.get("target_start", 0) for left, right in zip(ordered, ordered[1:])):
            timing_safe = False
    if not timing_safe:
        failures.append("scratch dialogue timing is stale, pressured or invalid")

    unique_assets = sorted({asset for shot in shots for asset in shot.get("assets", [])})
    manifest = load(ASSETS)
    manifest_safe = (
        manifest.get("source_plan_sha256") == digest(PLAN)
        and manifest.get("asset_count") == len(unique_assets) == 52
        and {row.get("id") for row in manifest.get("assets", [])} == set(unique_assets)
        and all(row.get("kind") == asset_kind(row.get("id", "")) and row.get("production_state") == "required_not_created" and row.get("rights_state") == "unverified" and row.get("final_use_allowed") is False for row in manifest.get("assets", []))
        and all(manifest.get("rules", {}).values())
    )
    if not manifest_safe:
        failures.append("animatic asset manifest is stale or overclaims readiness")

    asset_board = load(ASSET_BOARD)
    asset_board_safe = (
        asset_board.get("status") == "production_board_not_artwork"
        and asset_board.get("source_plan_sha256") == digest(PLAN)
        and asset_board.get("source_manifest_sha256") == digest(ASSETS)
        and asset_board.get("asset_count") == len(unique_assets) == 52
        and {row.get("id") for row in asset_board.get("assets", [])} == set(unique_assets)
        and sum(asset_board.get("priority_counts", {}).values()) == 52
        and all(row.get("production_state") == "not_started" and row.get("rights_state") == "unverified" and row.get("final_use_allowed") is False for row in asset_board.get("assets", []))
        and bool(asset_board.get("boundaries"))
        and all(value is False for value in asset_board.get("boundaries", {}).values())
    )
    if not asset_board_safe:
        failures.append("asset production board is stale or overclaims readiness")

    subtitle_manifest = load(SUBTITLE_MANIFEST)
    subtitle_events = subtitle_manifest.get("events", [])
    ordered_subtitles = sorted(subtitle_events, key=lambda row: (row.get("start", -1), row.get("end", -1)))
    subtitles_safe = (
        subtitle_manifest.get("status") == "scratch_subtitles_not_human_reviewed"
        and subtitle_manifest.get("source_timing_sha256") == digest(TIMING)
        and subtitle_manifest.get("output_srt_sha256") == digest(SUBTITLE_SRT)
        and subtitle_manifest.get("cue_count") == len(expected_cues) == 53
        and set(row.get("cue_id") for row in subtitle_events) == set(expected_cues)
        and Counter(row.get("cue_id") for row in subtitle_events) >= Counter(expected_cues)
        and subtitle_manifest.get("maximum_characters_per_line") == 42
        and subtitle_manifest.get("maximum_lines_per_event") == 2
        and subtitle_manifest.get("minimum_event_duration_seconds", 0) >= 1.2
        and subtitle_manifest.get("maximum_estimated_characters_per_second", 999) <= 22
        and all(len(row.get("lines", [])) <= 2 and all(len(line) <= 42 for line in row.get("lines", [])) for row in subtitle_events)
        and all(left.get("end", 0) <= right.get("start", 0) for left, right in zip(ordered_subtitles, ordered_subtitles[1:]))
        and bool(subtitle_manifest.get("boundaries"))
        and all(value is False for value in subtitle_manifest.get("boundaries", {}).values())
    )
    if not subtitles_safe:
        failures.append("scratch subtitle packet is stale, unreadable or overclaims review")

    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "episode": plan.get("episode"),
        "ok": not failures,
        "failures": failures,
        "runtime_seconds": plan.get("runtime_seconds"),
        "shots": len(shots),
        "scenes": len(scene_map),
        "dialogue_cues_assigned_once": Counter(assigned_cues) == Counter(expected_cues),
        "dialogue_cues": len(expected_cues),
        "scratch_dialogue_timing_valid": timing_safe,
        "timing_pressure_shots": len(timing.get("pressure_shots", [])),
        "asset_requirements": len(unique_assets),
        "asset_manifest_valid": manifest_safe,
        "asset_production_board_valid": asset_board_safe,
        "asset_priority_counts": asset_board.get("priority_counts", {}),
        "scratch_subtitles_valid": subtitles_safe,
        "scratch_subtitle_events": len(subtitle_events),
        "subtitle_minimum_event_seconds": subtitle_manifest.get("minimum_event_duration_seconds"),
        "subtitle_maximum_estimated_cps": subtitle_manifest.get("maximum_estimated_characters_per_second"),
        "animatic_exists": False,
        "external_receipt_verified": False,
        "release_ready": False,
        "truth": "The blueprint is production-ready only as an animatic input. Perceptual pacing, mobile legibility and story clarity still require a rendered animatic and human review.",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
