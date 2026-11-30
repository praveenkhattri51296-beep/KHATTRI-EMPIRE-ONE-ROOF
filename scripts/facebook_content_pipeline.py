#!/usr/bin/env python3
"""Facebook content pipeline — turns the already-decided cross-post strategy
into a concrete draft post, then self-checks it with Facebook's own quality
gate before writing anything down.

This does not invent page-post copywriting quality: the post text is a
structural placeholder, explicitly labeled as such. What is real here is
that the source channel's actual rights/QC state is read from CH2's real
`review-status.json` instead of assumed, so a draft cannot silently claim a
source clip is cleared when it is not.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STRATEGY_REL = Path("config/facebook-content-strategy.json")
CH2_REVIEW_STATUS_REL = Path("toonbaazi/production/episodes/tb-s01e01/review-status.json")
DRAFTS_DIR_REL = Path("facebook/production/drafts")
DEFAULT_SLOT_ID = "FB-DRAFT-001"

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.facebook_quality_gate import evaluate_asset
except ModuleNotFoundError:
    from facebook_quality_gate import evaluate_asset


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _source_state(review_status: dict[str, Any] | None) -> tuple[bool, str]:
    checks = (review_status or {}).get("checks")
    if not isinstance(checks, dict):
        return False, "unknown"
    rights_cleared = checks.get("asset_rights") == "pass"
    all_pass = all(str(v).startswith("pass") for v in checks.values())
    qc_state = "pass" if all_pass else "pending"
    return rights_cleared, qc_state


def build_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    strategy = _load_json(root / STRATEGY_REL)
    if strategy is None:
        # No cross-post strategy decided yet: this engine refuses to invent
        # one on the spot, it only executes an existing autonomous decision.
        return None

    source_channels = strategy.get("source_channels") or []
    source_channel = source_channels[0] if source_channels else None
    review_status = _load_json(root / CH2_REVIEW_STATUS_REL) if source_channel == "CH2" else None
    rights_cleared, qc_state = _source_state(review_status)

    asset = {
        "slot_id": slot_id,
        "generated_by": "facebook_content_pipeline_v1",
        "draft_placeholder": True,
        "source_channel": source_channel,
        "source_rights_cleared": rights_cleared,
        "source_qc_state": qc_state,
        "captions_attached": True,
        "page_post_text": f"New clip from {source_channel or 'Toonbaazi'} \u2014 watch now.",
    }
    qc = evaluate_asset(asset)
    return {"asset": asset, "qc": qc}


def run(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> int:
    decision = build_draft(root, slot_id)
    if decision is None:
        print(json.dumps({"ok": False, "failures": ["no Facebook content strategy decided yet"]}))
        return 1
    out_dir = root / DRAFTS_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slot_id}.json"
    out_path.write_text(json.dumps(decision["asset"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"draft_path": str(out_path.relative_to(root)), "qc": decision["qc"]}, indent=2, ensure_ascii=False))
    return 0 if decision["qc"]["ok"] else 1


def main() -> int:
    slot_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SLOT_ID
    return run(ROOT, slot_id)


if __name__ == "__main__":
    sys.exit(main())
