#!/usr/bin/env python3
"""Verify the evidence-gated Toonbaazi next-episode pipeline.

This verifier validates the control contract only. It never awards creative quality,
claims audience performance, approves release, or publishes anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE_PATH = ROOT / "toonbaazi/production/next-episode-autopilot.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def verify() -> dict:
    errors: list[str] = []
    pipeline = load(PIPELINE_PATH)
    agents = load((PIPELINE_PATH.parent / pipeline["team_registry"]).resolve())["agents"]
    evaluations = load((PIPELINE_PATH.parent / pipeline["evaluation_system"]).resolve())
    registry_path = (PIPELINE_PATH.parent / pipeline["reference_registry"]).resolve()
    registry = load(registry_path)

    agent_ids = {agent["id"] for agent in agents}
    scorecard_ids = {card["id"] for card in evaluations["separate_scorecards"]}
    stages = pipeline.get("stages", [])

    orders = [stage.get("order") for stage in stages]
    if orders != list(range(1, len(stages) + 1)):
        errors.append("stage orders must be contiguous and start at 1")

    seen_ids: set[str] = set()
    for stage in stages:
        stage_id = stage.get("id")
        if not stage_id or stage_id in seen_ids:
            errors.append(f"missing or duplicate stage id: {stage_id!r}")
        seen_ids.add(stage_id)

        unknown_owners = sorted(set(stage.get("owners", [])) - agent_ids)
        if unknown_owners:
            errors.append(f"{stage_id}: unknown owners: {unknown_owners}")
        if not stage.get("required_evidence"):
            errors.append(f"{stage_id}: required_evidence must not be empty")

        cards = stage.get("scorecards", [])
        if stage.get("scorecard"):
            cards = [stage["scorecard"]]
        for card in cards:
            if card == "observed_performance_not_creative_quality":
                continue
            if card not in scorecard_ids:
                errors.append(f"{stage_id}: unknown scorecard: {card}")

    required_contract = {
        "scorecard_id",
        "candidate_sha256",
        "raw_score",
        "evidence_cap",
        "reported_score",
        "scoring_command",
        "evidence_paths",
        "reviewer_id",
        "reviewed_at_utc",
        "hard_gates",
    }
    actual_contract = set(pipeline.get("score_contract", {}).get("required", []))
    missing_contract = sorted(required_contract - actual_contract)
    if missing_contract:
        errors.append(f"score contract missing: {missing_contract}")

    capabilities = pipeline.get("current_capabilities", {})
    for forbidden_claim in (
        "automatic_artistic_proof",
        "automatic_human_review",
        "automatic_rights_clearance",
        "automatic_owner_approval",
        "automatic_publish_authority",
        "youtube_analytics_connected",
    ):
        if capabilities.get(forbidden_claim) is not False:
            errors.append(f"capability must remain false without evidence: {forbidden_claim}")

    owner_names = {
        item["name"] for item in registry.get("owner_named_repository_verified", [])
    }
    expected_names = {"HardToonz", "Hows Hardy", "NOT YOUR TYPE", "Salman Khan", "KGF", "Pushpa"}
    missing_names = sorted(expected_names - owner_names)
    if missing_names:
        errors.append(f"reference registry missing recovered names: {missing_names}")

    if not registry.get("owner_reference_name_unrecovered"):
        errors.append("unrecovered owner-reference lane must be preserved")
    if not registry.get("team_discovery_seeds_not_owner_claims"):
        errors.append("team discovery seed pool must not be empty")

    return {
        "ok": not errors,
        "pipeline": pipeline["name"],
        "stages": len(stages),
        "registered_roles": len(agent_ids),
        "recovered_named_references": len(owner_names),
        "team_discovery_seeds": len(registry["team_discovery_seeds_not_owner_claims"]),
        "automatic_routing": capabilities.get("automatic_proposal_and_preflight"),
        "automatic_truthful_blocking": capabilities.get("automatic_truthful_blocking"),
        "automatic_publish_authority": capabilities.get("automatic_publish_authority"),
        "youtube_analytics_connected": capabilities.get("youtube_analytics_connected"),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true", help="verify pipeline contract")
    args = parser.parse_args()
    if not args.verify:
        parser.error("use --verify")
    report = verify()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
