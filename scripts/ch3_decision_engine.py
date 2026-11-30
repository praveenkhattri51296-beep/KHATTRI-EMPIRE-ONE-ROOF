#!/usr/bin/env python3
"""CH3 decision engine — turns the already-decided content direction into a
concrete next-draft decision, then self-checks it with CH3's own quality
gate before writing anything down.

This does not invent creative writing quality: the shot list is a structural
placeholder scaffold, explicitly labeled as such. What is real here is the
decision logic — which voices are actually usable (checked against the real
`voice-casting-lock.json`, not assumed), whether source rights are actually
cleared (checked against CH2's real `review-status.json`, not assumed), and
the fact that every draft this engine writes is immediately self-audited by
`scripts/ch3_quality_gate.py` rather than being presented as ready.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTENT_DIRECTION_REL = Path("config/ch3-content-direction.json")
CH2_REVIEW_STATUS_REL = Path("toonbaazi/production/episodes/tb-s01e01/review-status.json")
VOICE_LOCK_REL = Path("toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json")
DRAFTS_DIR_REL = Path("ch3/production/drafts")
DEFAULT_SLOT_ID = "CH3-DRAFT-001"
DRAFT_SHOT_TEMPLATE = (
    "cold open hook", "setup", "escalation 1", "escalation 2",
    "escalation 3", "turn", "payoff", "button/CTA",
)

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.ch3_quality_gate import evaluate_asset
except ModuleNotFoundError:
    from ch3_quality_gate import evaluate_asset


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _locked_voice_roles(voice_lock: dict[str, Any] | None) -> list[str]:
    cast = (voice_lock or {}).get("cast")
    if not isinstance(cast, dict):
        return []
    return sorted(
        role for role, info in cast.items()
        if isinstance(info, dict) and info.get("identity_state") == "OWNER_CONFIRMED_LOCKED"
    )


def _ch2_asset_rights_cleared(review_status: dict[str, Any] | None) -> bool:
    checks = (review_status or {}).get("checks")
    return isinstance(checks, dict) and checks.get("asset_rights") == "pass"


def decide_next_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    direction = _load_json(root / CONTENT_DIRECTION_REL)
    if direction is None:
        # No content direction decided yet: this engine refuses to invent
        # one on the spot, it only executes an existing autonomous decision.
        return None

    review_status = _load_json(root / CH2_REVIEW_STATUS_REL)
    voice_lock = _load_json(root / VOICE_LOCK_REL)
    locked_roles = _locked_voice_roles(voice_lock)
    rights_cleared = _ch2_asset_rights_cleared(review_status)

    niche = direction.get("niche", "Toonbaazi Shorts")
    style = direction.get("style", "fast-cut")
    asset = {
        "slot_id": slot_id,
        "generated_by": "ch3_decision_engine_v1",
        "draft_placeholder": True,
        "hook": f"You won't believe what happens next in this {niche} short",
        "logline": f"A {style} CH3 short built from the Toonbaazi IP, structured as a cold-open-to-payoff arc.",
        "shots": [{"shot_id": i + 1, "beat": beat} for i, beat in enumerate(DRAFT_SHOT_TEMPLATE)],
        "voice_roles": locked_roles,
        "rights_cleared": rights_cleared,
    }
    qc = evaluate_asset(asset, voice_lock)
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
