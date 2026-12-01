#!/usr/bin/env python3
"""CH1 YouTube Data API daily-quota guard.

The Google Cloud default quota for the YouTube Data API v3 is 10,000 units
per day; a single `videos.insert` (one upload) costs 1,600 units. That caps
a default-quota project at ~6 uploads/day. ch1_daily_autopilot.py's
--produce can run every 6 hours (RULE 39) and generates 3 videos per cycle
(1 long + 2 shorts) -- so publishing everything every cycle would attempt
up to 12 uploads/day and start failing with quotaExceeded partway through
the day, with no graceful recovery (an HTTPError from the upload call is
not a PublishRefused and would crash the publish step outright).

This module tracks how many uploads CH1 has already made "today" (UTC
calendar day) in a small committed state file and exposes a safe,
conservative daily cap so publish_approved() can simply stop attempting
new uploads once the cap is hit for that day -- the still-approved videos
stay pending and get published automatically once the next day's quota
resets, exactly like the existing "owner hasn't tapped yet" pending state.
No network calls. Fail-safe: a missing/corrupt state file reads as zero
uploads used today, never as quota already exhausted.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "KHATTRI_CH1_PUBLISH_QUOTA_V1"

# Conservative: default per-project quota is 10,000 units/day and one
# upload costs 1,600 units (~6/day ceiling). Capping at 5 leaves headroom
# for a failed/retried attempt without ever risking a quotaExceeded crash.
DEFAULT_DAILY_UPLOAD_CAP = 5


def _today(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")


def _load(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _save(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def uploads_used_today(path: Path, *, now: datetime | None = None) -> int:
    """Returns how many uploads have already been recorded for today's UTC
    calendar date. A missing file, a different date, or corrupt content all
    safely read as 0 -- never as quota already spent."""
    doc = _load(path)
    if doc.get("date") != _today(now):
        return 0
    count = doc.get("uploads_today")
    return count if isinstance(count, int) and count >= 0 else 0


def remaining_today(path: Path, *, daily_cap: int = DEFAULT_DAILY_UPLOAD_CAP,
                     now: datetime | None = None) -> int:
    return max(0, daily_cap - uploads_used_today(path, now=now))


def record_upload(path: Path, *, now: datetime | None = None) -> int:
    """Records one more successful upload for today and returns the new
    running total. Resets the counter automatically on a new UTC day."""
    today = _today(now)
    doc = _load(path)
    count = doc.get("uploads_today") if doc.get("date") == today else 0
    count = (count if isinstance(count, int) and count >= 0 else 0) + 1
    _save(path, {"schema": SCHEMA, "date": today, "uploads_today": count})
    return count
