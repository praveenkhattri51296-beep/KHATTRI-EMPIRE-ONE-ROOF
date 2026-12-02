#!/usr/bin/env python3
"""Facebook's fail-closed native-presentation quality gate.

A CH2 source is not ready for Facebook just because it is rights-cleared.
The post must prove a real Facebook-native edit: vertical reframe, burned-in
captions and a Facebook branding overlay. The output hash must differ from the
source hash. A JSON placeholder or byte-for-byte copy is rejected.

This gate is only a content/manifest check. The posting queue additionally
re-hashes the rendered file on disk. No network publishing is implemented here.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_SOURCE_CHANNELS = ("CH2",)
PRESENTATION_PROFILE = "FACEBOOK_NATIVE_CUT_V1"
REQUIRED_EDITS = frozenset({
    "vertical_safe_reframe",
    "burned_in_native_captions",
    "facebook_branding_overlay",
})
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.ch1_launch_schedule_gate import fearbait_terms
except ModuleNotFoundError:
    from ch1_launch_schedule_gate import fearbait_terms


def _valid_sha(value: Any) -> bool:
    return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None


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
        failures.append("draft_placeholder must be explicitly false for a publishable Facebook variant")
    if asset.get("presentation_profile") != PRESENTATION_PROFILE:
        failures.append("missing Facebook-native presentation profile")
    if asset.get("presentation_differs_from_source") is not True:
        failures.append("Facebook presentation is not proven visibly distinct from its source")

    edits = asset.get("edits_applied")
    if (
        not isinstance(edits, list)
        or any(not isinstance(edit, str) for edit in edits)
        or not REQUIRED_EDITS.issubset(set(edits))
    ):
        failures.append("native edit must include reframe, burned-in captions and Facebook branding")

    # Hash and path metadata make this a concrete render receipt instead of a
    # draft's unchecked boolean claim. The posting gate independently hashes
    # the actual files before creating even a local queue item.
    for field in ("source_video_sha256", "rendered_video_sha256", "captions_srt_sha256"):
        if not _valid_sha(asset.get(field)):
            failures.append(f"{field} is missing or invalid")
    if _valid_sha(asset.get("source_video_sha256")) and _valid_sha(asset.get("rendered_video_sha256")):
        if asset["source_video_sha256"] == asset["rendered_video_sha256"]:
            failures.append("rendered Facebook video is byte-identical to the CH2 source")
    for field in ("source_video_path", "rendered_video_path", "captions_srt_path"):
        value = asset.get(field)
        if not isinstance(value, str) or not value.strip():
            failures.append(f"{field} is missing")

    # Facebook's own strategy is sound-off-first viewing: captions are a
    # rendering requirement, not a boolean the draft may invent.
    if asset.get("captions_attached") is not True:
        failures.append("no burned-in caption track attached for sound-off viewing")

    text = asset.get("page_post_text")
    if not isinstance(text, str) or not text.strip():
        failures.append("Facebook-specific page post text is missing")
    elif fearbait_terms(text):
        failures.append("page post text contains a banned fear/diagnosis-bait term")

    return {"ok": not failures, "failures": failures}


def main() -> int:
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "failures": ["usage: facebook_quality_gate.py <variant-manifest.json>"]}))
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
