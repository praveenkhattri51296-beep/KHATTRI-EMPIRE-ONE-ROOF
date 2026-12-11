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
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_SOURCE_CHANNELS = ("CH2",)
VISUAL_AI_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:A\.?\s*I\.?|ARTIFICIAL\s+INTELLIGENCE|C\.?G\.?I\.?)"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)
AI_DISCLOSURE_MARKER_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:A\.?\s*I\.?|ARTIFICIAL\s+INTELLIGENCE)"
    r"[\s-]{0,4}(?:generated|assisted|created|disclos(?:ed|ure)?)(?![A-Za-z0-9])|"
    r"(?<![A-Za-z0-9])(?:generated|assisted|created|disclos(?:ed|ure)?)"
    r"[\s-]{0,4}(?:A\.?\s*I\.?|ARTIFICIAL\s+INTELLIGENCE)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
EXPECTED_VISUAL_POLICY = {
    "allowed_disclosure_surfaces": ["caption", "description", "metadata"],
    "forbid_ai_disclosure_in_rendered_text": True,
    "watermark_policy": "CHANNEL_BRANDING_ONLY",
    "channel_brand": "TOONBAAZI",
    "premium_cinematic_style": True,
    "prohibited_visual_elements": [
        "desi motifs", "rangoli", "diya", "bindi", "henna", "mehndi", "mandala", "saffron decorative elements",
    ],
    "raster_ocr_claimed": False,
}

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.content_safety_checks import fearbait_terms
    from scripts.viral_caption_seo_framework import validate_caption_seo_package
except ModuleNotFoundError:
    from content_safety_checks import fearbait_terms
    from viral_caption_seo_framework import validate_caption_seo_package


def _visual_policy() -> dict[str, Any] | None:
    try:
        document = json.loads((ROOT / "config" / "facebook-content-strategy.json").read_text(encoding="utf-8"))
        policy = document.get("visual_disclosure_policy") if isinstance(document, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(policy, dict):
        return None
    if any(policy.get(key) != value for key, value in EXPECTED_VISUAL_POLICY.items()):
        return None
    negative_prompt = policy.get("visual_prompt_negative")
    if not isinstance(negative_prompt, str) or "no desi" not in negative_prompt.casefold():
        return None
    return policy


def _iter_text(value: Any, path: tuple[str, ...] = (), seen: set[int] | None = None, depth: int = 0):
    """Yield bounded text leaves from JSON-like values without looping on cycles."""
    if depth > 32:
        return
    if isinstance(value, str):
        yield path, value
        return
    if seen is None:
        seen = set()
    if isinstance(value, (dict, list, tuple)):
        identity = id(value)
        if identity in seen:
            return
        seen.add(identity)
        if isinstance(value, dict):
            for key, child in value.items():
                yield from _iter_text(child, (*path, str(key)), seen, depth + 1)
        else:
            for index, child in enumerate(value):
                yield from _iter_text(child, (*path, str(index)), seen, depth + 1)


def _is_allowed_disclosure_path(path: tuple[str, ...], surfaces: set[str]) -> bool:
    if not path:
        return False
    if path[0] in surfaces or path[0] == "page_post_text":
        return True  # Facebook post copy is its caption/description surface.
    return path[0] == "caption_seo" and len(path) > 1 and path[1] in surfaces


def _disclosure_surface_failures(asset: dict[str, Any]) -> list[str]:
    """Reject AI-related text outside the configured copy/metadata surfaces."""
    policy = _visual_policy()
    if policy is None:
        return ["Facebook visual/disclosure policy is missing or invalid"]
    allowed = set(policy["allowed_disclosure_surfaces"])
    failures: list[str] = []
    for path, text in _iter_text(asset):
        if VISUAL_AI_TEXT_RE.search(text) and not _is_allowed_disclosure_path(path, allowed):
            rendered_path = ".".join(path) or "asset"
            failures.append(f"AI disclosure text is not allowed outside caption/description/metadata: {rendered_path}")
    return failures


def has_ai_disclosure_in_allowed_surfaces(*documents: Any) -> bool:
    """Return true only for an explicit AI disclosure in caption/description/metadata copy."""
    policy = _visual_policy()
    if policy is None:
        return False
    allowed = set(policy["allowed_disclosure_surfaces"])
    return any(
        AI_DISCLOSURE_MARKER_RE.search(text) and _is_allowed_disclosure_path(path, allowed)
        for document in documents
        for path, text in _iter_text(document)
    )


def evaluate_visible_text(asset: dict[str, Any], *, captions_srt_text: str | None = None) -> dict[str, Any]:
    """Gate declared renderer text and subtitle text; this is not raster OCR."""
    if not isinstance(asset, dict):
        return {
            "ok": False,
            "failures": ["visual_text_asset_invalid"],
            "scanned_fields": 0,
            "raster_ocr_claimed": False,
            "authorizes_publish": False,
        }
    policy = _visual_policy()
    failures: list[str] = []
    if policy is None:
        failures.append("Facebook visual/disclosure policy is missing or invalid")
        policy = EXPECTED_VISUAL_POLICY
    scanned: list[tuple[str, str]] = []
    visible_fields = (
        "on_screen_text", "rendered_text", "text_overlay", "overlay_text",
        "subtitle_text", "caption_overlay", "watermark", "watermark_text", "logo_text",
    )
    for field in visible_fields:
        value = asset.get(field)
        if isinstance(value, str) and value.strip():
            scanned.append((field, value))
        elif value is not None and not isinstance(value, str):
            failures.append(f"visual_text_field_invalid:{field}")
    shots = asset.get("shots")
    if shots is not None:
        if not isinstance(shots, list):
            failures.append("visual_text_shots_invalid")
        else:
            for index, shot in enumerate(shots):
                if not isinstance(shot, dict):
                    failures.append(f"visual_text_shot_{index}_invalid")
                    continue
                for field in ("on_screen", "text_overlay", "overlay_text", "subtitle", "caption", "narration", "watermark", "watermark_text", "logo_text"):
                    value = shot.get(field)
                    if isinstance(value, str) and value.strip():
                        scanned.append((f"shots[{index}].{field}", value))
                    elif value is not None and not isinstance(value, str):
                        failures.append(f"visual_text_field_invalid:shots[{index}].{field}")
    text_layers = asset.get("rendered_text_layers")
    if text_layers is not None:
        if not isinstance(text_layers, list):
            failures.append("rendered_text_layers_invalid")
        else:
            for index, layer in enumerate(text_layers):
                if isinstance(layer, str) and layer.strip():
                    scanned.append((f"rendered_text_layers[{index}]", layer))
                elif isinstance(layer, dict) and isinstance(layer.get("text"), str) and layer["text"].strip():
                    scanned.append((f"rendered_text_layers[{index}].text", layer["text"]))
                else:
                    failures.append(f"rendered_text_layer_{index}_invalid")
    if captions_srt_text is not None:
        if isinstance(captions_srt_text, str):
            if captions_srt_text.strip():
                scanned.append(("captions_srt", captions_srt_text))
            else:
                failures.append("captions_srt_text_empty")
        else:
            failures.append("captions_srt_text_invalid")
    if not scanned:
        failures.append("visual_text_gate_requires_renderer_owned_text_declaration")

    if policy.get("forbid_ai_disclosure_in_rendered_text") is True:
        for field, value in scanned:
            if VISUAL_AI_TEXT_RE.search(value):
                failures.append(f"on_screen_ai_text:{field}")

    brand = str(policy.get("channel_brand") or "").strip().casefold()
    for field in ("watermark", "watermark_text", "logo_text"):
        value = asset.get(field)
        if isinstance(value, str) and value.strip() and value.strip().casefold() != brand:
            failures.append(f"unapproved_visual_branding:{field}")
    studio_brand = asset.get("studio_brand")
    if studio_brand is not None and (
        not isinstance(studio_brand, str) or studio_brand.strip().casefold() != brand
    ):
        failures.append("unapproved_visual_branding:studio_brand")
    if isinstance(shots, list):
        for index, shot in enumerate(shots):
            if not isinstance(shot, dict):
                continue
            for field in ("watermark", "watermark_text", "logo_text"):
                value = shot.get(field)
                if isinstance(value, str) and value.strip() and value.strip().casefold() != brand:
                    failures.append(f"unapproved_visual_branding:shots[{index}].{field}")

    prohibited = [term.casefold() for term in policy.get("prohibited_visual_elements", [])]
    for field in ("visual_elements", "visual_motifs"):
        values = asset.get(field)
        if values is None:
            continue
        if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
            failures.append(f"visual_elements_invalid:{field}")
            continue
        for item in values:
            folded = item.casefold()
            if any(term in folded for term in prohibited):
                failures.append(f"prohibited_visual_element:{field}")

    return {
        "ok": not failures,
        "failures": failures,
        "scanned_fields": len(scanned),
        "disclosure_surfaces": list(policy["allowed_disclosure_surfaces"]),
        "watermark_policy": policy["watermark_policy"],
        "premium_cinematic_style_configured": policy.get("premium_cinematic_style") is True,
        "raster_ocr_claimed": policy.get("raster_ocr_claimed") is True,
        "scope": "declared renderer-owned text and subtitle layers only; rendered raster media is not OCR-verified",
        "authorizes_publish": False,
    }


def evaluate_asset(
    asset: dict[str, Any],
    *,
    captions_srt_text: str | None = None,
    require_premium_grade: bool = True,
) -> dict[str, Any]:
    failures: list[str] = []
    if not isinstance(asset, dict):
        return {"ok": False, "failures": ["asset is not an object"]}

    visual_gate = evaluate_visible_text(asset, captions_srt_text=captions_srt_text)
    failures.extend(visual_gate.get("failures", []))
    failures.extend(_disclosure_surface_failures(asset))
    if "rendered_video_path" in asset:
        stored_gate = asset.get("visual_text_gate")
        if (
            not isinstance(stored_gate, dict)
            or stored_gate.get("ok") is not True
            or stored_gate.get("raster_ocr_claimed") is not False
            or stored_gate.get("authorizes_publish") is not False
        ):
            failures.append("rendered variant is missing a valid non-publishing visual-text gate receipt")

    source_channel = asset.get("source_channel")
    if source_channel not in ALLOWED_SOURCE_CHANNELS:
        failures.append(f"source_channel must be one of {ALLOWED_SOURCE_CHANNELS}")
    if asset.get("source_rights_cleared") is not True:
        failures.append("source asset is not marked rights_cleared by its own channel")
    if asset.get("source_qc_state") != "pass":
        failures.append("source asset has not passed its own channel's QC")
    if asset.get("draft_placeholder") is not False:
        failures.append("asset must explicitly be a non-placeholder production variant")

    # A rendered variant must carry its source's scene-variety evidence.
    #
    # This gate already demanded `premium_score == 100`, and that number is not
    # evidence of a watchable video: CH1 measured 100/100 on a single image
    # pushed across the frame for whole minutes, because the premium weights are
    # presence checks (an audio stream exists, a title is non-empty). Asking for
    # the score therefore lets the exact failure Facebook cares about through.
    #
    # The source channel now measures its own variety from real pixels and
    # publishes the hashes. If a rendered variant arrives with that evidence, it
    # must show at least two distinct pictures; no evidence at all is not a pass
    # and not a failure either -- it cannot happen on a sound-off-first first
    # post, so it is refused here rather than silently trusted.
    if "rendered_video_path" in asset:
        hashes = asset.get("source_scene_image_sha256s")
        if hashes is None:
            hashes = (asset.get("source_variety") or {}).get("scene_image_sha256s") \
                if isinstance(asset.get("source_variety"), dict) else None
        if not isinstance(hashes, list) or not hashes:
            failures.append(
                "rendered variant carries no source scene-variety evidence, so its "
                "visual variety cannot be checked"
            )
        else:
            distinct = len({h for h in hashes if isinstance(h, str) and h})
            if distinct < 2:
                failures.append(
                    f"rendered variant shows {distinct} distinct source scene(s); "
                    "a sound-off first post needs at least 2"
                )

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
    if require_premium_grade is not False and (
        asset.get("premium_graded") is not True
        or type(asset.get("premium_score")) is not int
        or asset.get("premium_score") != 100
    ):
        failures.append("premium: artifact must have an exact 100/100 empire_premium_grade_gate result")

    if "caption_seo" in asset:
        seo_report = validate_caption_seo_package(
            asset.get("caption_seo"),
            expected_channel="Facebook",
        )
        failures.extend(f"caption_seo: {failure}" for failure in seo_report["failures"])

    return {"ok": not failures, "failures": failures, "visual_text_gate": visual_gate, "publish_authorized": False}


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
