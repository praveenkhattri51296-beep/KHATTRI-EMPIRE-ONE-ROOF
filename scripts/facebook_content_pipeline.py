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
DRAFTS_DIR_REL = Path("facebook/production/drafts")
DEFAULT_SLOT_ID = "FB-DRAFT-001"

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from scripts import empire_premium_grade_gate  # noqa: E402
try:
    from scripts.facebook_quality_gate import evaluate_asset
    from scripts.facebook_crosspost_engine import eligible_source_assets
    from scripts.viral_caption_seo_framework import build_caption_seo, build_facebook_post_recommendation
except ModuleNotFoundError:
    from facebook_quality_gate import evaluate_asset
    from facebook_crosspost_engine import eligible_source_assets
    from viral_caption_seo_framework import build_caption_seo, build_facebook_post_recommendation


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def build_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    strategy = _load_json(root / STRATEGY_REL)
    if strategy is None:
        # No cross-post strategy decided yet: this engine refuses to invent
        # one on the spot, it only executes an existing autonomous decision.
        return None

    source_channels = strategy.get("source_channels") or []
    requested_source = source_channels[0] if source_channels else None
    verified_sources = eligible_source_assets(root) if requested_source == "CH2" else []
    source = verified_sources[0] if verified_sources else None
    source_channel = "CH2" if source is not None else None

    caption_seo = None
    source_page_post_text = None
    page_post_hook = None
    copy_recommendation = None
    page_post_text = "Draft placeholder: waiting for a separately released CH2 source."
    if source is not None:
        source_page_post_text = str(source["facebook_post_text"])
        # Curate a separate source-only recommendation; never rewrite the
        # released CH2 page_post_text on Facebook's behalf.
        copy_recommendation = build_facebook_post_recommendation(source_page_post_text)
        caption_seo = build_caption_seo(
            "Facebook",
            title=source_page_post_text,
            hook=source_page_post_text,
            body=source_page_post_text,
            caption=source_page_post_text,
            source_channel="CH2",
        )
        page_post_hook = copy_recommendation.get("hook")
        # Keep the release-bound page_post_text exact. The framework's
        # caption/hashtag/CTA variant is a Facebook-native recommendation;
        # changing the release copy needs a separate source-contract review.
        page_post_text = source_page_post_text

    asset = {
        "slot_id": slot_id,
        "generated_by": "facebook_content_pipeline_v2_caption_seo",
        "draft_placeholder": True,
        "source_channel": source_channel,
        "source_rights_cleared": source is not None,
        "source_qc_state": "pass" if source is not None else "pending",
        "captions_attached": source is not None,
        "source_page_post_text": source_page_post_text,
        "page_post_text": page_post_text,
        "page_post_hook": page_post_hook,
        "muted_hook": page_post_hook,
        "facebook_copy_recommendation": copy_recommendation,
        "caption_seo": caption_seo,
        "caption_seo_state": "READY_FOR_CHANNEL_QC" if caption_seo is not None else "BLOCKED_SOURCE_RELEASE_REQUIRED",
    }
    # Premium grade (owner rule): grade the real artifact; only 100/100 is
    # marked premium_graded, which the quality gate then enforces.
    premium = empire_premium_grade_gate.evaluate("Facebook", draft=asset, extra=asset)
    empire_premium_grade_gate.record_audit({
        "channel": "Facebook", "ok": premium.get("ok"), "score": premium.get("score"),
        "verdict": premium.get("verdict"), "graded_at_utc": premium.get("graded_at_utc"),
        "subject": slot_id,
        "failed_criteria": [b["criterion"] for b in premium.get("breakdown", []) if not b["passed"]],
    })
    asset["premium_score"] = premium.get("score")
    asset["premium_graded"] = (
        premium.get("ok") is True
        and type(premium.get("score")) is int
        and premium.get("score") == 100
    )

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
