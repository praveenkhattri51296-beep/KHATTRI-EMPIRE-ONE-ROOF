#!/usr/bin/env python3
"""Instagram readiness gate — independent, evidence-only score out of 100.

Instagram has no persona or content pipeline today (see
docs/MULTI-CHANNEL-VOICE-CONTENT-ALIGNMENT.md section 3). This gate checks for
concrete artifacts a real autonomous Instagram pipeline would need, on disk,
with a minimal valid shape. Every milestone is 0 until that artifact actually
exists — nothing here is hand-set or estimated.

This is Instagram's own gate: its milestones (persona, posting cadence,
disclosed-AI labeling) are specific to Instagram's own needs, not a copy of
CH1/CH2/CH3's checks, even though the overall earned/possible shape matches
the repo's existing evidence-scoped scoring convention.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "Instagram"

MILESTONES: tuple[tuple[str, int, str, tuple[str, ...], str], ...] = (
    (
        "persona_strategy_decided",
        20,
        "config/instagram-persona-strategy.json",
        ("persona_type", "disclosed_as_ai", "decided_by", "decided_at"),
        "System has autonomously decided the IG persona and disclosure stance "
        "(an undisclosed passing-as-human account was already ruled unsafe).",
    ),
    (
        "content_pipeline_engine",
        20,
        "scripts/instagram_content_pipeline.py",
        (),
        "A script exists that turns the decided persona/strategy into draft reels/posts.",
    ),
    (
        "posting_automation_engine",
        20,
        "scripts/instagram_posting_automation.py",
        (),
        "A script exists that can schedule/post on the owner's own always-on machine.",
    ),
    (
        "quality_gate",
        20,
        "scripts/instagram_quality_gate.py",
        (),
        "An automated QC gate exists to reject low-quality/desi-cheap output before it is ever shown.",
    ),
    (
        "first_post_ready",
        20,
        "instagram/production/first-post-manifest.json",
        ("post_id", "produced_by", "qc_state"),
        "At least one real draft post has been produced end-to-end through the pipeline above.",
    ),
)


def _declared_artifact_exists(root: Path, doc: dict) -> bool:
    """A manifest that names a rendered video must point at a real file.

    Without this, a manifest whose ``video_path`` was never rendered counts as
    proof of a produced post. That is exactly the kind of paper-only evidence
    this gate exists to refuse, so a declared path is checked on disk: it must
    exist, sit inside the repository, and carry real bytes.
    """
    declared = doc.get("video_path")
    if not isinstance(declared, str) or not declared.strip():
        return False
    candidate = (root / declared).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return False
    return candidate.is_file() and candidate.stat().st_size > 0


def _json_milestone_met(root: Path, path: Path, required_keys: tuple[str, ...]) -> bool:
    if not path.is_file():
        return False
    if not required_keys:
        return True
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(doc, dict) or not all(key in doc for key in required_keys):
        return False
    if "video_path" in doc:
        return _declared_artifact_exists(root, doc)
    return True


def _script_milestone_met(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    score_lines = []
    earned_total = 0
    possible_total = 0
    for milestone_id, points, rel_path, required_keys, description in MILESTONES:
        path = root / rel_path
        met = (
            _json_milestone_met(root, path, required_keys)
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
            "This score only reflects artifacts that actually exist on disk; nothing "
            "here is estimated."
            if state != "NOT_BUILT" else
            "Instagram has no persona/content engine yet. This score only reflects "
            "artifacts that actually exist on disk; nothing here is estimated."
        ),
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
