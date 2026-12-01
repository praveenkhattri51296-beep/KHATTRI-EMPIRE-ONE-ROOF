#!/usr/bin/env python3
"""CH2 (Toonbaazi) metadata builder -- episode package -> title/description/tags
/thumbnail-candidate list/best-upload-time, with no invented facts.

Mirrors scripts/ch1_metadata_builder.py's discipline (every word traces back
to the episode package on disk; this module only formats) plus a condensed
version of scripts/ch1_launch_schedule_gate.py's anti-fearbait title
discipline, scoped to what CH2 actually needs today rather than CH1's much
larger, history-specific rule set.

Usage:
    python3 scripts/ch2_metadata_builder.py --package toonbaazi/production/episodes/tb-s01e01/active-selection.json --out runtime/ch2-metadata.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL_NAME = "Toonbaazi"
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000
BASE_TAGS = ["toonbaazi", "hindi animation", "cartoon comedy", "animated series"]

# Deliberately small and specific, not CH1's full accumulated list -- this is
# a starting floor, meant to grow only when a real flagged title is reviewed,
# never pre-emptively padded to look thorough.
FEARBAIT_TERMS = re.compile(
    r"\b(you won'?t believe|shocking|gone wrong|destroyed|exposed|insane secret)\b",
    re.IGNORECASE,
)
IST = timezone(timedelta(hours=5, minutes=30))
# India-audience comedy/animation slot, chosen as a reasonable starting default
# (early evening IST, after school/college hours) -- not based on any real
# CH2 analytics yet, since CH2 has zero published videos to analyze. Must be
# revisited once real CH2 watch-time data exists.
DEFAULT_UPLOAD_HOUR_IST = 18


def _clip(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "\u2026"


def title_hook_violations(title: str) -> list[str]:
    violations = []
    if len(title) > MAX_TITLE_CHARS:
        violations.append(f"title exceeds {MAX_TITLE_CHARS} chars")
    if FEARBAIT_TERMS.search(title):
        violations.append("title matches a fearbait/clickbait term")
    if title.isupper() and len(title) > 8:
        violations.append("title is all-caps shouting")
    if not title.strip():
        violations.append("title is empty")
    return violations


def next_upload_slot(now: datetime | None = None, hour_ist: int = DEFAULT_UPLOAD_HOUR_IST) -> str:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    candidate = now.replace(hour=hour_ist, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate.isoformat()


def build_metadata(package: dict[str, Any]) -> dict[str, Any]:
    episode_id = package.get("episode_id") or package.get("episode") or ""
    episode_title = package.get("title") or package.get("episode_title") or ""
    logline = package.get("logline") or package.get("synopsis") or ""
    episode_number = package.get("episode_number")

    title_core = episode_title or (f"Toonbaazi Episode {episode_number}" if episode_number else episode_id)
    title = _clip(f"{CHANNEL_NAME}: {title_core}".strip(": "), MAX_TITLE_CHARS)
    description_lines = [
        logline or title_core,
        "",
        f"A {CHANNEL_NAME} original animated comedy.",
        "",
        "#Toonbaazi #HindiAnimation #CartoonComedy",
    ]
    description = _clip("\n".join(description_lines), MAX_DESCRIPTION_CHARS)
    tags = list(dict.fromkeys(BASE_TAGS + ([title_core.lower()] if title_core else [])))

    violations = title_hook_violations(title)
    bundle = {
        "schema": "TOONBAAZI_CH2_METADATA_V1",
        "episode_id": episode_id,
        "title": title,
        "description": description,
        "tags": tags,
        "thumbnail_text": title_core.upper() if title_core else "",
        "thumbnail_candidates_source": "owner-approved character image only -- this builder never generates a thumbnail image itself",
        "best_upload_time_ist": next_upload_slot(),
        "best_upload_time_basis": "DEFAULT_SLOT_NO_REAL_ANALYTICS_YET",
        "title_policy_violations": violations,
        "publish_eligible_on_title_policy": not violations,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    return bundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    package = json.loads(Path(args.package).read_text(encoding="utf-8"))
    bundle = build_metadata(package)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(bundle, indent=2))
    return 0 if bundle["publish_eligible_on_title_policy"] else 1


if __name__ == "__main__":
    sys.exit(main())
