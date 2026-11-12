#!/usr/bin/env python3
"""Build a deterministic EP01 asset-production board from the shot blueprint."""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"
PLAN_PATH = EPISODE / "animatic-plan-v1.json"
MANIFEST_PATH = EPISODE / "animatic-asset-manifest-v1.json"
OUTPUT = EPISODE / "asset-production-board-v1.json"

plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))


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


unique_assets = sorted({asset for shot in plan["shots"] for asset in shot["assets"]})
manifest = {
    "version": 1,
    "episode": plan["episode"],
    "source_plan": str(PLAN_PATH.relative_to(ROOT)),
    "source_plan_sha256": hashlib.sha256(PLAN_PATH.read_bytes()).hexdigest(),
    "asset_count": len(unique_assets),
    "assets": [{"id": asset, "kind": asset_kind(asset), "production_state": "required_not_created", "rights_state": "unverified", "final_use_allowed": False} for asset in unique_assets],
    "rules": {
        "original_creation_required": True,
        "reference_images_are_not_final_assets": True,
        "temporary_assets_must_be_watermarked": True,
        "every_final_asset_requires_provenance": True
    },
    "truth": "This is a production shopping list, not evidence that artwork exists or rights are cleared."
}
MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
manifest_by_id = {row["id"]: row for row in manifest["assets"]}
uses: dict[str, list[dict]] = defaultdict(list)
for shot in plan["shots"]:
    for asset in shot["assets"]:
        uses[asset].append({"shot": shot["id"], "scene": shot["scene"], "start": shot["start"]})


def priority(first_start: int, use_count: int) -> str:
    if first_start < 135 or use_count >= 3:
        return "P0"
    if first_start < 315:
        return "P1"
    return "P2"


def lane(kind: str) -> str:
    if kind == "background":
        return "environment_design"
    if kind in {"character_pose_or_performance", "crowd_design"}:
        return "character_and_performance"
    if kind in {"prop_or_interface", "story_insert", "title_card"}:
        return "props_graphics_and_ui"
    if kind == "effect":
        return "effects_and_compositing"
    return "production_design_review"

rows = []
for asset_id in sorted(manifest_by_id):
    base = manifest_by_id[asset_id]
    asset_uses = sorted(uses[asset_id], key=lambda row: (row["start"], row["shot"]))
    first = asset_uses[0]["start"]
    rows.append({
        "id": asset_id,
        "kind": base["kind"],
        "lane": lane(base["kind"]),
        "priority": priority(first, len(asset_uses)),
        "first_needed_second": first,
        "use_count": len(asset_uses),
        "shots": [row["shot"] for row in asset_uses],
        "scenes": sorted({row["scene"] for row in asset_uses}),
        "production_state": "not_started",
        "design_review_state": "pending",
        "provenance_state": "pending",
        "rights_state": "unverified",
        "final_use_allowed": False,
    })
rows.sort(key=lambda row: ({"P0": 0, "P1": 1, "P2": 2}[row["priority"]], row["first_needed_second"], row["id"]))
priority_counts = Counter(row["priority"] for row in rows)
lane_counts = Counter(row["lane"] for row in rows)
board = {
    "version": 1,
    "episode": plan["episode"],
    "status": "production_board_not_artwork",
    "source_plan": str(PLAN_PATH.relative_to(ROOT)),
    "source_plan_sha256": hashlib.sha256(PLAN_PATH.read_bytes()).hexdigest(),
    "source_manifest": str(MANIFEST_PATH.relative_to(ROOT)),
    "source_manifest_sha256": hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest(),
    "asset_count": len(rows),
    "priority_counts": dict(sorted(priority_counts.items())),
    "lane_counts": dict(sorted(lane_counts.items())),
    "execution_order": [
        "P0 identity, cold-open, reusable environment and repeated assets",
        "P1 escalation and midpoint assets",
        "P2 relationship-cost, payoff and final-thread assets",
        "independent design-distance review",
        "provenance and rights evidence before final use"
    ],
    "assets": rows,
    "boundaries": {
        "claims_any_artwork_created": False,
        "claims_design_approved": False,
        "claims_provenance_verified": False,
        "claims_rights_cleared": False,
        "authorizes_reference_copying": False,
        "authorizes_external_publish": False
    },
    "truth": "Priority is derived from first screen need and reuse. It does not prove artwork, originality distance, provenance, rights or approval."
}
OUTPUT.write_text(json.dumps(board, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"output": str(OUTPUT.relative_to(ROOT)), "assets": len(rows), "priority_counts": board["priority_counts"], "lane_counts": board["lane_counts"]}, indent=2))
