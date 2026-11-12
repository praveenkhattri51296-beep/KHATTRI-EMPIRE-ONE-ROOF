#!/usr/bin/env python3
"""Verify EP01 exact-candidate page scores and fail-closed stage state."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EP = ROOT / "toonbaazi/production/episodes/tb-s01e01"
SCORE = EP / "ep01-exact-page-score.json"
PIPELINE = ROOT / "toonbaazi/production/next-episode-autopilot.json"
EVALUATION = ROOT / "toonbaazi/production/evaluation-system.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def verify() -> dict:
    score = load(SCORE)
    pipeline = load(PIPELINE)
    evaluation = load(EVALUATION)
    script = ROOT / score["candidate_path"]
    failures: list[str] = []
    actual_hash = hashlib.sha256(script.read_bytes()).hexdigest() if script.is_file() else None
    if actual_hash != score.get("candidate_sha256"):
        failures.append("exact candidate hash drift")

    cards = {card["id"]: card for card in evaluation["separate_scorecards"]}
    reported: dict[str, int] = {}
    for receipt in score.get("scorecards", []):
        card_id = receipt.get("scorecard_id")
        if card_id not in cards:
            failures.append(f"unknown scorecard: {card_id}")
            continue
        raw = sum(receipt.get("dimensions", {}).values())
        if raw != receipt.get("raw_score"):
            failures.append(f"{card_id}: raw score arithmetic drift")
        expected_reported = min(raw, receipt.get("evidence_cap", 100))
        if expected_reported != receipt.get("reported_score"):
            failures.append(f"{card_id}: evidence cap arithmetic drift")
        if not receipt.get("evidence_paths") or any(not (ROOT / path).is_file() for path in receipt["evidence_paths"]):
            failures.append(f"{card_id}: missing evidence path")
        reported[card_id] = expected_reported

    stages = {stage["id"]: stage for stage in pipeline["stages"]}
    stage_rows = {stage["id"]: stage for stage in score.get("pipeline_stages", [])}
    for stage_id in ("owner_direction_and_reference_intake", "idea_tournament", "script_and_dialogue"):
        if stage_id not in stages or stage_id not in stage_rows:
            failures.append(f"missing EP01 pipeline stage: {stage_id}")

    if stage_rows.get("owner_direction_and_reference_intake", {}).get("reported_scores") != [reported.get("reference_intake_100")]:
        failures.append("reference stage score drift")
    if stage_rows.get("idea_tournament", {}).get("reported_scores") != [reported.get("idea_treatment_100")]:
        failures.append("idea stage score drift")
    expected_script = [
        reported.get("script_100"),
        reported.get("dialogue_comedy_language_100"),
        reported.get("khattri_dignity_and_aura_100"),
    ]
    if stage_rows.get("script_and_dialogue", {}).get("reported_scores") != expected_script:
        failures.append("script stage score drift")

    dialogue = next((row for row in score["scorecards"] if row["scorecard_id"] == "dialogue_comedy_language_100"), {})
    if dialogue.get("hard_gates", {}).get("current_platform_review") is not False:
        failures.append("missing current platform review was hidden")
    if score.get("current_stage") != 3 or not stage_rows.get("script_and_dialogue", {}).get("status", "").startswith("BLOCKED_"):
        failures.append("EP01 must remain blocked at stage 3")
    if score.get("release_ready") is not False or score.get("quality_proven") is not False or score.get("owner_approved") is not False:
        failures.append("page score was confused with final proof")

    return {
        "ok": not failures,
        "candidate_sha256": actual_hash,
        "page_scores": reported,
        "current_stage": score.get("current_stage"),
        "current_stage_status": stage_rows.get("script_and_dialogue", {}).get("status"),
        "release_ready": score.get("release_ready"),
        "failures": failures,
        "truth": score.get("truth"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not args.verify:
        parser.error("use --verify")
    report = verify()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
