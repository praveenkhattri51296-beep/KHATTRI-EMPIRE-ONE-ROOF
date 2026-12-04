#!/usr/bin/env python3
"""Deterministic best-time-to-upload scheduler for CH2 (Toonbaazi).

Computes the next prime IST (+05:30) Hindi comedy-animation publish slot
(Tuesday / Thursday / Saturday at 18:30 IST = 13:00 UTC), respecting a minimum
lead buffer so YouTube processing/HD checks complete before public release.

Pure offline calculation: zero network calls, zero publish authority.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30), name="IST")
# Tuesday=1, Thursday=3, Saturday=5 (Monday=0 .. Sunday=6)
PRIME_WEEKDAYS_IST = (1, 3, 5)
PRIME_HOUR_IST = 18
PRIME_MINUTE_IST = 30
MIN_LEAD_HOURS = 4


def next_upload_slot(
    now_utc: datetime | None = None,
    *,
    min_lead_hours: int = MIN_LEAD_HOURS,
) -> dict[str, Any]:
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    elif now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)

    earliest_utc = now_utc + timedelta(hours=min_lead_hours)
    earliest_ist = earliest_utc.astimezone(IST)

    chosen_ist: datetime | None = None
    for day_offset in range(0, 14):
        day_date = (earliest_ist + timedelta(days=day_offset)).date()
        if day_date.weekday() not in PRIME_WEEKDAYS_IST:
            continue
        candidate_ist = datetime(
            day_date.year,
            day_date.month,
            day_date.day,
            PRIME_HOUR_IST,
            PRIME_MINUTE_IST,
            0,
            tzinfo=IST,
        )
        if candidate_ist >= earliest_ist:
            chosen_ist = candidate_ist
            break

    assert chosen_ist is not None
    chosen_utc = chosen_ist.astimezone(timezone.utc)
    return {
        "schema": "CH2_UPLOAD_SCHEDULE_V1",
        "channel": "CH2 Toonbaazi",
        "publish_at_utc": chosen_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "publish_at_ist": chosen_ist.strftime("%Y-%m-%d %H:%M IST (%a)"),
        "lead_hours": round((chosen_utc - now_utc).total_seconds() / 3600.0, 2),
        "window_policy": "Tue/Thu/Sat 18:30 IST (13:00 UTC) prime Hindi comedy-animation slot",
        "external_network_calls": 0,
        "authorizes_publish": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute next CH2 prime upload slot.")
    parser.add_argument("--now-utc", help="Optional ISO-8601 UTC timestamp for deterministic testing")
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.now_utc.replace("Z", "+00:00")) if args.now_utc else None
    print(json.dumps(next_upload_slot(now), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
