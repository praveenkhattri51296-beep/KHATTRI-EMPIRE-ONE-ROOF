#!/usr/bin/env python3
"""Deterministic CH2 EP01 automated animatic blueprint & timing QC.

Validates active-animatic-plan.json, active-dialogue-cues.json,
active-animatic-retention-packet.json, active-animatic-assets.json, and
active-scene-board.json under toonbaazi/production/episodes/<episode>/ without
fabricating human visual observation, rendered MP4 status, or publish authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EPISODE = "tb-s01e01"
EPISODES_ROOT = ROOT / "toonbaazi" / "production" / "episodes"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def evaluate_animatic_qc(episode_dir: Path) -> dict[str, Any]:
    plan_path = episode_dir / "active-animatic-plan.json"
    cues_path = episode_dir / "active-dialogue-cues.json"
    board_path = episode_dir / "active-scene-board.json"
    assets_path = episode_dir / "active-animatic-assets.json"
    retention_path = episode_dir / "active-animatic-retention-packet.json"

    required_files = [plan_path, cues_path, board_path, assets_path, retention_path]
    missing_files = [str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p) for p in required_files if not p.is_file()]
    if missing_files:
        return {
            "schema": "CH2_AUTOMATED_ANIMATIC_QC_V1",
            "episode": episode_dir.name,
            "ok": False,
            "verdict": "FAIL",
            "missing_files": missing_files,
            "honesty_boundaries": {
                "claims_human_observation": False,
                "claims_rendered_animatic": False,
                "claims_final_render_qc": False,
                "authorizes_publish": False,
            },
        }

    plan = _load_json(plan_path)
    cues = _load_json(cues_path)
    assets = _load_json(assets_path)
    retention = _load_json(retention_path)

    board_sha = _sha256_file(board_path)
    cues_sha = _sha256_file(cues_path)
    plan_sha = _sha256_file(plan_path)

    fps = int(plan.get("fps") or 0)
    runtime_seconds = int(plan.get("runtime_seconds") or 0)
    shots = list(plan.get("shots") or [])
    cue_list = list(cues.get("cues") or [])
    asset_list = list(assets.get("assets") or [])
    retention_shots = list(retention.get("shots") or [])
    watchpoint_shot_ids = [str(s.get("id")) for s in retention_shots if isinstance(s, dict) and s.get("watchpoints")]
    declared_watchpoint_count = int(retention.get("deterministic_watchpoint_shots") or 0)

    failures: list[str] = []

    if plan.get("source_board_sha256") != board_sha:
        failures.append("source_board_sha256_mismatch")
    if plan.get("source_cues_sha256") != cues_sha:
        failures.append("source_cues_sha256_mismatch")
    if assets.get("source_plan_sha256") != plan_sha:
        failures.append("assets_source_plan_sha256_mismatch")
    if retention.get("plan_sha256") != plan_sha:
        failures.append("retention_plan_sha256_mismatch")

    if fps <= 0:
        failures.append("invalid_fps")
    if runtime_seconds <= 0:
        failures.append("invalid_runtime_seconds")
    if len(shots) != int(plan.get("shot_count") or -1):
        failures.append("shot_count_mismatch")

    cursor = 0
    seen_shot_ids: set[str] = set()
    mapped_cues: set[str] = set()
    duplicate_cue_mappings: list[str] = []
    shot_durations: list[int] = []
    shot_assets_referenced: set[str] = set()
    zero_asset_shots: list[str] = []

    for idx, shot in enumerate(shots):
        sid = str(shot.get("id") or f"index-{idx}")
        if sid in seen_shot_ids:
            failures.append(f"duplicate_shot_id:{sid}")
        seen_shot_ids.add(sid)

        start = int(shot.get("start", -1))
        end = int(shot.get("end", -1))
        frames = int(shot.get("frames", -1))
        if start != cursor:
            failures.append(f"timeline_gap_or_overlap:{sid}:expected_start={cursor}:got={start}")
        if end <= start:
            failures.append(f"non_positive_shot_duration:{sid}")
        dur = end - start
        shot_durations.append(dur)
        if dur < 2:
            failures.append(f"shot_too_short_for_360px_readability:{sid}:{dur}s")
        if dur > 30:
            failures.append(f"shot_exceeds_30s_deadzone_limit:{sid}:{dur}s")
        if fps > 0 and frames != dur * fps:
            failures.append(f"frame_count_mismatch:{sid}:expected={dur * fps}:got={frames}")
        cursor = end

        for cid in shot.get("cues") or []:
            if cid in mapped_cues:
                duplicate_cue_mappings.append(cid)
            mapped_cues.add(cid)

        s_assets = list(shot.get("assets") or [])
        if not s_assets:
            zero_asset_shots.append(sid)
        for aid in s_assets:
            shot_assets_referenced.add(str(aid))

    if cursor != runtime_seconds:
        failures.append(f"timeline_end_mismatch:expected={runtime_seconds}:got={cursor}")
    if duplicate_cue_mappings:
        failures.append(f"duplicate_cue_mappings:{','.join(sorted(duplicate_cue_mappings))}")
    if zero_asset_shots:
        failures.append(f"shots_missing_assets:{','.join(zero_asset_shots)}")

    expected_cues = {str(c.get("id")) for c in cue_list if c.get("id")}
    unmapped_cues = sorted(expected_cues - mapped_cues)
    unknown_cues = sorted(mapped_cues - expected_cues)
    if unmapped_cues:
        failures.append(f"unmapped_dialogue_cues:{','.join(unmapped_cues)}")
    if unknown_cues:
        failures.append(f"unknown_dialogue_cues:{','.join(unknown_cues)}")

    declared_asset_ids = {str(a.get("id")) for a in asset_list if a.get("id")}
    undeclared_assets = sorted(shot_assets_referenced - declared_asset_ids)
    if undeclared_assets:
        failures.append(f"undeclared_shot_assets:{','.join(undeclared_assets)}")

    unknown_watchpoints = sorted(set(watchpoint_shot_ids) - seen_shot_ids)
    if unknown_watchpoints:
        failures.append(f"unknown_retention_watchpoints:{','.join(unknown_watchpoints)}")
    if declared_watchpoint_count != len(watchpoint_shot_ids):
        failures.append(
            f"retention_watchpoint_count_mismatch:declared={declared_watchpoint_count}:actual={len(watchpoint_shot_ids)}"
        )
    if len(retention_shots) != len(shots):
        failures.append(f"retention_shot_count_mismatch:expected={len(shots)}:got={len(retention_shots)}")

    created_assets = sum(1 for a in asset_list if a.get("creation_state") not in (None, "not_created"))

    ok = len(failures) == 0
    return {
        "schema": "CH2_AUTOMATED_ANIMATIC_QC_V1",
        "episode": str(plan.get("episode") or episode_dir.name),
        "ok": ok,
        "verdict": "PASS_DETERMINISTIC_BLUEPRINT_QC" if ok else "FAIL",
        "source_artifacts": {
            "active_animatic_plan": str(plan_path.relative_to(ROOT)) if plan_path.is_relative_to(ROOT) else str(plan_path),
            "active_animatic_plan_sha256": plan_sha,
            "active_dialogue_cues_sha256": cues_sha,
            "active_scene_board_sha256": board_sha,
        },
        "metrics": {
            "fps": fps,
            "runtime_seconds": runtime_seconds,
            "timeline_covered_seconds": cursor,
            "shot_count": len(shots),
            "min_shot_seconds": min(shot_durations) if shot_durations else 0,
            "max_shot_seconds": max(shot_durations) if shot_durations else 0,
            "dialogue_cues_total": len(expected_cues),
            "dialogue_cues_mapped": len(mapped_cues & expected_cues),
            "required_assets_declared": len(declared_asset_ids),
            "assets_referenced_in_shots": len(shot_assets_referenced),
            "assets_created_count": created_assets,
            "retention_watchpoints_count": len(watchpoint_shot_ids),
        },
        "failures": failures,
        "honesty_boundaries": {
            "claims_human_observation": False,
            "claims_rendered_animatic": False,
            "claims_final_render_qc": False,
            "authorizes_publish": False,
            "note": (
                "Checks deterministic blueprint, timeline continuity, SHA-256 bindings, "
                "dialogue cue coverage, and watchpoint integrity only. Human visual observation "
                "of a rendered MP4 remains required by animatic-qc-review-contract.json."
            ),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic CH2 automated animatic blueprint QC.")
    parser.add_argument("--episode", default=DEFAULT_EPISODE, help="Episode directory under toonbaazi/production/episodes/")
    parser.add_argument("--write-report", action="store_true", help="Write automated-animatic-qc-report.json inside the episode folder")
    args = parser.parse_args(argv)

    ep_dir = EPISODES_ROOT / args.episode
    report = evaluate_animatic_qc(ep_dir)
    if args.write_report:
        out_path = ep_dir / "automated-animatic-qc-report.json"
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
