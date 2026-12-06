#!/usr/bin/env python3
"""CH3 decision engine — turns the already-decided content direction into a
concrete next-draft decision, then self-checks it with CH3's own quality
gate before writing anything down.

This does not invent creative writing quality: the shot list is a structural
placeholder scaffold, explicitly labeled as such. What is real here is the
decision logic — whether CH3's own voice identity is actually a real
selection (checked against the real `ch3-voice-identity.json`, not assumed),
whether CH3's own assets are actually rights-cleared (checked against the
real `ch3-asset-rights-ledger.json`, not assumed), and the fact that every
draft this engine writes is immediately self-audited by
`scripts/ch3_quality_gate.py` rather than being presented as ready.

CH3 is a standalone disclosed-AI research desk (see
config/ch3-content-direction.json) — it no longer reads CH2's
review-status.json or voice-casting-lock.json at all.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTENT_DIRECTION_REL = Path("config/ch3-content-direction.json")
VOICE_IDENTITY_REL = Path("config/ch3-voice-identity.json")
RIGHTS_LEDGER_REL = Path("config/ch3-asset-rights-ledger.json")
DRAFTS_DIR_REL = Path("ch3/production/drafts")
DEFAULT_SLOT_ID = "CH3-DRAFT-001"
DRAFT_SHOT_TEMPLATE = (
    "cold open hook", "trend origin", "data point 1", "data point 2",
    "counter-take", "verdict", "what happens next", "button/CTA",
)

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.ch3_quality_gate import ALLOWED_VOICE_IDENTITY_STATES, evaluate_asset, rights_ledger_cleared
    from scripts.viral_caption_seo_framework import build_caption_seo
except ModuleNotFoundError:
    from ch3_quality_gate import ALLOWED_VOICE_IDENTITY_STATES, evaluate_asset, rights_ledger_cleared
    from viral_caption_seo_framework import build_caption_seo


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _ch3_voice_role(voice_identity: dict[str, Any] | None) -> list[str]:
    if not isinstance(voice_identity, dict):
        return []
    host_name = voice_identity.get("host_name")
    voice_id = voice_identity.get("voice_id")
    state = voice_identity.get("identity_state")
    if (
        isinstance(host_name, str) and host_name.strip()
        and isinstance(voice_id, str) and voice_id.strip()
        and state in ALLOWED_VOICE_IDENTITY_STATES
    ):
        return [host_name]
    return []


def _rights_cleared_from_ledger(ledger: dict[str, Any] | None) -> bool:
    return rights_ledger_cleared(ledger)


def decide_next_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    direction = _load_json(root / CONTENT_DIRECTION_REL)
    if direction is None:
        # No content direction decided yet: this engine refuses to invent
        # one on the spot, it only executes an existing autonomous decision.
        return None

    voice_identity = _load_json(root / VOICE_IDENTITY_REL)
    rights_ledger = _load_json(root / RIGHTS_LEDGER_REL)
    voice_roles = _ch3_voice_role(voice_identity)
    rights_cleared = _rights_cleared_from_ledger(rights_ledger)
    disclosed_as_ai = bool(direction.get("disclosed_as_ai") is True)

    style = direction.get("style", "fast-cut")
    hook = "Before you call a signal a trend, what source would you check first?"
    logline = (
        f"AI-assisted CH3 Research Desk draft using a {style} format; "
        "topic-specific source evidence and factual accuracy are not yet verified."
    )
    caption_seo = build_caption_seo(
        "CH3",
        hook=hook,
        body=logline,
        source_channel="CH3",
    )
    asset = {
        "slot_id": slot_id,
        "generated_by": "ch3_decision_engine_v3_caption_seo",
        "draft_placeholder": True,
        "hook": hook,
        "logline": logline,
        "caption": caption_seo["caption"],
        "caption_seo": caption_seo,
        "cta": caption_seo["cta"],
        "shots": [{"shot_id": i + 1, "beat": beat} for i, beat in enumerate(DRAFT_SHOT_TEMPLATE)],
        "voice_roles": voice_roles,
        "rights_cleared": rights_cleared,
        "disclosed_as_ai": disclosed_as_ai,
    }
    qc = evaluate_asset(asset, voice_identity, root=root, rights_ledger=rights_ledger)
    return {"asset": asset, "qc": qc}


def run(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> int:
    decision = decide_next_draft(root, slot_id)
    if decision is None:
        print(json.dumps({"ok": False, "failures": ["no CH3 content direction decided yet"]}))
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
