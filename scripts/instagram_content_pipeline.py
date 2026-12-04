#!/usr/bin/env python3
"""Instagram content pipeline — turns the already-decided persona strategy
into a concrete draft post, then self-checks it with Instagram's own quality
gate before writing anything down.

This does not invent caption writing quality: the caption is a structural
placeholder, explicitly labeled as such. What is real here is that the
disclosure requirement from `config/instagram-persona-strategy.json` is
mechanically enforced in the generated caption text, not just set as a flag,
and that every draft is immediately self-audited by
`scripts/instagram_quality_gate.py` rather than presented as ready.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PERSONA_STRATEGY_REL = Path("config/instagram-persona-strategy.json")
DRAFTS_DIR_REL = Path("instagram/production/drafts")
DEFAULT_SLOT_ID = "IG-DRAFT-001"

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.instagram_quality_gate import evaluate_asset
except ModuleNotFoundError:
    from instagram_quality_gate import evaluate_asset


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def build_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    persona = _load_json(root / PERSONA_STRATEGY_REL)
    if persona is None:
        # No persona strategy decided yet: this engine refuses to invent one
        # on the spot, it only executes an existing autonomous decision.
        return None

    disclosed = bool(persona.get("disclosed_as_ai") is True)
    caption = (
        "Inside Khattri Visual Desk \u2014 an original AI-animated visual story "
        "crafted independently by our studio using disclosed AI tools. Fresh drops daily."
        if disclosed else
        "New original visual story from Khattri Visual Desk."
    )
    asset = {
        "slot_id": slot_id,
        "generated_by": "instagram_content_pipeline_v1",
        "draft_placeholder": True,
        "caption": caption,
        "disclosed_as_ai": disclosed,
    }
    qc = evaluate_asset(asset)
    return {"asset": asset, "qc": qc}


def run(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> int:
    decision = build_draft(root, slot_id)
    if decision is None:
        print(json.dumps({"ok": False, "failures": ["no Instagram persona strategy decided yet"]}))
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
