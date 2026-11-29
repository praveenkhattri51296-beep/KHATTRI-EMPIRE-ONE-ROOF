#!/usr/bin/env python3
"""Verify EP01 exact-candidate page scores and fail-closed stage state."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import _read as _read_bounded, _object as _strict_object
EP = ROOT / "toonbaazi/production/episodes/tb-s01e01"
SCORE = EP / "ep01-exact-page-score.json"
PIPELINE = ROOT / "toonbaazi/production/next-episode-autopilot.json"
EVALUATION = ROOT / "toonbaazi/production/evaluation-system.json"


def load(path: Path) -> dict:
    raw, _ = _read_bounded(path.absolute(), 256 * 1024)
    return _strict_object(raw)


def _index(rows, key, failures, label):
    """Reject ambiguous identities instead of silently taking the last row."""
    indexed = {}
    if not isinstance(rows, list) or not rows:
        failures.append('ambiguous ' + label)
        return indexed
    for row in rows:
        identifier = row.get(key) if isinstance(row, dict) else None
        if not isinstance(identifier, str) or not identifier.strip() or identifier in indexed:
            failures.append('ambiguous ' + label)
            continue
        indexed[identifier] = row
    return indexed


def verify() -> dict:
    score = load(SCORE)
    pipeline = load(PIPELINE)
    evaluation = load(EVALUATION)
    # This verifier covers the existing exact EP01 candidate only. A field in
    # an input receipt cannot authorize arbitrary local content reads.
    candidate = "toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md"
    failures: list[str] = []
    actual_hash = None
    if score.get("candidate_path") != candidate:
        failures.append("exact candidate path drift")
    else:
        raw, _ = _read_bounded((ROOT / candidate).absolute(), 2_000_000)
        actual_hash = hashlib.sha256(raw).hexdigest()
    if actual_hash != score.get("candidate_sha256"):
        failures.append("exact candidate hash drift")

    cards = _index(evaluation.get("separate_scorecards"), "id", failures, "scorecard definitions")
    receipts = _index(score.get("scorecards"), "scorecard_id", failures, "scorecard receipts")
    # These are the five existing stage score references below. A missing
    # receipt must not compare equal to a caller-supplied null stage score.
    required_cards = {"reference_intake_100", "idea_treatment_100", "script_100",
                      "dialogue_comedy_language_100", "khattri_dignity_and_aura_100"}
    if not required_cards.issubset(cards) or not required_cards.issubset(receipts):
        failures.append("required EP01 scorecard definition or receipt missing")
    reported: dict[str, int] = {}
    for receipt in receipts.values():
        card_id = receipt.get("scorecard_id")
        if card_id not in cards:
            failures.append(f"unknown scorecard: {card_id}")
            continue
        dimensions = receipt.get("dimensions")
        limits = cards[card_id].get("dimensions")
        if (not isinstance(dimensions, dict) or not isinstance(limits, dict) or not limits
                or dimensions.keys() != limits.keys()
                or any(type(maximum) is not int or not 0 < maximum <= 100
                       or type(dimensions[key]) is not int or not 0 <= dimensions[key] <= maximum
                       for key, maximum in limits.items())):
            failures.append(f"{card_id}: rubric dimensions invalid")
            continue
        if any(type(receipt.get(key)) is not int or not 0 <= receipt[key] <= 100
               for key in ("raw_score", "evidence_cap", "reported_score")):
            failures.append(f"{card_id}: score bounds invalid")
            continue
        raw = sum(dimensions.values())
        if raw != receipt.get("raw_score"):
            failures.append(f"{card_id}: raw score arithmetic drift")
        expected_reported = min(raw, receipt.get("evidence_cap", 100))
        if expected_reported != receipt.get("reported_score"):
            failures.append(f"{card_id}: evidence cap arithmetic drift")
        paths = receipt.get("evidence_paths")
        # Receipt strings are repository-relative labels, not authority to
        # probe arbitrary device paths. Validate the entire collection first.
        safe_paths = (isinstance(paths, list) and bool(paths)
                      and all(isinstance(path, str) and bool(path)
                              and not path.startswith('/') and '\\' not in path
                              and ':' not in path and not any(ord(char) < 32 for char in path)
                              and all(part not in ('', '.', '..') for part in path.split('/'))
                              for path in paths))
        if not safe_paths:
            failures.append(f"{card_id}: invalid evidence paths")
        elif len(set(paths)) != len(paths):
            failures.append(f"{card_id}: duplicate evidence paths")
        elif any(not (ROOT / path).is_file() for path in paths):
            failures.append(f"{card_id}: missing evidence path")
        reported[card_id] = expected_reported

    stages = _index(pipeline.get("stages"), "id", failures, "pipeline stage definitions")
    stage_rows = _index(score.get("pipeline_stages"), "id", failures, "pipeline stage receipts")
    for stage_id in ("owner_direction_and_reference_intake", "idea_tournament", "script_and_dialogue"):
        if stage_id not in stages or stage_id not in stage_rows:
            failures.append(f"missing EP01 pipeline stage: {stage_id}")
        values = stage_rows.get(stage_id, {}).get("reported_scores")
        if (not isinstance(values, list) or not values
                or any(type(value) is not int or not 0 <= value <= 100 for value in values)):
            failures.append(f"{stage_id}: stage score types invalid")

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

    dialogue = receipts.get("dialogue_comedy_language_100", {})
    if dialogue.get("hard_gates", {}).get("current_platform_review") is not False:
        failures.append("missing current platform review was hidden")
    if type(score.get("current_stage")) is not int or score.get("current_stage") != 3 or not stage_rows.get("script_and_dialogue", {}).get("status", "").startswith("BLOCKED_"):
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
    try:
        report = verify()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        # Do not emit private paths, malformed source values or tracebacks.
        report = {"ok": False, "release_ready": False,
                  "failures": ["EP01 score input unavailable, malformed or unsafe"]}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
