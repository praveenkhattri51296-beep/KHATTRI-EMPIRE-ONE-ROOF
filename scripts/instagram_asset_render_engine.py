#!/usr/bin/env python3
"""Instagram's real, end-to-end asset render engine: draft -> playable MP4.

This is the first real "render" step in Instagram's pipeline -- earlier work
only produced a JSON caption draft (scripts/instagram_content_pipeline.py);
nothing actually rendered pixels. This module:

1. Re-runs Instagram's own quality gate (`instagram_quality_gate.evaluate_asset`)
   on the draft first. Unlike CH3/Facebook, Instagram's content here is
   original (not cross-posted from CH2), so it has no CH2 rights-clearance
   dependency -- see docs/MULTI-CHANNEL-VOICE-CONTENT-ALIGNMENT.md section 11.
   If QC fails for any other reason (missing disclosure, banned term, caption
   too long), this module refuses to render or write a manifest at all. It
   never writes `instagram/production/first-post-manifest.json` for a draft
   that has not actually passed QC -- faking that file is exactly the "fake
   readiness" the owner forbade.
2. If (and only if) QC passes, it renders a real vertical MP4 by reusing
   `scripts/ch3_asset_render_engine.py`'s already-tested `render_shots_video`
   (CPU-only Pillow frames + imageio-ffmpeg, no GPU, no paid API key, no
   network call). The frame-render contract (shots -> captioned vertical MP4)
   is channel-agnostic; only the draft shape and quality gate differ per
   channel, so this module adapts Instagram's single-caption draft into a
   one-shot list instead of re-implementing a second renderer.

CPU-only, no GPU, no paid API key, no network call anywhere in this file.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "Instagram"
SECONDS_PER_POST = 6.0

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))


def _load_sibling(name: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def produce_first_post(
    draft_path: Path,
    *,
    root: Path = ROOT,
    seconds_per_post: float = SECONDS_PER_POST,
) -> dict[str, Any]:
    """Load an Instagram draft, re-check QC, render only if QC passes, and
    only then write instagram/production/first-post-manifest.json -- the
    exact artifact scripts/instagram_readiness_gate.py's first_post_ready
    milestone checks.
    """
    draft_path = Path(draft_path)
    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": f"unreadable_draft:{type(exc).__name__}"}

    quality_gate = _load_sibling("instagram_quality_gate.py")
    qc = quality_gate.evaluate_asset(draft)
    if not qc.get("ok"):
        return {
            "ok": False,
            "reason": "qc_failed",
            "qc_failures": qc.get("failures", []),
            "manifest_written": False,
        }

    render_engine = _load_sibling("ch3_asset_render_engine.py")
    slot_id = draft.get("slot_id", "IG-ASSET")
    shot_draft = {
        "slot_id": slot_id,
        "shots": [{"shot_id": 1, "beat": "post", "caption": draft.get("caption", "")}],
    }
    out_video = root / "instagram" / "production" / "rendered" / f"{slot_id}.mp4"
    render = render_engine.render_shots_video(shot_draft, out_video, seconds_per_shot=seconds_per_post)
    if not render.get("ok"):
        return {"ok": False, "reason": "render_failed", "render_error": render, "manifest_written": False}

    rendered_path = Path(render["video_path"])
    manifest = {
        "schema": "INSTAGRAM_FIRST_POST_MANIFEST_V1",
        "post_id": slot_id,
        "produced_by": "instagram_asset_render_engine_v1",
        "qc_state": "pass",
        "qc_failures": [],
        # Relative to root, like source_draft below -- an absolute path would
        # be a different string on every machine/checkout and break portability.
        "video_path": str(rendered_path.relative_to(root)) if rendered_path.is_absolute() else str(rendered_path),
        "duration_seconds": render["duration_seconds"],
        "disclosed_as_ai": draft.get("disclosed_as_ai"),
        "caption": draft.get("caption"),
        "source_draft": str(draft_path.relative_to(root)) if draft_path.is_absolute() else str(draft_path),
    }
    manifest_path = root / "instagram" / "production" / "first-post-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return {"ok": True, "manifest_written": True, "manifest_path": str(manifest_path), "render": render}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        draft_path = ROOT / "instagram" / "production" / "drafts" / "IG-DRAFT-001.json"
    else:
        draft_path = Path(argv[0])
    result = produce_first_post(draft_path)
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
