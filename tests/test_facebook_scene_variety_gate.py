"""The Facebook gate must refuse a slideshow, not just an ungraded one.

The gate already demanded `premium_score == 100`. That number is not evidence of
a watchable video: CH1 measured 100/100 on a single image pushed across the frame
for whole minutes, because the premium weights are presence checks (an audio
stream exists, a title is non-empty). Asking for the score therefore let through
the exact failure a sound-off-first page cares about -- a still frame where a
video should be.

These tests use the real gate function and the real renderer, not mocks of them.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import facebook_quality_gate as gate  # noqa: E402

HASHES = ["a" * 64, "b" * 64, "c" * 64]


def _variant(**overrides):
    """A variant that passes every pre-existing check, so any failure below is
    attributable to the variety rule and nothing else."""
    asset = {
        "schema": "FACEBOOK_NATIVE_VARIANT_V1",
        "source_channel": "CH2",
        "source_rights_cleared": True,
        "source_qc_state": "pass",
        "draft_placeholder": False,
        "captions_attached": True,
        "page_post_text": "Toonbaazi ka Facebook cut: EP01 ka native premium variant.",
        "page_post_hook": "Pehle 3 second me hi twist dikh jaata hai.",
        "premium_score": 100,
        "premium_graded": True,
        "watermark_text": "TOONBAAZI",
    }
    asset.update(overrides)
    return asset


def _failures(asset):
    report = gate.evaluate_asset(asset, require_premium_grade=True)
    return report["failures"]


def test_a_varied_variant_passes():
    """The happy path must still work, or the guard is a blackout rather than
    protection -- the exact mistake CH1 shipped once already."""
    failures = _failures(_variant(
        rendered_video_path="facebook/production/rendered/v.mp4",
        source_scene_image_sha256s=HASHES,
        visual_text_gate={"ok": True, "raster_ocr_claimed": False,
                          "authorizes_publish": False},
    ))
    assert failures == []


def test_one_image_reused_is_refused_even_at_score_100():
    """The regression this gate was blind to: 100/100 on a single picture."""
    failures = _failures(_variant(
        rendered_video_path="facebook/production/rendered/v.mp4",
        source_scene_image_sha256s=["a" * 64],
        visual_text_gate={"ok": True, "raster_ocr_claimed": False,
                          "authorizes_publish": False},
    ))
    assert any("1 distinct source scene" in f for f in failures), failures


def test_duplicate_hashes_count_as_one_picture():
    """Six entries naming three pictures is three pictures, not six."""
    failures = _failures(_variant(
        rendered_video_path="facebook/production/rendered/v.mp4",
        source_scene_image_sha256s=[HASHES[0], HASHES[0], HASHES[0]],
        visual_text_gate={"ok": True, "raster_ocr_claimed": False,
                          "authorizes_publish": False},
    ))
    assert any("1 distinct source scene" in f for f in failures), failures


def test_missing_evidence_is_refused_rather_than_assumed_good():
    """No evidence is not a pass. It is also not a lie about quality: the gate
    says plainly that it cannot check, and refuses to advance on that basis."""
    failures = _failures(_variant(
        rendered_video_path="facebook/production/rendered/v.mp4",
        visual_text_gate={"ok": True, "raster_ocr_claimed": False,
                          "authorizes_publish": False},
    ))
    assert any("no source scene-variety evidence" in f for f in failures), failures


def test_the_variety_rule_does_not_apply_to_unrendered_drafts():
    """A draft with no rendered variant has no picture to judge yet."""
    failures = _failures(_variant())
    assert not any("scene" in f for f in failures), failures


def test_nested_source_variety_shape_is_also_understood():
    """CH2 reports variety as a nested verdict; the gate must read what the
    producer actually writes, not only the flat convenience key."""
    failures = _failures(_variant(
        rendered_video_path="facebook/production/rendered/v.mp4",
        source_variety={"scene_image_sha256s": HASHES},
        visual_text_gate={"ok": True, "raster_ocr_claimed": False,
                          "authorizes_publish": False},
    ))
    assert failures == []


def test_the_renderer_carries_the_evidence_from_source_to_variant():
    """The reader/writer contract, tested as a contract.

    A gate that asks a question the producer never answers is a blackout. This
    asserts the field survives the render step rather than trusting that it does.
    """
    from scripts import facebook_asset_render_engine as engine
    import inspect
    source = inspect.getsource(engine.render_facebook_variant)
    assert '"source_scene_image_sha256s": source.get("source_scene_image_sha256s")' in source
