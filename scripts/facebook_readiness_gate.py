#!/usr/bin/env python3
"""Facebook readiness gate — independent, evidence-only score out of 100.

Facebook has only a placeholder time slot today (see
docs/MULTI-CHANNEL-VOICE-CONTENT-ALIGNMENT.md section 4). This gate checks for
concrete artifacts a real autonomous Facebook pipeline would need, on disk,
with a minimal valid shape. Every milestone is 0 until that artifact actually
exists — nothing here is hand-set or estimated.

This is Facebook's own gate: its milestones (cross-posting from CH2
sources, its own page strategy) are specific to Facebook's own needs, not a
copy of CH1/CH2/CH3/Instagram's checks, even though the overall earned/possible
shape matches the repo's existing evidence-scoped scoring convention.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "Facebook"

MILESTONES: tuple[tuple[str, int, str, tuple[str, ...], str], ...] = (
    (
        "page_strategy_decided",
        20,
        "config/facebook-content-strategy.json",
        ("strategy_type", "source_channels", "decided_by", "decided_at"),
        "System has autonomously decided the Facebook page strategy (own content "
        "vs. cross-posted CH2 clips, posting cadence).",
    ),
    (
        "content_pipeline_engine",
        20,
        "scripts/facebook_content_pipeline.py",
        (),
        "A script exists that turns the decided strategy into draft Facebook posts.",
    ),
    (
        "crosspost_integration_engine",
        20,
        "scripts/facebook_crosspost_engine.py",
        (),
        "A script exists that can safely reuse rights-cleared CH2 assets for Facebook.",
    ),
    (
        "quality_gate",
        20,
        "scripts/facebook_quality_gate.py",
        (),
        "An automated QC gate exists to reject low-quality/desi-cheap output before it is ever shown.",
    ),
    (
        "first_post_ready",
        20,
        "facebook/production/first-post-manifest.json",
        ("post_id", "produced_by", "qc_state"),
        "At least one real draft post has been produced end-to-end through the pipeline above.",
    ),
)


def _json_milestone_met(path: Path, required_keys: tuple[str, ...]) -> bool:
    if not path.is_file():
        return False
    if not required_keys:
        return True
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(doc, dict) and all(key in doc for key in required_keys)


def _script_milestone_met(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    score_lines = []
    earned_total = 0
    possible_total = 0
    for milestone_id, points, rel_path, required_keys, description in MILESTONES:
        path = root / rel_path
        met = (
            _json_milestone_met(path, required_keys)
            if rel_path.endswith(".json")
            else _script_milestone_met(path)
        )
        earned = points if met else 0
        earned_total += earned
        possible_total += points
        score_lines.append(
            {
                "name": f"{CHANNEL} {milestone_id}",
                "earned": earned,
                "possible": points,
                "passed": met,
                "evidence_path": rel_path,
                "description": description,
            }
        )
    state = "NOT_BUILT" if earned_total == 0 else (
        "GOD_TIER_100" if earned_total == possible_total else "IN_PROGRESS"
    )
    return {
        "schema": "CHANNEL_READINESS_GATE_V1",
        "channel": CHANNEL,
        "ok": earned_total == possible_total,
        "earned": earned_total,
        "possible": possible_total,
        "state": state,
        "score_lines": score_lines,
        "truth": (
            "Facebook has no content engine yet, only a placeholder time slot. "
            "This score only reflects artifacts that actually exist on disk; "
            "nothing here is estimated."
        ),
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
