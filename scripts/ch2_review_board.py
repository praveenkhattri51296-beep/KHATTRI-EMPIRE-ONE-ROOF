#!/usr/bin/env python3
"""Read-only CH2 review board: counts and pending checks from the episode review file.

It reads ``review-status.json`` and reports, per check, whether the check is an
exact ``pass``. It never edits the file, never marks a check as passed and never
publishes. A check counts as pass only when its value is exactly ``pass``.
Anything else (``pass_pending_*``, ``waiting-evidence``, ``not-approved``) stays
pending. The board is recomputed on every run, so progress shows up
automatically when the real evidence lands in the repository.

Usage: python3 scripts/ch2_review_board.py [--review PATH]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REVIEW = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01" / "review-status.json"
SCHEMA = "CH2_REVIEW_BOARD_V1"

# Checks whose evidence is owner or creative work. The board lists them, but no
# automation may mark them as done.
OWNER_OR_CREATIVE = frozenset(
    {
        "owner_story_approval",
        "voice_consent_and_table_read",
        "asset_rights",
        "animatic_retention",
        "original_plot_dialogue_and_composition_declaration",
        "dark_comedy_target_review",
        "title_thumbnail_promise_match",
    }
)


def build_board(review_path: Path = DEFAULT_REVIEW) -> dict:
    try:
        data = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "schema": SCHEMA,
            "ok": False,
            "state": "REVIEW_FILE_UNREADABLE",
            "publishing_performed": False,
        }
    checks = data.get("checks") if isinstance(data, dict) else None
    if not isinstance(checks, dict) or not checks:
        return {
            "schema": SCHEMA,
            "ok": False,
            "state": "REVIEW_CHECKS_MISSING",
            "publishing_performed": False,
        }
    passed = sorted(name for name, value in checks.items() if value == "pass")
    pending = sorted(name for name in checks if name not in passed)
    owner_pending = [name for name in pending if name in OWNER_OR_CREATIVE]
    other_pending = [name for name in pending if name not in OWNER_OR_CREATIVE]
    return {
        "schema": SCHEMA,
        "ok": False,  # never ok to publish while any check is not exact pass
        "state": "REVIEW_IN_PROGRESS" if pending else "ALL_CHECKS_EXACT_PASS",
        "checks_total": len(checks),
        "checks_exact_pass": len(passed),
        "release_ready_declared": data.get("release_ready") is True,
        "pending_owner_or_creative": owner_pending,
        "pending_other": other_pending,
        "publishing_performed": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, default=DEFAULT_REVIEW)
    args = parser.parse_args(argv)
    print(json.dumps(build_board(args.review), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
