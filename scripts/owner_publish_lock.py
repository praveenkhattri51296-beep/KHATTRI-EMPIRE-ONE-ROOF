#!/usr/bin/env python3
"""The one owner-controlled switch that gates every public publish.

The owner's standing instruction is: *"Bina mere alag GO ke kisi bhi platform
par public publish mat karna."* A GitHub Actions variable cannot enforce that
honestly -- anyone with repo admin can set it, it leaves no record in the code,
and a bool is all-or-nothing across five lanes.

So the switch is a reviewed file, read by every publisher:

    config/owner-publish-lock.json
        state:   "LOCKED" | "OPEN"
        lanes:   {"ch1": {"authorized": false}, ...}

Rules, all fail-closed:

* The file must exist, be a regular file inside the repository, and not be a
  symlink. Anything else is a refusal, not a pass.
* Missing/malformed/unknown schema is a refusal.
* ``state`` that is not exactly ``OPEN`` is a refusal.
* A lane is authorized only when its own entry says ``authorized: true`` *and*
  the global state is ``OPEN``. One lane reopened never reopens the others.
* ``"*"`` is deliberately NOT a wildcard. A lane must be named.

This module performs no network call and writes nothing. It answers one
question: may this lane publish right now? It never authorizes a *quality*
decision -- the media gates still have to pass on their own.
"""
from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCK_REL = Path("config/owner-publish-lock.json")
SCHEMA = "OWNER_PUBLISH_LOCK_V1"
KNOWN_LANES = frozenset({"ch1", "ch2", "ch3", "facebook", "instagram"})
MAX_LOCK_BYTES = 64 * 1024


class PublishLockError(Exception):
    """Raised when the lock cannot be read. Never caught as a pass."""


def _read_lock(root: Path) -> dict[str, Any]:
    root = Path(root)
    path = root / LOCK_REL
    try:
        if root.is_symlink():
            raise PublishLockError("repository root is a symlink")
        cursor = root.resolve(strict=True)
        for part in LOCK_REL.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise PublishLockError("owner publish lock path is a symlink")
        if not stat.S_ISREG(cursor.lstat().st_mode):
            raise PublishLockError("owner publish lock is not a regular file")
        resolved = cursor.resolve(strict=True)
        if not resolved.is_relative_to(root.resolve(strict=True)):
            raise PublishLockError("owner publish lock resolves outside the repository")
        if resolved.stat().st_size > MAX_LOCK_BYTES:
            raise PublishLockError("owner publish lock is unreasonably large")
        document = json.loads(resolved.read_text(encoding="utf-8"))
    except PublishLockError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublishLockError(f"owner publish lock unreadable: {type(exc).__name__}") from None
    if not isinstance(document, dict):
        raise PublishLockError("owner publish lock is not an object")
    if document.get("schema") != SCHEMA:
        raise PublishLockError("owner publish lock schema is not the expected one")
    return document


def evaluate(lane: str, *, root: Path = ROOT) -> dict[str, Any]:
    """Return the publish verdict for one lane. Never raises on a plain refusal."""
    if lane not in KNOWN_LANES:
        return {
            "schema": "OWNER_PUBLISH_VERDICT_V1",
            "lane": lane,
            "authorized": False,
            "state": "BLOCKED_UNKNOWN_LANE",
            "reason": f"lane must be one of {sorted(KNOWN_LANES)}",
        }
    try:
        document = _read_lock(root)
    except PublishLockError as exc:
        return {
            "schema": "OWNER_PUBLISH_VERDICT_V1",
            "lane": lane,
            "authorized": False,
            "state": "BLOCKED_LOCK_UNREADABLE",
            "reason": str(exc),
        }
    state = document.get("state")
    lanes = document.get("lanes")
    if state != "OPEN":
        return {
            "schema": "OWNER_PUBLISH_VERDICT_V1",
            "lane": lane,
            "authorized": False,
            "state": "LOCKED_BY_OWNER",
            "reason": f"owner publish lock state is {state!r}; only 'open' permits publishing",
            "locked_at_utc": document.get("locked_at_utc"),
        }
    entry = (lanes or {}).get(lane) if isinstance(lanes, dict) else None
    if not isinstance(entry, dict) or entry.get("authorized") is not True:
        return {
            "schema": "OWNER_PUBLISH_VERDICT_V1",
            "lane": lane,
            "authorized": False,
            "state": "LANE_NOT_AUTHORIZED",
            "reason": f"lane {lane!r} is not individually authorized in the owner publish lock",
        }
    return {
        "schema": "OWNER_PUBLISH_VERDICT_V1",
        "lane": lane,
        "authorized": True,
        "state": "OWNER_AUTHORIZED",
        "reason": None,
    }


def publish_authorized(lane: str, *, root: Path = ROOT) -> bool:
    return evaluate(lane, root=root).get("authorized") is True


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Read the owner publish lock for one lane.")
    parser.add_argument("lane", choices=sorted(KNOWN_LANES))
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    verdict = evaluate(args.lane, root=args.root)
    print(json.dumps(verdict, indent=2))
    return 0 if verdict["authorized"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
