#!/usr/bin/env python3
"""Facebook cross-post integration engine — finds which CH2 assets are
*actually* safe to reuse on Facebook, without trusting any channel's claim.

Per Facebook's own decided strategy (config/facebook-content-strategy.json),
Facebook only ever reuses rights-cleared CH2 clips. This script is the one
place that independently verifies that claim: it reads CH2's real
`review-status.json` directly, instead of letting a Facebook-side draft
assert `source_rights_cleared: true` on its own. If nothing is actually
cleared yet, the eligible list is honestly empty.

CH3 is intentionally not a source here: CH3 was pivoted (2026-11-30) to a
standalone disclosed-AI research-desk identity, structurally independent
from CH2's Toonbaazi IP (see config/ch3-content-direction.json). Facebook is
scoped to CH2's own clips specifically, per the owner's explicit
instruction, not every cleared channel's output.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CH2_REVIEW_STATUS_REL = Path("toonbaazi/production/episodes/tb-s01e01/review-status.json")


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def eligible_source_assets(root: Path = ROOT) -> list[dict[str, Any]]:
    eligible: list[dict[str, Any]] = []

    ch2_status = _load_json(root / CH2_REVIEW_STATUS_REL)
    checks = (ch2_status or {}).get("checks") if isinstance(ch2_status, dict) else None
    if isinstance(checks, dict) and checks.get("asset_rights") == "pass":
        eligible.append({
            "source_channel": "CH2",
            "episode": ch2_status.get("episode"),
            "rights_cleared": True,
        })

    return eligible


def build_manifest(root: Path = ROOT) -> dict[str, Any]:
    eligible = eligible_source_assets(root)
    return {
        "schema": "FACEBOOK_CROSSPOST_ELIGIBILITY_V1",
        "eligible_count": len(eligible),
        "eligible": eligible,
        "honesty_caveat": (
            "This list only includes CH2 assets this script independently verified as "
            "rights_cleared in CH2's own real review-status.json. A Facebook-side "
            "draft's own self-reported source_rights_cleared is never trusted alone. "
            "CH3 is intentionally excluded: it is now a standalone identity, not a "
            "Facebook source channel."
        ),
    }


def main() -> int:
    print(json.dumps(build_manifest(ROOT), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
