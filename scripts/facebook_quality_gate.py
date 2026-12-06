#!/usr/bin/env python3
"""Facebook automated quality gate — rejects low-quality or non-compliant
drafts before any human or notification ever sees them.

This is Facebook's own gate, shaped around Facebook's own decided strategy:
cross-post rights-cleared CH2 clips with native sound-off captions first
(see config/facebook-content-strategy.json). It actively enforces that
dependency instead of trusting it: a cross-posted draft without the source
channel's own rights clearance is rejected outright. Reuses the neutral
fearbait-term check in `scripts/content_safety_checks.py`.

CH3 is not an allowed source channel here: it is now a standalone
disclosed-AI identity, independent of CH2/Facebook (see
config/ch3-content-direction.json).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_SOURCE_CHANNELS = ("CH2",)

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.content_safety_checks import fearbait_terms
    from scripts.viral_caption_seo_framework import validate_caption_seo_package
except ModuleNotFoundError:
    from content_safety_checks import fearbait_terms
    from viral_caption_seo_framework import validate_caption_seo_package


def evaluate_asset(asset: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    if not isinstance(asset, dict):
        return {"ok": False, "failures": ["asset is not an object"]}

    source_channel = asset.get("source_channel")
    if source_channel not in ALLOWED_SOURCE_CHANNELS:
        failures.append(f"source_channel must be one of {ALLOWED_SOURCE_CHANNELS}")
    if asset.get("source_rights_cleared") is not True:
        failures.append("source asset is not marked rights_cleared by its own channel")
    if asset.get("source_qc_state") != "pass":
        failures.append("source asset has not passed its own channel's QC")
    if asset.get("draft_placeholder") is not False:
        failures.append("asset must explicitly be a non-placeholder production variant")

    # Facebook's own strategy is sound-off-first viewing: a clip with no
    # burned-in/attached caption track is not ready, regardless of the
    # source channel's state.
    if not asset.get("captions_attached"):
        failures.append("no caption track attached for sound-off viewing")

    text = asset.get("page_post_text")
    if isinstance(text, str) and fearbait_terms(text):
        failures.append("page post text contains a banned fear/diagnosis-bait term")

    # Premium additions (owner rule: 100/100 or it does not advance).
    post_text = asset.get("page_post_text")
    if not isinstance(post_text, str) or len(post_text.strip()) < 40:
        failures.append("premium: page post text too thin for a premium first post")
    if not isinstance(asset.get("page_post_hook"), str) or not asset.get("page_post_hook", "").strip():
        failures.append("premium: no muted-autoplay 3s hook line present")
    if asset.get("premium_graded") is not True:
        failures.append("premium: asset has not been graded by empire_premium_grade_gate")

    if "caption_seo" in asset:
        seo_report = validate_caption_seo_package(
            asset.get("caption_seo"),
            expected_channel="Facebook",
        )
        failures.extend(f"caption_seo: {failure}" for failure in seo_report["failures"])

    return {"ok": not failures, "failures": failures}


def main() -> int:
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "failures": ["usage: facebook_quality_gate.py <draft-manifest.json>"]}))
        return 2
    path = Path(sys.argv[1])
    try:
        asset = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "failures": [f"unreadable manifest: {type(exc).__name__}"]}))
        return 2
    report = evaluate_asset(asset)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
