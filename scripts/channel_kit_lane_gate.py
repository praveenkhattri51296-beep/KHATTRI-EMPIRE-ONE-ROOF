#!/usr/bin/env python3
"""Read-only lane gate for one non-CH1 channel kit (Facebook, CH2, CH3, Instagram).

Wraps ``channel_kit_operations_gate.evaluate`` and prints one fixed JSON row. It
never publishes, never calls a platform API and never mutates an account. The
state mapping mirrors the non-CH1 control-plane workflow so both report the
same blocker classes.

Usage: python3 scripts/channel_kit_lane_gate.py --channel Facebook
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.channel_kit_operations_gate import evaluate  # noqa: E402

SCHEMA = "CHANNEL_KIT_LANE_GATE_V1"
SOURCE_TERMS = ("source-release", "blocked upstream", "ch2 review", "rights gate")


def classify(row: dict) -> tuple[str, int]:
    """Return (state, blocker_count) using the same classes as the workflow."""
    issues = (
        list(row.get("kit_issues", []))
        + list(row.get("implementation_gaps", []))
        + list(row.get("operational_blockers", []))
    )
    text = " ".join(str(item).casefold() for item in issues)
    if any(term in text for term in SOURCE_TERMS):
        state = "BLOCKED_UPSTREAM_SOURCE"
    elif any(
        "publisher" not in str(item).casefold() and "24/7 runtime" not in str(item).casefold()
        for item in issues
    ):
        state = "BLOCKED_PRODUCTION_NOT_READY"
    else:
        state = "BLOCKED_NO_PUBLISHER"
    return state, len(issues)


def run(channel: str) -> dict:
    report = evaluate(ROOT, channel=channel)
    rows = [row for row in report.get("channels", []) if row.get("channel") == channel]
    if not rows:
        return {
            "schema": SCHEMA,
            "channel": channel,
            "ok": False,
            "state": "CHANNEL_NOT_IN_REGISTRY",
            "blocker_count": 0,
            "publishing_performed": False,
        }
    state, blockers = classify(rows[0])
    return {
        "schema": SCHEMA,
        "channel": channel,
        "ok": False,  # a lane is never "ok" to publish while blockers remain
        "state": state,
        "blocker_count": blockers,
        "preparation_state": rows[0].get("preparation_state"),
        "activation_state": rows[0].get("activation_state"),
        "publishing_performed": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True, choices=("CH2", "Facebook", "CH3", "Instagram"))
    args = parser.parse_args(argv)
    print(json.dumps(run(args.channel), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
