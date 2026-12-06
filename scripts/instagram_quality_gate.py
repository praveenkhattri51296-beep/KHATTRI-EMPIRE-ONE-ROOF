#!/usr/bin/env python3
"""Instagram automated quality gate — rejects low-quality or non-compliant
drafts before any human or notification ever sees them.

This is Instagram's own gate, shaped around Instagram's own decided strategy:
a *disclosed* standalone AI visual storydesk (see
config/instagram-persona-strategy.json) — the undisclosed human-passing
avatar option was already rejected for policy/takedown risk, so this gate
actively enforces the disclosure instead of trusting it stays true forever.
Reuses the channel-neutral fearbait-term check in
`scripts/content_safety_checks.py`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MAX_CAPTION_CHARS = 2200  # Instagram's own caption length ceiling
AI_DISCLOSURE_MARKERS = ("ai", "animated", "cgi", "generated")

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
    if asset.get("draft_placeholder") is not False:
        failures.append("draft_placeholder must be explicitly false for production-ready Instagram content")

    caption = asset.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        failures.append("missing caption")
    else:
        if len(caption) > MAX_CAPTION_CHARS:
            failures.append(f"caption exceeds {MAX_CAPTION_CHARS} characters")
        if fearbait_terms(caption):
            failures.append("caption contains a banned fear/diagnosis-bait term")

    # Disclosure is not optional. This channel's whole persona decision
    # (config/instagram-persona-strategy.json) depends on staying disclosed;
    # a draft without a visible disclosure marker is rejected outright,
    # it does not quietly ship as "probably fine".
    disclosed = bool(asset.get("disclosed_as_ai") is True)
    marker_present = isinstance(caption, str) and any(
        marker in caption.casefold() for marker in AI_DISCLOSURE_MARKERS
    )
    if not disclosed or not marker_present:
        failures.append("missing explicit AI/animated disclosure in metadata and caption text")

    if asset.get("source_channel") is not None:
        failures.append("Instagram source policy allows original Instagram assets only; cross-channel reuse is blocked")

    if "caption_seo" in asset:
        seo_report = validate_caption_seo_package(
            asset.get("caption_seo"),
            expected_channel="Instagram",
            expected_caption=caption if isinstance(caption, str) else None,
        )
        failures.extend(f"caption_seo: {failure}" for failure in seo_report["failures"])

    return {"ok": not failures, "failures": failures}


def main() -> int:
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "failures": ["usage: instagram_quality_gate.py <draft-manifest.json>"]}))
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
