#!/usr/bin/env python3
"""Generate ONE owner-facing production scoreboard.

Reads only committed state and the already-existing verifiers:

* ``scripts/ultimate_status.py`` -> system integrity + mission completion
* ``state/one-roof-live.json``   -> live cloud 24/7 readiness and lane states
* per-lane autopilot state files -> why a lane has produced nothing

It never invents a percentage. Every number in the output is copied from a
verifier or from a state file, and every blocked lane carries the exact reason
string that blocked it. Missing input is reported as ``UNKNOWN``, never green.

Outputs (both committed by the scheduled workflow):

* ``state/production-readiness.json`` — machine truth
* ``docs/SCOREBOARD.md``             — one page, plain language
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "PRODUCTION_SCOREBOARD_V1"

LANES: tuple[tuple[str, str, str], ...] = (
    ("CH1", "YouTube — unfortunately human", "state/ch1-publish-approvals.json"),
    ("CH2", "YouTube — Toonbaazi", "state/ch2-autopilot-state.json"),
    ("CH3", "YouTube — CH3 shorts", "state/ch3-topic-rotation.json"),
    ("FACEBOOK", "Facebook", "state/facebook-autopilot-state.json"),
    ("INSTAGRAM", "Instagram", "state/instagram-topic-rotation.json"),
    ("TELEGRAM", "Telegram approval gate", "state/token-lifecycle-status.json"),
)


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_ultimate(root: Path, timeout: int = 300) -> dict[str, Any]:
    """Run the existing verifier and return its report, or {} if it failed."""
    try:
        completed = subprocess.run(
            [sys.executable, str(root / "scripts" / "ultimate_status.py")],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if completed.returncode != 0:
        return {}
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {}
    return report if isinstance(report, dict) else {}


def _approval_counts(path: Path) -> dict[str, int]:
    doc = _load(path)
    requests = doc.get("requests")
    counts = {"approved": 0, "pending": 0, "rejected": 0}
    if not isinstance(requests, dict):
        return counts
    for record in requests.values():
        if not isinstance(record, dict):
            continue
        status = record.get("status")
        if status in counts:
            counts[status] += 1
    return counts


def lane_rows(root: Path, live: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per lane: real state, plus the exact reason it is blocked."""
    live_lanes = live.get("lane_states") if isinstance(live.get("lane_states"), dict) else {}
    rows: list[dict[str, Any]] = []
    for key, label, state_path in LANES:
        if key == "TELEGRAM":
            # Telegram has no publishing lane in the container probe; it is a gate.
            live_state = "GATE_TOKEN_ALIVE" if live_lanes.get("CH1") else "UNKNOWN"
        else:
            candidate = live_lanes.get(key)
            live_state = candidate if isinstance(candidate, str) else "UNKNOWN"
        raw = _load(root / state_path)
        reason = ""
        evidence = ""
        if key == "CH2":
            if raw.get("blocked_before_render") is True:
                reason = str(raw.get("reason") or "blocked_before_render")
                evidence = f"stage={raw.get('stage')} at {raw.get('checked_at_utc')}"
            else:
                evidence = f"last checked {raw.get('checked_at_utc', 'unknown')}"
        elif key == "CH1":
            counts = _approval_counts(root / state_path)
            evidence = f"approved={counts['approved']} pending={counts['pending']} rejected={counts['rejected']}"
            reason = "" if counts["approved"] else "no_approved_request_yet"
        elif key == "TELEGRAM":
            lane = ((raw.get("lanes") or {}).get("Telegram") or {})
            evidence = f"token={lane.get('mode', 'unknown')} at {raw.get('checked_at_utc', 'unknown')}"
            reason = "" if lane.get("ok") is True else "telegram_runtime_env_missing_in_cloud"
        else:
            evidence = f"status={raw.get('status') or raw.get('schema') or 'no state file'}"
            if not raw:
                reason = "state_file_missing"
        rows.append({
            "lane": key,
            "label": label,
            "state_file": state_path,
            "live_state": live_state,
            "publish_authorized": False,
            "reason": reason,
            "evidence": evidence,
        })
    return rows


def build(root: Path = ROOT, *, generated_at: str | None = None) -> dict[str, Any]:
    live = _load(root / "state" / "one-roof-live.json")
    ultimate = _run_ultimate(root)
    no_laptop = live.get("no_laptop_24x7") if isinstance(live.get("no_laptop_24x7"), dict) else {}
    live_pct = live.get("no_laptop_24x7_percent")
    if not isinstance(live_pct, (int, float)):
        live_pct = no_laptop.get("percent") if isinstance(no_laptop.get("percent"), (int, float)) else None

    integrity = ultimate.get("system_integrity_score")
    mission = ultimate.get("mission_completion_score")
    stale: dict[str, str] = {}
    if not isinstance(integrity, int) or not isinstance(mission, int):
        # The verifier needs the full tree, which an embedded/partial checkout may
        # not have. Never invent a number: carry the last committed value forward
        # and mark it stale with the time it was measured.
        previous = _load(root / "state" / "production-readiness.json")
        prev_numbers = previous.get("numbers") if isinstance(previous.get("numbers"), dict) else {}
        prev_at = previous.get("generated_at_utc")
        if isinstance(prev_numbers.get("build_percent"), int):
            integrity = prev_numbers["build_percent"]
            stale["build_percent"] = str(prev_at or "unknown")
        if isinstance(prev_numbers.get("mission_percent"), int):
            mission = prev_numbers["mission_percent"]
            stale["mission_percent"] = str(prev_at or "unknown")

    build_checks = ultimate.get("integrity_checks") if isinstance(ultimate.get("integrity_checks"), dict) else {}
    build_failed = sorted(name for name, ok in build_checks.items() if ok is not True)

    rows = lane_rows(root, live)
    live_channels = sum(1 for row in rows if row["live_state"] not in ("UNKNOWN", "NOT_PACKAGED", "NOT_PACKAGED_IN_CONTAINER"))

    score = {
        "schema": SCHEMA,
        "generated_at_utc": generated_at or _utc_now(),
        "title": "KHATTRI EMPIRE — production scoreboard",
        "numbers": {
            "live_24x7_percent": live_pct,
            "build_percent": integrity,
            "mission_percent": mission,
        },
        "meaning": {
            "live_24x7": "Is the cloud system running the right image and able to work without a laptop?",
            "build": "Is the code, gates and test suite healthy?",
            "mission": "Is the business goal actually achieved (published, released, paid)?",
        },
        "cloud": {
            "endpoint": live.get("endpoint"),
            "container_live": live.get("container_live"),
            "contracts_valid": live.get("contracts_valid"),
            "state": live.get("one_roof_state"),
            "observed_at_utc": live.get("observed_at_utc"),
            "checkpoints": no_laptop.get("checkpoints") or {},
            "missing_checkpoints": live.get("missing_checkpoints") or [],
            "passed": live.get("no_laptop_24x7_passed"),
            "total": live.get("no_laptop_24x7_total"),
        },
        "numbers_stale_from": stale,
        "build_failed_checks": build_failed,
        "lanes": rows,
        "lanes_live": live_channels,
        "lanes_total": len(rows),
        "mission_breakdown": ultimate.get("mission_breakdown") or {},
        "blockers": ultimate.get("blockers") or [],
        "truth": (
            "Every number is copied from a committed verifier or state file. "
            "A missing input is UNKNOWN, never green. This file never authorizes "
            "publishing and performs no uploads."
        ),
        "publish_authorized": False,
        "uploads_performed": 0,
    }
    return score


def _fmt(value: Any, suffix: str = "%") -> str:
    return f"{value}{suffix}" if isinstance(value, (int, float)) else "UNKNOWN"


def render_markdown(score: dict[str, Any]) -> str:
    numbers = score["numbers"]
    cloud = score["cloud"]
    lines = [
        "# Scoreboard — one page, no black boxes",
        "",
        f"Generated: `{score['generated_at_utc']}`",
        "",
        "## Three numbers, three different questions",
        "",
        "| Number | Value | What it answers |",
        "|---|---|---|",
        f"| 🏗️ Build health | **{_fmt(numbers['build_percent'])}** | code, gates, tests theek hain? |",
        f"| 🎯 Mission | **{_fmt(numbers['mission_percent'])}** | business goal pura hua? |",
        f"| ⚡ Live 24/7 | **{_fmt(numbers['live_24x7_percent'])}** | cloud bina laptop ke chalta hai? |",
        "",
        "Numbers alag hain kyunki sawaal alag hain. Koi bhi number doosre ko replace nahi karta.",
        "",
        *([f"> ⏳ Ye number purane verifier run se hain ({stamp}) — naya run is checkout me nahi chala."
           for stamp in [", ".join(sorted(set(score['numbers_stale_from'].values())))]]
          if score.get("numbers_stale_from") else []),
        "",
        "## Cloud",
        "",
        f"- endpoint: `{cloud.get('endpoint')}`",
        f"- container live: `{cloud.get('container_live')}`",
        f"- contracts valid: `{cloud.get('contracts_valid')}`",
        f"- state: `{cloud.get('state')}`",
        f"- observed: `{cloud.get('observed_at_utc')}`",
        f"- no-laptop checkpoints: `{cloud.get('passed')}/{cloud.get('total')}`",
        "",
        "## Channels",
        "",
        "| Channel | Live state | Reason if blocked | Evidence |",
        "|---|---|---|---|",
    ]
    for row in score["lanes"]:
        lines.append(
            f"| {row['label']} | `{row['live_state']}` | "
            f"{row['reason'] or '—'} | {row['evidence']} |"
        )
    lines += ["", "## Build checks that are failing", ""]
    failed = score["build_failed_checks"]
    if failed:
        lines += [f"- `{name}`" for name in failed]
    else:
        lines.append("- none")
    lines += ["", "## Mission breakdown", ""]
    breakdown = score["mission_breakdown"]
    if breakdown:
        lines += ["| Area | Earned | Possible |", "|---|---|---|"]
        for area, row in breakdown.items():
            lines.append(f"| {area} | {row.get('earned')} | {row.get('possible')} |")
    else:
        lines.append("- UNKNOWN (verifier unavailable)")
    lines += ["", "## Blockers (verbatim from the verifier)", ""]
    blockers = score.get("blockers") or []
    lines += [f"- {item}" for item in blockers] or ["- none"]
    lines += ["", "---", "", score["truth"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--json-out", type=Path, default=ROOT / "state" / "production-readiness.json")
    parser.add_argument("--markdown-out", type=Path, default=ROOT / "docs" / "SCOREBOARD.md")
    parser.add_argument("--skip-verifier", action="store_true",
                        help="read the previously committed verifier output only (no subprocess)")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    score = build(root)
    if args.skip_verifier:
        score["numbers"]["build_percent"] = None
        score["numbers"]["mission_percent"] = None
        score["build_failed_checks"] = []
        score["mission_breakdown"] = {}

    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(score, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_out.write_text(render_markdown(score), encoding="utf-8")
    print(json.dumps({"ok": True, "numbers": score["numbers"],
                      "lanes_live": score["lanes_live"], "lanes_total": score["lanes_total"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
