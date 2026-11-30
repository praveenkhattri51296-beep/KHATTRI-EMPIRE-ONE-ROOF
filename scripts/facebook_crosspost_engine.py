#!/usr/bin/env python3
"""Facebook cross-post integration engine — finds which CH2/CH3 assets are
*actually* safe to reuse on Facebook, without trusting any channel's claim.

Per Facebook's own decided strategy (config/facebook-content-strategy.json),
Facebook only ever reuses rights-cleared CH2/CH3 assets. This script is the
one place that independently verifies that claim: it reads CH2's real
`review-status.json` and CH3's real draft manifests directly, instead of
letting a Facebook-side draft assert `source_rights_cleared: true` on its
own. If nothing is actually cleared yet, the eligible list is honestly empty.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CH2_REVIEW_STATUS_REL = Path("toonbaazi/production/episodes/tb-s01e01/review-status.json")
CH3_DRAFTS_DIR_REL = Path("ch3/production/drafts")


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

    drafts_dir = root / CH3_DRAFTS_DIR_REL
    if drafts_dir.is_dir():
        for path in sorted(drafts_dir.glob("*.json")):
            draft = _load_json(path)
            if isinstance(draft, dict) and draft.get("rights_cleared") is True:
                eligible.append({
                    "source_channel": "CH3",
                    "slot_id": draft.get("slot_id"),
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
            "This list only includes assets this script independently verified as "
            "rights_cleared in their own channel's real status file. A Facebook-side "
            "draft's own self-reported source_rights_cleared is never trusted alone."
        ),
    }


def main() -> int:
    print(json.dumps(build_manifest(ROOT), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
