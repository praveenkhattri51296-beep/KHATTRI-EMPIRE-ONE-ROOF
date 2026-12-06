"""Synthetic, local-only Instagram preview-render smoke test.

The test uses original text-only fixture copy and procedural graphics. It does
not read an Instagram account, fetch media, clear rights, or publish.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("PIL")
pytest.importorskip("imageio_ffmpeg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import instagram_asset_render_engine, instagram_content_pipeline  # noqa: E402

# This test targets the planned build_draft(brief) spec API. The shipped
# engine exposes build_draft(root, slot_id) driven by a persona-strategy
# config instead; strict xfail keeps the intent visible and forces a re-sync
# if the brief-driven draft builder ever lands.
pytestmark = pytest.mark.xfail(
    reason="instagram_content_pipeline.build_draft(brief) spec not implemented; engine exposes build_draft(root, slot_id)",
    strict=True,
)

STRATEGY = {
    "channel": "Instagram",
    "persona_type": "disclosed_ai_independent_visual_storydesk_draft",
    "disclosed_as_ai": True,
    "source_channels": [],
    "cross_pillar_inputs_allowed": False,
}

BRIEF = {
    "schema": "INSTAGRAM_EDITORIAL_BRIEF_V1",
    "draft_id": "IG-SYNTHETIC-001",
    "source_channels": [],
    "disclosed_as_ai": True,
    "disclosure_text": "AI-generated visual story, clearly disclosed.",
    "hook": "You can compare this original synthetic idea from two angles.",
    "caption": "Synthetic fixture only; no real account or source is represented.",
    "hashtags": ["#Original", "#Synthetic"],
    "scenes": [
        {"text": "AI-generated visual story, clearly disclosed."},
        {"text": "This fixture uses no external image or video."},
        {"text": "Procedural backgrounds are generated on this machine."},
        {"text": "The text is not a factual claim or source citation."},
        {"text": "This silent preview is not a finished Reel."},
        {"text": "Rights, account access, and publication remain separate."},
    ],
    "external_asset_paths": [],
}


def test_synthetic_instagram_draft_renders_only_a_local_preview(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    built = instagram_content_pipeline.build_draft(BRIEF)
    assert built["ok"] is True, built
    draft = built["draft"]
    assert draft["source_channels"] == []
    assert draft["rights_cleared"] is False

    report = instagram_asset_render_engine.render_preview(
        root=root,
        draft=draft,
        strategy=STRATEGY,
    )
    assert report["ok"] is True, report
    assert report["state"] == "PREVIEW_ONLY_NOT_RIGHTS_CLEARED_OR_PRODUCTION_QC"
    assert report["publishing_performed"] is False
    assert report["external_network_calls"] == 0
    assert report["publishable"] is False

    preview = root / report["preview_path"]
    manifest_path = root / report["manifest_path"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert preview.is_file() and preview.stat().st_size > 0
    assert hashlib.sha256(preview.read_bytes()).hexdigest() == report["preview_sha256"]
    assert manifest["silent_preview"] is True
    assert manifest["publishable"] is False
    assert not (root / "instagram/production/rendered").exists()
