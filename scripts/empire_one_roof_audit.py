#!/usr/bin/env python3
"""One honest read-only audit of the whole empire, in one screen.

The owner asked one question: "how complete is ONE ROOF really?". Answering it
from memory is how a system drifts away from truth, so this script re-derives
every number from files in the repository and from the GitHub API, and prints
both the number **and** the gap that is costing it.

Rules this audit obeys
----------------------
* read-only: it never edits a check, a receipt, a lane state or a workflow;
* no fabrication: a lane is "live" only when a file in the repo says it is;
* no paid anything: every dependency named here is free/no-card;
* it separates what only the owner can do from what an agent can do, so the
  owner sees exactly where his two minutes are worth the most.

    python3 -B scripts/empire_one_roof_audit.py            # human table
    python3 -B scripts/empire_one_roof_audit.py --json     # machine
    python3 -B scripts/empire_one_roof_audit.py --json --out state/one-roof-audit.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_review_board  # noqa: E402
from scripts import one_roof_lane_status  # noqa: E402
from scripts import production_scoreboard  # noqa: E402
from scripts import ultimate_status  # noqa: E402

SCHEMA = "EMPIRE_ONE_ROOF_AUDIT_V1"

# What actually blocks each lane, in the owner's language, and who can clear it.
# "agent" = an agent can land the evidence in the repo; "owner" = only the owner
# can decide or answer; "mixed" = agent prepares, owner says yes.
LANE_BLOCKERS: dict[str, dict[str, str]] = {
    "ch1": {"blocker": "publish receipts (owner run) not recorded",
            "owner": "mixed"},
    "ch2": {"blocker": "7 creative/owner checks + 1 technical QC pending",
            "owner": "mixed"},
    "ch3": {"blocker": "no live research feed wired yet",
            "owner": "agent"},
    "facebook": {"blocker": "waits on a released CH2 master",
            "owner": "agent"},
    "instagram": {"blocker": "independent IG content not produced yet",
            "owner": "agent"},
    "trading": {"blocker": "locked by canon on purpose",
            "owner": "owner"},
}


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _ch2_master_present() -> dict[str, Any]:
    """A released master means a real VIDEO file, not a plan and not a sample.

    Table-read audio samples are evidence of work, not a master: counting them
    would make the lane look release-ready when no video exists. So only video
    containers count, and anything under a ``samples`` directory is ignored.
    """
    video = (".mp4", ".mov", ".mkv", ".webm")
    found = []
    for directory in ("toonbaazi", "ch3", "artifacts", "output"):
        base = ROOT / directory
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in video:
                continue
            relative = str(path.relative_to(ROOT))
            if "sample" in relative.lower() or "test-fixture" in relative.lower():
                continue
            found.append(relative)
    return {"master_files": sorted(found)[:10], "master_count": len(found),
            "release_possible": bool(found),
            "rule": "only video containers outside samples/ count as a master"}


def _build_ultimate_fallback() -> dict[str, Any]:
    """ultimate_status exposes a JSON payload on stdout; reuse its own report."""
    import subprocess
    try:
        raw = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/ultimate_status.py")],
                             capture_output=True, text=True, timeout=240, check=False).stdout
        doc = json.loads(raw)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    return doc if isinstance(doc, dict) else {}


def build() -> dict[str, Any]:
    score = production_scoreboard.build() if hasattr(production_scoreboard, "build") else {}
    lanes_doc = one_roof_lane_status.build_status()
    lanes = lanes_doc.get("lanes", []) if isinstance(lanes_doc, dict) else []
    board = ch2_review_board.build_board()
    ultimate = ultimate_status.build_status() if hasattr(ultimate_status, "build_status") else _build_ultimate_fallback()
    missions = ultimate.get("mission_milestones", {}) if isinstance(ultimate, dict) else {}

    gaps = []
    for area, milestones in missions.items():
        for name, row in (milestones or {}).items():
            if not row.get("passed"):
                gaps.append({"area": area, "milestone": name,
                             "earned": row.get("earned"), "possible": row.get("possible"),
                             "cost": (row.get("possible") or 0) - (row.get("earned") or 0)})
    gaps.sort(key=lambda g: -g["cost"])

    lane_rows = []
    for lane in lanes:
        key = str(lane.get("lane"))
        extra = LANE_BLOCKERS.get(key, {})
        lane_rows.append({
            "lane": key,
            "status": lane.get("status"),
            "gate_ok": lane.get("gate_ok"),
            "blocker": extra.get("blocker", "unknown"),
            "only_owner_can_clear": extra.get("owner", "agent"),
        })

    live = [row for row in lane_rows if str(row["status"]).startswith(("LIVE", "ACTIVE"))]
    ch2 = _ch2_master_present()
    numbers = score.get("numbers", {}) if isinstance(score, dict) else {}

    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc)
                            .isoformat(timespec="seconds"),
        "overall_percent": numbers.get("mission_percent"),
        "build_percent": numbers.get("build_percent"),
        "live_24x7_percent": numbers.get("live_24x7_percent"),
        "lanes_total": len(lane_rows),
        "lanes_live": len(live),
        "lanes": lane_rows,
        "ch2_review": {"checks_exact_pass": board.get("checks_exact_pass"),
                       "checks_total": board.get("checks_total"),
                       "pending_owner_or_creative": board.get("pending_owner_or_creative", []),
                       "pending_other": board.get("pending_other", [])},
        "ch2_media": ch2,
        "biggest_gaps": gaps[:6],
        "next_best_action": _next_best_action(gaps, ch2, board),
        "paid_service_used": False,
        "truth": ("Every number is re-derived from repository files and the GitHub API. "
                  "A lane is never called live because a plan exists. Media absence is "
                  "reported as absence, not as a scheduling delay."),
    }


def _next_best_action(gaps, ch2, board) -> dict[str, Any]:
    """The single action with the highest point value that is actually doable."""
    if not ch2["release_possible"]:
        return {"action": "render the CH2 ep01 master (no media file exists yet)",
                "who": "agent + owner gates",
                "points_available": next((g["cost"] for g in gaps if g["milestone"] == "production_receipts"), 0),
                "why": "without a real master no release, no CH2/IG/FB lane can go live"}
    pending = board.get("pending_other") or []
    if pending:
        return {"action": f"clear technical QC: {pending[0]}", "who": "agent",
                "points_available": next((g["cost"] for g in gaps if g["milestone"] == "release_ready"), 0),
                "why": "the only CH2 blocker an agent can close without the owner"}
    top = gaps[0] if gaps else None
    if top:
        return {"action": f"earn {top['milestone']} in {top['area']}", "who": "agent",
                "points_available": top["cost"],
                "why": "largest remaining point value"}
    return {"action": "nothing blocking", "who": "agent", "points_available": 0, "why": "all milestones passed"}


def render(doc: dict[str, Any]) -> str:
    lines = []
    lines.append(f"ONE ROOF AUDIT  overall={doc['overall_percent']}%  "
                 f"build={doc['build_percent']}%  live_24x7={doc['live_24x7_percent']}%")
    lines.append(f"lanes live {doc['lanes_live']}/{doc['lanes_total']}")
    for row in doc["lanes"]:
        lines.append(f"  {row['lane']:<10} {str(row['status']):<38} {row['blocker']} [{row['only_owner_can_clear']}]")
    ch2 = doc["ch2_review"]
    lines.append(f"CH2 review {ch2['checks_exact_pass']}/{ch2['checks_total']} "
                 f"pending_owner={len(ch2['pending_owner_or_creative'])} "
                 f"pending_agent={len(ch2['pending_other'])}")
    lines.append(f"CH2 media files in repo: {doc['ch2_media']['master_count']}")
    lines.append("biggest gaps (points):")
    for gap in doc["biggest_gaps"]:
        lines.append(f"  -{gap['cost']:>3} {gap['area']}.{gap['milestone']}")
    action = doc["next_best_action"]
    lines.append(f"NEXT: {action['action']}  (+{action['points_available']} pts, {action['who']})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    doc = build()
    if args.out:
        Path(args.out).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(doc, indent=2, sort_keys=True) if args.json else render(doc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
