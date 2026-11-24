#!/usr/bin/env python3
"""Local-only heartbeat freshness check for the laptop KeepAlive task.

Exit 0 = fresh, 1 = stale/missing/unreadable. It never writes, deletes,
starts a process, makes a network call or reads secrets. The caller decides
whether to relaunch the canonical 1-START command.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_BYTES = 1_048_576
TIMESTAMP_FIELDS = ("updated_at_utc", "generated_utc", "timestamp", "checked_at_utc")


def _parse_utc(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def check(path: Path, max_age_seconds: int, now: datetime | None = None) -> tuple[bool, str]:
    if path.is_symlink() or not path.is_file():
        return False, "missing_or_symlink"
    try:
        if path.stat().st_size > MAX_BYTES:
            return False, "oversize"
        raw = path.read_bytes()
    except OSError:
        return False, "unreadable"
    doc: dict[str, Any]
    try:
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            return False, "not_object"
        doc = parsed
    except (UnicodeDecodeError, ValueError):
        return False, "invalid_json"

    stamp = None
    for field in TIMESTAMP_FIELDS:
        stamp = _parse_utc(doc.get(field))
        if stamp is not None:
            break
    source = "content_timestamp" if stamp is not None else "file_mtime"
    if stamp is None:
        try:
            stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        except OSError:
            return False, "mtime_unreadable"

    current = now or datetime.now(timezone.utc)
    age = (current - stamp).total_seconds()
    if age < -300:
        return False, f"future_clock age={int(age)}"
    if age > max_age_seconds:
        return False, f"stale age={int(age)} source={source}"
    ok = bool(doc.get("ok")) if "ok" in doc else True
    if not ok:
        return False, "heartbeat_ok_false"
    return True, f"fresh age={int(age)} source={source}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Report whether a laptop heartbeat is fresh (0) or stale (1).")
    ap.add_argument("--path", type=Path, required=True)
    ap.add_argument("--max-age", type=int, default=120)
    args = ap.parse_args(argv)
    if args.max_age < 1:
        print("HEARTBEAT_WATCHDOG_REFUSED reason=max_age_invalid", flush=True)
        return 1
    fresh, detail = check(args.path, args.max_age)
    print(f"HEARTBEAT_WATCHDOG_{'FRESH' if fresh else 'STALE'} detail={detail}", flush=True)
    return 0 if fresh else 1


if __name__ == "__main__":
    raise SystemExit(main())
