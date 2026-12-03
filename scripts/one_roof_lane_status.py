#!/usr/bin/env python3
"""One Roof lane status: a read-only roll-up of lane-local checks and fixed markers.

Runs only the four non-CH1 kit gates as subprocesses. CH1 is a fixed protected
status marker here; this script never invokes its local control gate or reads
CH1 files. Trading is a fixed canon lock. It never publishes, mutates accounts,
or claims a lane is live. ``publish_authorized`` is always false here; publishing
is decided by each lane's own publish gate, not by this panel.

Usage:
    python3 scripts/one_roof_lane_status.py            # print JSON to stdout
    python3 scripts/one_roof_lane_status.py --write P  # export JSON outside the repository
    python3 scripts/one_roof_lane_status.py --markdown # table for GitHub summary
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if __package__:
    from .one_roof_safe_paths import safe_report_output_path
else:
    from one_roof_safe_paths import safe_report_output_path

SCHEMA = "ONE_ROOF_LANE_STATUS_V1"
GATE_TIMEOUT_SECONDS = 120


# lane id, display name, gate script (relative to scripts/), canon state
# Kit lanes all go through the read-only channel-kit lane gate with their channel.
KIT_GATE = "channel_kit_lane_gate.py"
LANES: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    ("ch1", "CH1 Unfortunately Human", "", "OWNER_PROTECTED_STATUS_ONLY", ()),
    ("ch2", "CH2 Toonbaazi", KIT_GATE, "PENDING_LAST", ("--channel", "CH2")),
    ("ch3", "CH3 Research Desk", KIT_GATE, "PREPARATION", ("--channel", "CH3")),
    ("facebook", "Facebook", KIT_GATE, "PREPARATION", ("--channel", "Facebook")),
    ("instagram", "Instagram", KIT_GATE, "RESERVED", ("--channel", "Instagram")),
    ("trading", "Trading", "", "LOCKED_CANON", ()),
)


def _run_gate(script: str, args: tuple[str, ...] = ()) -> tuple[int | None, dict | None, str]:
    """Run one gate; return (returncode, parsed JSON or None, short reason)."""
    path = ROOT / "scripts" / script
    if not path.is_file():
        return None, None, "GATE_MISSING"
    try:
        proc = subprocess.run(
            [sys.executable, str(path), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=GATE_TIMEOUT_SECONDS,
            env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"},
        )
    except subprocess.TimeoutExpired:
        return None, None, "GATE_TIMEOUT"
    try:
        data = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        return proc.returncode, None, "GATE_OUTPUT_UNREADABLE"
    if not isinstance(data, dict):
        return proc.returncode, None, "GATE_OUTPUT_UNREADABLE"
    return proc.returncode, data, ""


PASS_OVERALL = frozenset({"OK", "PASS", "READ_ONLY_VERIFIED"})


def _gate_passed(data: dict, rc: int) -> bool:
    """A lane passes only on exit 0 plus an explicit pass signal from its gate."""
    if rc != 0:
        return False
    if data.get("ok") is True:
        return True
    if data.get("overall") in PASS_OVERALL:
        return True
    return data.get("readonly_control_ready") is True


def _ch2_board_summary() -> dict:
    """Counts only (no check names needed for the panel); read-only."""
    from ch2_review_board import build_board  # local import keeps the panel light

    board = build_board()
    return {
        "state": board.get("state"),
        "checks_exact_pass": board.get("checks_exact_pass"),
        "checks_total": board.get("checks_total"),
        "pending_owner_or_creative": len(board.get("pending_owner_or_creative", [])),
        "pending_other": len(board.get("pending_other", [])),
    }


def _lane_row(lane: str, name: str, script: str, canon: str, args: tuple[str, ...]) -> dict:
    row: dict = {
        "lane": lane,
        "name": name,
        "canon_state": canon,
        "publish_authorized": False,
        "live_claimed": False,
    }
    if canon == "OWNER_PROTECTED_STATUS_ONLY":
        row.update(
            status="OWNER_PROTECTED_STATUS_ONLY",
            gate_ok=None,
            detail="Fixed marker only; no CH1 files, credentials, workflow source or local control gate are accessed.",
        )
        return row
    if canon == "LOCKED_CANON":
        row.update(status="LOCKED", gate_ok=None, detail="Trading stays locked by canon.")
        return row
    if not script:
        row.update(status="NO_GATE_WIRED", gate_ok=None, detail="Lane has no local gate yet.")
        return row
    if lane == "ch2":
        row["review_board"] = _ch2_board_summary()
    rc, data, reason = _run_gate(script, args)
    if data is None:
        row.update(status=reason or "GATE_ERROR", gate_ok=False, detail=f"exit={rc}")
        return row
    gate_ok = _gate_passed(data, rc)
    row.update(
        status=str(data.get("state") or data.get("overall") or ("OK" if gate_ok else "BLOCKED")),
        gate_ok=gate_ok,
        detail=str(data.get("schema") or script),
    )
    return row


def build_status() -> dict:
    rows = [_lane_row(*lane) for lane in LANES]
    gated_rows = [row for row in rows if row.get("gate_ok") is not None]
    ok_count = sum(1 for row in gated_rows if row.get("gate_ok") is True)
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lanes": rows,
        "summary": {
            "lanes_total": len(rows),
            "gates_total": len(gated_rows),
            "gates_passing": ok_count,
            "publish_authorized_any": any(row["publish_authorized"] for row in rows),
            "live_claimed_any": any(row["live_claimed"] for row in rows),
        },
    }


def to_markdown(status: dict) -> str:
    """Short table for the GitHub run summary. Contains only fixed lane fields."""
    lines = [
        "### One Roof lane status (read-only roll-up)",
        "",
        "| Lane | Gate | Status | Publish authorized | Live claimed |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in status["lanes"]:
        gate = {True: "PASS", False: "BLOCKED", None: "n/a"}[row["gate_ok"]]
        lines.append(
            f"| {row['name']} | {gate} | {row['status']} | "
            f"{'yes' if row['publish_authorized'] else 'no'} | "
            f"{'yes' if row['live_claimed'] else 'no'} |"
        )
    ch2 = next((row for row in status["lanes"] if row["lane"] == "ch2"), {})
    board = ch2.get("review_board")
    if board:
        lines += [
            "",
            f"CH2 review board: {board['checks_exact_pass']}/{board['checks_total']} exact pass, "
            f"{board['pending_owner_or_creative']} owner/creative pending, "
            f"{board['pending_other']} other pending. Publishing stays off.",
        ]
    summary = status["summary"]
    lines += [
        "",
        "Source/team boundaries: Facebook has its own kit, tools and production team; it may consume only separately released, hash-bound CH2 assets. Instagram has independent content and production with no cross-pillar reuse.",
        "A CH2 release is input clearance only; it does not grant Facebook publishing authority.",
        "",
        f"Gates passing: {summary['gates_passing']}/{summary['gates_total']}. "
        "Publishing is decided only by each lane's own publish gate.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path, default=None, help="also write JSON to this path outside the repository")
    parser.add_argument("--markdown", action="store_true", help="print a markdown table instead of JSON")
    args = parser.parse_args(argv)
    write_path = None
    if args.write is not None:
        try:
            write_path = safe_report_output_path(args.write, repository_root=ROOT)
        except (OSError, RuntimeError, ValueError) as exc:
            parser.error(str(exc))
    status = build_status()
    if args.markdown:
        print(to_markdown(status), end="")
    else:
        print(json.dumps(status, indent=2, ensure_ascii=False))
    if write_path is not None:
        write_path.parent.mkdir(parents=True, exist_ok=True)
        write_path.write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
