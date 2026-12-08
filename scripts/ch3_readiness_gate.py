#!/usr/bin/env python3
"""CH3 readiness gate — independent, evidence-only score out of 100.

This gate does not invent progress: it checks for the concrete artifacts a
real CH3 autonomous pipeline would need to produce, on disk, with a minimal
valid shape. Every milestone is 0 until that artifact actually exists.
Re-running this script after real work lands is what moves the score —
nothing here is hand-set.

This mirrors the evidence-scoped scoring convention used elsewhere in this
repo (see scripts/ultimate_status.py, toonbaazi/production/master-workboard.json)
but is CH3's own gate: its milestones are specific to what CH3 needs, not a
copy of CH1's or CH2's checks.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "CH3"

# (milestone id, points, evidence path relative to ROOT, required keys in that
# JSON file, human description)
MILESTONES: tuple[tuple[str, int, str, tuple[str, ...], str], ...] = (
    (
        "content_direction_decided",
        20,
        "config/ch3-content-direction.json",
        ("niche", "style", "decided_by", "decided_at"),
        "System has autonomously decided CH3's niche/style (owner is never asked).",
    ),
    (
        "trend_research_engine",
        20,
        "scripts/ch3_trend_research.py",
        (),
        "A script exists that gathers trend/topic signal for CH3 on its own.",
    ),
    (
        "decision_engine",
        20,
        "scripts/ch3_decision_engine.py",
        (),
        "A script exists that turns research into a concrete next-video decision.",
    ),
    (
        "quality_gate",
        20,
        "scripts/ch3_quality_gate.py",
        (),
        "An automated QC gate exists to reject low-quality/desi-cheap output before it is ever shown.",
    ),
    (
        "first_asset_produced",
        20,
        "ch3/production/first-asset-manifest.json",
        ("asset_id", "produced_by", "qc_state"),
        "At least one real draft asset has been produced end-to-end through the pipeline above.",
    ),
)


def _declared_artifact_exists(root: Path, doc: dict) -> bool:
    """A manifest that names a rendered video must point at a real file.

    Without this, a manifest whose ``video_path`` was never rendered counts as
    proof of a produced asset. That is exactly the kind of paper-only evidence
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
            "This score only reflects artifacts that actually exist on disk; "
            "nothing here is estimated."
            if state != "NOT_BUILT" else
            "CH3 has no research/decision engine yet. This score only reflects "
            "artifacts that actually exist on disk; nothing here is estimated."
        ),
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
