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
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MAX_CAPTION_CHARS = 2200  # Instagram's own caption length ceiling
AI_DISCLOSURE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:A\.?\s*I\.?|ANIMATED|C\.?G\.?I\.?|GENERATED)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
VISUAL_AI_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:A\.?I\.?|ARTIFICIAL\s+INTELLIGENCE|C\.?G\.?I\.?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
DEFAULT_VISUAL_POLICY = {
    "allowed_disclosure_surfaces": ["caption", "description", "metadata"],
    "forbid_ai_disclosure_in_rendered_text": True,
    "watermark_policy": "CHANNEL_BRANDING_ONLY",
    "channel_brand": "VELOCE DESK",
    "raster_ocr_claimed": False,
}


def _visual_policy() -> dict[str, Any]:
    path = ROOT / "config" / "ig-reel-playbook.json"
    try:
        playbook = json.loads(path.read_text(encoding="utf-8"))
        policy = playbook.get("visual_disclosure_policy") if isinstance(playbook, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        policy = None
    if not isinstance(policy, dict):
        return dict(DEFAULT_VISUAL_POLICY)
    merged = {**DEFAULT_VISUAL_POLICY, **policy}
    if (
        not isinstance(merged.get("allowed_disclosure_surfaces"), list)
        or not all(isinstance(item, str) for item in merged["allowed_disclosure_surfaces"])
        or not isinstance(merged.get("channel_brand"), str)
        or not merged["channel_brand"].strip()
    ):
        return dict(DEFAULT_VISUAL_POLICY)
    return merged


def evaluate_visible_text(asset: dict[str, Any]) -> dict[str, Any]:
    """Gate renderer-owned text layers; this is not OCR or raster-image review."""
    if not isinstance(asset, dict):
        return {"ok": False, "failures": ["visual_text_asset_invalid"], "scanned_fields": 0}
    policy = _visual_policy()
    failures: list[str] = []
    scanned: list[tuple[str, str]] = []
    shots = asset.get("shots")
    if not isinstance(shots, list) or not shots:
        failures.append("visual_text_gate_requires_renderable_shots")
        shots = []

    title_card_only = asset.get("title_card_only") is True
    show_captions = asset.get("show_captions") is not False
    if title_card_only:
        title_card = asset.get("title_card") or asset.get("title")
        if isinstance(title_card, str) and title_card.strip():
            scanned.append(("title_card", title_card))
    for index, shot in enumerate(shots):
        if not isinstance(shot, dict):
            failures.append(f"visual_text_shot_{index}_invalid")
            continue
        if not title_card_only:
            for field in ("on_screen", "text_overlay", "overlay_text", "subtitle"):
                value = shot.get(field)
                if isinstance(value, str) and value.strip():
                    scanned.append((f"shots[{index}].{field}", value))
        if show_captions:
            # Both are included because the renderer uses narration-first
            # word captions when available and caption text in its fallback.
            for field in ("narration", "caption"):
                value = shot.get(field)
                if isinstance(value, str) and value.strip():
                    scanned.append((f"shots[{index}].{field}", value))
        for field in ("watermark", "watermark_text", "logo_text"):
            value = shot.get(field)
            if isinstance(value, str) and value.strip():
                if value.strip().casefold() != str(policy["channel_brand"]).strip().casefold():
                    failures.append(f"unapproved_visual_branding:shots[{index}].{field}")
                scanned.append((f"shots[{index}].{field}", value))

    for field in ("watermark", "watermark_text", "logo_text"):
        value = asset.get(field)
        if isinstance(value, str) and value.strip():
            if value.strip().casefold() != str(policy["channel_brand"]).strip().casefold():
                failures.append(f"unapproved_visual_branding:{field}")
            scanned.append((field, value))
    studio_brand = asset.get("studio_brand")
    if studio_brand is not None and (
        not isinstance(studio_brand, str)
        or studio_brand.strip().casefold() != str(policy["channel_brand"]).strip().casefold()
    ):
        failures.append("unapproved_visual_branding:studio_brand")

    if policy.get("forbid_ai_disclosure_in_rendered_text") is True:
        for field, value in scanned:
            if VISUAL_AI_TEXT_RE.search(value):
                failures.append(f"on_screen_ai_text:{field}")

    return {
        "ok": not failures,
        "failures": failures,
        "scanned_fields": len(scanned),
        "disclosure_surfaces": policy["allowed_disclosure_surfaces"],
        "raster_ocr_claimed": policy.get("raster_ocr_claimed") is True,
        "scope": "renderer-owned text layers only; generated raster images are not OCR-verified",
        "authorizes_publish": False,
    }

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
    visual_gate = evaluate_visible_text(asset)
    failures.extend(visual_gate.get("failures", []))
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

    # Disclosure is mandatory in the post caption/description metadata only.
    # evaluate_visible_text independently rejects that disclosure in renderer-owned
    # text layers; a metadata flag cannot excuse an on-screen disclosure.
    disclosed = bool(asset.get("disclosed_as_ai") is True)
    disclosure_texts: list[str] = []
    allowed_surfaces = set(_visual_policy().get("allowed_disclosure_surfaces", [])) & {"caption", "description", "metadata"}
    for surface in allowed_surfaces:
        value = asset.get(surface)
        if isinstance(value, str):
            disclosure_texts.append(value)
        elif isinstance(value, dict):
            disclosure_texts.extend(str(v) for v in value.values() if isinstance(v, str))
    marker_present = any(AI_DISCLOSURE_RE.search(text) for text in disclosure_texts)
    if not disclosed or not marker_present:
        failures.append("missing explicit AI/animated disclosure in caption, description or metadata")

    if asset.get("source_channel") is not None:
        failures.append("Instagram source policy allows original Instagram assets only; cross-channel reuse is blocked")

    if "caption_seo" in asset:
        seo_report = validate_caption_seo_package(
            asset.get("caption_seo"),
            expected_channel="Instagram",
            expected_caption=caption if isinstance(caption, str) else None,
        )
        failures.extend(f"caption_seo: {failure}" for failure in seo_report["failures"])

    return {"ok": not failures, "failures": failures, "visual_text_gate": visual_gate}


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
