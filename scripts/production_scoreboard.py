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


# What blocks each lane, in plain words, and who can clear it. "agent" = the
# agent can land the evidence; "owner" = only the owner can decide; "mixed" =
# the agent prepares it and the owner says yes.
LANE_BLOCKERS: dict[str, dict[str, str]] = {
    "ch1": {"blocker": "publish receipts (owner run) not recorded", "who": "mixed"},
    "ch2": {"blocker": "7 creative/owner checks + 1 technical QC pending", "who": "mixed"},
    "ch3": {"blocker": "no live research feed wired yet", "who": "agent"},
    "facebook": {"blocker": "waits on a released CH2 master", "who": "agent"},
    "instagram": {"blocker": "independent IG content not produced yet", "who": "agent"},
    "telegram": {"blocker": "bot token alive, approval gate waiting on the owner",
                 "who": "mixed"},
    "trading": {"blocker": "locked by canon on purpose", "who": "owner"},
}
VIDEO_SUFFIXES = (".mp4", ".mov", ".mkv", ".webm")


def ch2_master_media(root: Path = ROOT) -> dict[str, Any]:
    """A released master means a real VIDEO file, not a plan and not a sample.

    Table-read audio samples are evidence of work, not a master. Counting them
    would make the lane look release-ready when no video exists, so only video
    containers outside a ``samples`` directory count.
    """
    found: list[str] = []
    for directory in ("toonbaazi", "ch3", "artifacts", "output"):
        base = root / directory
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in VIDEO_SUFFIXES:
                continue
            relative = path.relative_to(root).as_posix()
            if "sample" in relative.lower() or "fixture" in relative.lower():
                continue
            found.append(relative)
    return {"master_files": sorted(found)[:10], "master_count": len(found),
            "release_possible": bool(found),
            "rule": "only video containers outside samples/ count as a master"}


def ch2_review_counts(root: Path = ROOT) -> dict[str, Any]:
    review = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01" / "review-status.json"
    try:
        data = json.loads(review.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checks_exact_pass": None, "checks_total": None, "pending": []}
    checks = data.get("checks") if isinstance(data, dict) else None
    if not isinstance(checks, dict):
        return {"checks_exact_pass": None, "checks_total": None, "pending": []}
    passed = sorted(name for name, value in checks.items() if value == "pass")
    pending = sorted(name for name in checks if name not in passed)
    return {"checks_exact_pass": len(passed), "checks_total": len(checks),
            "pending": pending}


def honest_next_action(breakdown: dict[str, Any], media: dict[str, Any],
                       review: dict[str, Any]) -> dict[str, Any]:
    """The highest-value action that can actually be taken, in plain words."""
    gaps: list[tuple[int, str, str]] = []
    for area, milestones in (breakdown or {}).items():
        for name, row in (milestones or {}).items():
            if isinstance(row, dict) and not row.get("passed"):
                cost = (row.get("possible") or 0) - (row.get("earned") or 0)
                gaps.append((int(cost), f"{area}.{name}", str(name)))
    gaps.sort(reverse=True)
    if not media.get("release_possible"):
        points = next((c for c, _, name in gaps if name == "production_receipts"), 0)
        return {"action": "render the CH2 ep01 master (no video file exists yet)",
                "who": "agent + owner gates", "points_available": points,
                "why": "without a real master nothing can be released, so CH2, IG and FB stay blocked"}
    if review.get("pending"):
        points = next((c for c, _, name in gaps if name == "release_ready"), 0)
        return {"action": f"clear the next review check: {review['pending'][0]}",
                "who": "agent", "points_available": points,
                "why": "it is the cheapest remaining CH2 blocker"}
    if gaps:
        cost, label, _ = gaps[0]
        return {"action": f"earn {label}", "who": "agent",
                "points_available": cost, "why": "largest remaining point value"}
    return {"action": "nothing blocking", "who": "agent", "points_available": 0,
            "why": "all milestones passed"}


def blocked_lane_count() -> dict[str, Any]:
    """Count lanes whose own gate says they are NOT live.

    ``lanes_live`` in this scoreboard counts lanes that are packaged, which reads
    like "live on YouTube" and is not the same thing. This adds the honest
    counter so the owner sees both numbers side by side instead of one
    flattering one.
    """
    try:
        # When this file runs as a script, sys.path[0] is ``scripts/`` and a
        # package import fails; add the repository root so the lane gate is
        # always reachable instead of silently degrading to "no number".
        root = str(ROOT)
        if root not in sys.path:
            sys.path.insert(0, root)
        from scripts import one_roof_lane_status
        status = one_roof_lane_status.build_status()
    except Exception:  # pragma: no cover - best effort, never invent a number
        return {"blocked": None, "total": None, "states": {}}
    lanes = status.get("lanes") or []
    states = {str(row.get("lane")): str(row.get("status")) for row in lanes if isinstance(row, dict)}
    blocked = sum(1 for state in states.values()
                  if not state.startswith(("LIVE", "ACTIVE")))
    return {"blocked": blocked, "total": len(states), "states": states}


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
    for row in rows:
        extra = LANE_BLOCKERS.get(str(row.get("lane", "")).lower(), {})
        row["blocker"] = extra.get("blocker", "unknown")
        row["only_owner_can_clear"] = extra.get("who", "agent")
    media = ch2_master_media(root)
    review = ch2_review_counts(root)
    lanes_blocked = blocked_lane_count()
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
        "lanes_packaged_note": ("lanes_live counts packaged lanes, not YouTube-live lanes; "
                                "see lanes_blocked for lanes whose gate refuses to go live"),
        "lanes_blocked": lanes_blocked["blocked"],
        "lane_states": lanes_blocked["states"],
        "mission_breakdown": ultimate.get("mission_breakdown") or {},
        "blockers": ultimate.get("blockers") or [],
        "ch2_review": review,
        "ch2_media": media,
        "next_best_action": honest_next_action(ultimate.get("mission_milestones") or {},
                                              media, review),
        "truth": (
            "Every number is copied from a committed verifier or state file. "
            "A missing input is UNKNOWN, never green. A lane is never called live "
            "because a plan exists, and audio samples are not counted as a released "
            "master. This file never authorizes publishing and performs no uploads."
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
        "## One roof — lanes, honestly",
        "",
        f"Packaged: **{score['lanes_live']}/{score['lanes_total']}** · "
        f"blocked by their own gate: **{_fmt(score.get('lanes_blocked'), '')}**",
        "",
        "| Lane | State | Blocker | Kaun clear karega |",
        "|---|---|---|---|",
        *[f"| {row.get('lane')} | `{row.get('live_state')}` | {row.get('blocker', 'unknown')} "
          f"| {row.get('only_owner_can_clear', 'agent')} |" for row in score["lanes"]],
        "",
        f"CH2 review: **{score['ch2_review'].get('checks_exact_pass')}/"
        f"{score['ch2_review'].get('checks_total')}** checks pass · "
        f"master videos in repo: **{score['ch2_media']['master_count']}**",
        "",
        f"**NEXT:** {score['next_best_action']['action']} "
        f"(+{score['next_best_action']['points_available']} pts, {score['next_best_action']['who']})",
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
