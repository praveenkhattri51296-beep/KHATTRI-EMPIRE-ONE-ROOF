#!/usr/bin/env python3
"""Shared helper for both deploy_all_channels.sh (Linux/macOS) and
INSTALL-AND-RUN-CH3-IG-FB-KIT.cmd (Windows): reads a pytest -q log, extracts
every FAILED/SUBFAILED/ERROR test node id, and compares it against
scripts/_known_preexisting_test_failures.txt. Exits 0 if every failure is
already known (pre-existing, documented, unrelated to this work), exits 1 and
prints the new ones otherwise. Kept as one small script instead of
duplicating the same sed/grep logic in both installers, so the two installers
cannot silently drift apart on what counts as "already known".

ERROR lines (pytest collection/fixture-setup failures, as opposed to actual
test assertion failures) are deliberately included: a test that errors during
setup/collection never gets a chance to FAIL, but it is just as much a
regression as a FAILED line, and a checker that only looked for
FAILED/SUBFAILED would silently let those through.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = ROOT / "scripts" / "_known_preexisting_test_failures.txt"

_FAILED_RE = re.compile(r"^FAILED (\S+)")
_SUBFAILED_RE = re.compile(r"^SUBFAILED\([^)]*\)\s+(\S+)")
_ERROR_RE = re.compile(r"^ERROR (\S+)")


def known_node_ids() -> set[str]:
    ids: set[str] = set()
    for raw in BASELINE_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ids.add(line)
    return ids


def failures_in_log(log_text: str) -> set[str]:
    ids: set[str] = set()
    for line in log_text.splitlines():
        m = _FAILED_RE.match(line) or _SUBFAILED_RE.match(line) or _ERROR_RE.match(line)
        if m:
            ids.add(m.group(1))
    return ids


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: _check_known_failures.py <pytest-log-file>")
        return 2
    log_path = Path(argv[0])
    try:
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"could not read log file: {type(exc).__name__}")
        return 2

    found = failures_in_log(log_text)
    known = known_node_ids()
    new = sorted(found - known)
    if new:
        for node_id in new:
            print(node_id)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
