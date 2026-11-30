#!/usr/bin/env python3
"""Legacy read-only heartbeat observation; not V1 KeepAlive authority.

Exit 0 = explicit producer health and current content time, 1 = unconfirmed.
It never writes, deletes, starts a process, makes a network call or reads secrets.
The existing V1 KeepAlive uses its owned supervisor, not this compatibility probe.
A fresh sample is not process ownership, uptime or permission to relaunch.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_BYTES = 1_048_576
TIMESTAMP_FIELDS = ("updated_at_utc", "generated_utc", "timestamp", "checked_at_utc")
_EXPLICIT_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-5][0-9])\Z"
)


def _parse_utc(raw: object) -> datetime | None:
    # Unknown local offset (-00:00) is not UTC evidence. Do not silently
    # normalize compact dates, whitespace, offset seconds or lost precision.
    if not isinstance(raw, str) or not _EXPLICIT_TIME.fullmatch(raw) or raw.endswith('-00:00'):
        return None
    text = raw
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    try:
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous heartbeat")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite heartbeat")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite heartbeat")
    return number


def check(path: Path, max_age_seconds: int, now: datetime | None = None) -> tuple[bool, str]:
    if type(max_age_seconds) is not int or max_age_seconds < 1:
        return False, "max_age_invalid"
    current = now if now is not None else datetime.now(timezone.utc)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        return False, "review_time_unconfirmed"
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            return False, "missing_or_symlink"
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            return False, "unsafe_file"
        if info.st_size > MAX_BYTES:
            return False, "oversize"
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            fields = ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")
            def same(observed):
                return all(getattr(info, field) == getattr(observed, field) for field in fields)
            if not same(opened):
                return False, "file_changed"
            raw = stream.read(MAX_BYTES + 1)
            after = os.fstat(stream.fileno())
        if len(raw) > MAX_BYTES:
            return False, "oversize"
        if len(raw) != info.st_size or not same(after) or not same(path.lstat()):
            return False, "file_changed"
    except OSError:
        return False, "unreadable"
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                         parse_constant=_reject_constant, parse_float=_finite_float)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return False, "invalid_json"
    if not isinstance(doc, dict):
        return False, "not_object"
    if doc.get("ok") is not True:
        return False, "heartbeat_ok_false_or_unconfirmed"
    # File-copy/sync mtime is never a producer heartbeat. If more than one
    # supported producer field is present, all must name the same instant.
    stamps = [_parse_utc(doc[field]) for field in TIMESTAMP_FIELDS if field in doc]
    if not stamps or any(stamp is None for stamp in stamps) or len(set(stamps)) != 1:
        return False, "content_time_unconfirmed"
    age = (current - stamps[0]).total_seconds()
    if age < 0:
        return False, "future_clock"
    if age > max_age_seconds:
        return False, f"stale age={int(age)} source=content_timestamp"
    return True, f"fresh age={int(age)} source=content_timestamp"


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
