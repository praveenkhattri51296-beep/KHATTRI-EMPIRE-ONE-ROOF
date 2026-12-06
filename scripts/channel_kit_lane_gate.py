#!/usr/bin/env python3
"""Read-only lane gate for one non-CH1 channel kit (Facebook, CH2, CH3, Instagram).

Wraps ``channel_kit_operations_gate.evaluate`` and prints one fixed JSON row. It
never publishes, never calls a platform API and never mutates an account. Its
state mapping distinguishes missing publisher code from an unapproved binding.

Usage: python3 scripts/channel_kit_lane_gate.py --channel Facebook
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.channel_kit_operations_gate import evaluate  # noqa: E402

SCHEMA = "CHANNEL_KIT_LANE_GATE_V1"
SOURCE_TERMS = ("source-release", "blocked upstream", "ch2 review", "rights gate")
CHANNELS = ("CH2", "Facebook", "CH3", "Instagram")


def _issues(row: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    for key in ("kit_issues", "implementation_gaps", "operational_blockers"):
        value = row.get(key)
        if isinstance(value, list):
            issues.extend(str(item).casefold() for item in value)
    return issues


def classify(channel: str, row: dict[str, Any]) -> tuple[str, int]:
    """Return a fixed state and blocker count without claiming publisher absence.

    Content/source blockers take priority over activation blockers. When those
    gates are clear, publisher code absence, missing owner binding, and a
    missing always-on heartbeat are reported separately.
    """
    if channel not in CHANNELS:
        raise ValueError("channel must be one of the fixed non-CH1 identifiers")
    issues = _issues(row)
    runtime_blockers = [item for item in issues if "24/7 runtime" in item]
    missing_publisher = [item for item in issues if "publisher entrypoint is not implemented" in item]
    binding_blockers = [
        item for item in issues
        if (
            ("owner-approved" in item or "owner approved" in item)
            and "binding is not enabled" in item
        ) or "publishing authorization" in item
    ]
    other_blockers = [
        item for item in issues
        if item not in runtime_blockers and item not in missing_publisher and item not in binding_blockers
    ]

    if channel == "Facebook" and any(term in item for item in issues for term in SOURCE_TERMS):
        state = "BLOCKED_NO_VERIFIED_CH2_RELEASE"
    elif channel == "CH3" and any("trend feed" in item or "research feed" in item for item in issues):
        state = "BLOCKED_NO_LIVE_RESEARCH_FEED"
    elif channel == "CH3" and any(
        "fact verification" in item or "independent fact-check" in item for item in issues
    ):
        state = "BLOCKED_INDEPENDENT_FACT_CHECK"
    elif other_blockers:
        state = {
            "Facebook": "BLOCKED_FACEBOOK_PRODUCTION_NOT_READY",
            "Instagram": "BLOCKED_INDEPENDENT_CONTENT_NOT_READY",
            "CH3": "BLOCKED_CH3_PREREQUISITES",
            "CH2": "BLOCKED_PRODUCTION_NOT_READY",
        }[channel]
    elif missing_publisher:
        state = "BLOCKED_PUBLISHER_IMPLEMENTATION_MISSING"
    elif binding_blockers:
        state = "BLOCKED_PUBLISHER_BINDING_OR_AUTHORIZATION"
    elif runtime_blockers:
        state = "BLOCKED_RUNTIME_NOT_ATTESTED"
    elif issues:
        state = "BLOCKED_PRODUCTION_NOT_READY"
    else:
        state = "GATES_READY_PUBLISH_NOT_RUN"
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
    row = rows[0]
    state, blockers = classify(channel, row)
    issues = _issues(row)
    publisher_code_present = not any("publisher entrypoint is not implemented" in item for item in issues)
    result = {
        "schema": SCHEMA,
        "channel": channel,
        "ok": False,  # a lane is never "ok" to publish while blockers remain
        "state": state,
        "blocker_count": blockers,
        "preparation_state": row.get("preparation_state"),
        "activation_state": row.get("activation_state"),
        "publishing_performed": False,
    }
    if channel != "CH2":
        result["publisher_entrypoint_present"] = publisher_code_present
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True, choices=CHANNELS)
    args = parser.parse_args(argv)
    print(json.dumps(run(args.channel), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
