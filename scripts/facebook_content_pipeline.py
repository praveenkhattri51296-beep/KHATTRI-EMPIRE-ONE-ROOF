#!/usr/bin/env python3
"""Facebook editorial-draft step, separate from the final video variant.

A draft is not a post and is never marked publishable. CH2 source clearance
comes only from facebook_crosspost_engine's exact release and rights checks;
if that gate is empty, the draft records the source as pending. A final
Facebook-native video must still be rendered and pass facebook_quality_gate.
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
sys.path.insert(0, str(ROOT))
from scripts import facebook_crosspost_engine  # noqa: E402
from scripts.facebook_quality_gate import evaluate_asset  # noqa: E402


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def build_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    strategy = _load_json(root / STRATEGY_REL)
    if strategy is None or strategy.get("source_channels") != ["CH2"]:
        return None
    eligible_sources = facebook_crosspost_engine.eligible_source_assets(root)
    source = eligible_sources[0] if eligible_sources else None
    native_presentation = strategy.get("native_presentation")
    if not isinstance(native_presentation, dict):
        native_presentation = {}
    post_text = (
        source.get("facebook_post_text") if source else
        "Facebook editorial draft waiting for CH2's verified source-release receipt."
    )
    asset: dict[str, Any] = {
        "slot_id": slot_id,
        "generated_by": "facebook_content_pipeline_v2",
        "draft_placeholder": True,
        "source_channel": "CH2",
        "source_rights_cleared": source is not None,
        "source_qc_state": "pass" if source is not None else "pending",
        "source_release_path": source.get("source_release_path") if source else None,
        "source_video_path": source.get("source_video_path") if source else None,
        "source_video_sha256": source.get("source_video_sha256") if source else None,
        "captions_srt_path": source.get("captions_srt_path") if source else None,
        "captions_srt_sha256": source.get("captions_srt_sha256") if source else None,
        "captions_attached": False,
        "presentation_profile": native_presentation.get("profile_id"),
        "presentation_differs_from_source": False,
        "edits_applied": [],
        "page_post_text": post_text,
        "state": "EDITORIAL_DRAFT_NOT_A_RENDERED_OR_PUBLISHABLE_POST",
    }
    qc = evaluate_asset(asset)
    return {"asset": asset, "qc": qc}


def run(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> int:
    decision = build_draft(root, slot_id)
    if decision is None:
        print(json.dumps({"ok": False, "failures": ["Facebook strategy missing or source allowlist is not exactly CH2"]}))
        return 1
    out_dir = root / DRAFTS_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slot_id}.json"
    out_path.write_text(json.dumps(decision["asset"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "draft_path": str(out_path.relative_to(root)),
        "draft_only": True,
        "qc": decision["qc"],
    }, indent=2, ensure_ascii=False))
    # This editorial scaffold is expected to fail the final-variant gate;
    # only facebook_asset_render_engine may create the final pass manifest.
    return 0 if decision["qc"]["ok"] else 1


def main() -> int:
    slot_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SLOT_ID
    return run(ROOT, slot_id)


if __name__ == "__main__":
    sys.exit(main())
