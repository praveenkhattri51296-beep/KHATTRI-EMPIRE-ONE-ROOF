#!/usr/bin/env python3
"""HELD prototype for owner-local filename inventory; not a laptop connection.

What the scanner does when released: extends the same `scan_root()` pass used by
the tests to the owner's drives and reports, per match, only three things -- the
path, the last-modified time and the size. `_candidate_row()` performs no
open(), read(), mmap() or decode(), so a file's contents never reach a terminal,
a log or a chat. Nothing is copied, deleted, uploaded, renamed or unlocked; no
Drive, GitHub or bridge call is made.

What is still unverified, and why the hold below is unchanged: the interactive
CLI path, reparse-point handling on a real NTFS volume, and path-replacement
races on a live Windows machine have not been exercised. Only synthetic
temporary roots are covered. A candidate row carries metadata, so a path can be
replaced between listing and reporting; `_candidate_row()` reports nothing
rather than inventing a time when that happens.

Known protected names are skipped before their metadata is requested, but name
filters cannot identify every renamed protected location. A match is not proof
of a credential and missing a match is not proof of absence.

`REAL_LAPTOP_SCAN_HELD` stays True. `deployment/ch1_ch2_worker/worker.py`
asserts that exact string in its sovereign-posture probe, so flipping it here
would release a held capability and turn the laptop posture red at the same
time. Release is an Owner decision that needs a reviewed control change, not a
one-line edit.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import time
from pathlib import Path
from typing import Callable

# These are owner-reported *candidates*, not a claim of observed drives.
# No CLI flag can remove the hold or cause a real-device scan.
REAL_LAPTOP_SCAN_HELD = True
DRIVES = ("C", "D", "E", "F", "G")
MAX_ENTRIES_PER_DRIVE = 50_000
MAX_DEPTH = 8
MAX_PATH_CHARS = 4096
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

# Skip protected areas before even requesting entry metadata. These are only
# conservative name filters; renamed/unknown aliases cannot be ruled out.
EXCLUDED_COMPONENTS = frozenset({
    ".git", ".cache", "node_modules", "$recycle.bin", "system volume information",
    "windows", "program files", "program files (x86)", "programdata", "appdata",
})
EXCLUDED_FRAGMENTS = (
    "controlcenter", "safearchive",
    "khattrihere", "cryptomator", "vault", "trading", "finance", "financial",
    "bank", "tax", "wallet", "browser", "cookie", "password", "recovery",
)
EXCLUDED_FILE_SUFFIXES = (
    ".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz",
    ".iso", ".vhd", ".vhdx", ".pvault", ".cryptomator",
    # Private-key material is outside this metadata prototype's scope.
    ".pem", ".key", ".p12", ".pfx",
    # Kit v11.10 hardening: KeePass vaults are secret stores, not inventory.
    # (Kit copy leads the repo copy here; the repo file is frozen outside the
    # scoped-PR allowlist. The safety hold below is unchanged in both.)
    ".kdbx", ".kwallet",
)
EXCLUDED_FILE_NAMES = frozenset({"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"})
CANDIDATE = re.compile(
    r"(?i)(?:^|[._ -])(?:access[-_]?tokens?|refresh[-_]?tokens?|tokens?|secrets?|"
    r"credentials?|api[-_]?key|oauth|client[-_]?secrets?|service[-_]?account)"
    r"(?:[._ -]|$)|(?:^|[._ -])\.env(?:\.[a-z0-9_-]+)?$"
)


def excluded_component(name: str) -> bool:
    lowered = name.casefold()
    compact = re.sub(r"[^a-z0-9]", "", lowered)
    return (lowered in EXCLUDED_COMPONENTS
            or any(fragment in compact for fragment in EXCLUDED_FRAGMENTS))


def excluded_name(name: str) -> bool:
    lowered = name.casefold()
    return (excluded_component(name) or lowered in EXCLUDED_FILE_NAMES
            or lowered.endswith(EXCLUDED_FILE_SUFFIXES))


def candidate_filename(name: str) -> bool:
    """Classify a name only; a match does not validate the file's contents."""
    return not excluded_name(name) and CANDIDATE.search(name) is not None


def unsafe_link(info: os.stat_result) -> bool:
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & REPARSE_POINT))


def _candidate_row(entry: os.DirEntry) -> dict | None:
    """Return name, location and modified time for one candidate -- never its bytes.

    Exactly three fields reach the Owner's screen: where the file is, when it was
    last modified, and how large it is. The size is metadata; no open(), read(),
    mmap() or decode() happens here, so a file's contents can never reach a
    terminal, a log or a chat.
    """
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        # The path changed or vanished between listing and reporting. Skipping is
        # honest: inventing a time here would be worse than showing nothing.
        return None
    if unsafe_link(info) or not stat.S_ISREG(info.st_mode):
        return None
    return {
        "path": entry.path,
        "modified_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                      time.gmtime(info.st_mtime)),
        "size_bytes": int(info.st_size),
    }


def scan_root(root: Path, on_candidate: Callable[[dict], None] | None = None,
              *, max_entries: int = MAX_ENTRIES_PER_DRIVE,
              max_depth: int = MAX_DEPTH) -> dict:
    """Inspect one root's metadata only, skipping exclusions and reparse points.

    This helper also accepts synthetic temporary roots for tests. Its CLI uses
    only the five fixed Windows drive roots. Noncooperating processes could
    replace a path between metadata checks and enumeration; these checks are
    not an OS sandbox or a guarantee that unknown protected aliases are absent.
    """
    if (type(max_entries) is not int or not 1 <= max_entries <= MAX_ENTRIES_PER_DRIVE
            or type(max_depth) is not int or not 0 <= max_depth <= MAX_DEPTH):
        raise ValueError("invalid scan limits")
    result = {"state": "NOT_OBSERVED", "entries_examined": 0, "candidate_names": 0,
              "excluded_names": 0, "links_or_reparse_points": 0,
              "other_device_entries": 0, "unreadable_entries": 0,
              "depth_limited_directories": 0, "entry_limit_reached": False}
    try:
        root_info = os.stat(root, follow_symlinks=False)
    except OSError:
        return result
    if unsafe_link(root_info) or not stat.S_ISDIR(root_info.st_mode):
        result["state"] = "UNSAFE_ROOT"
        return result
    result["state"] = "SCOPED_METADATA_SCAN"
    root_device = root_info.st_dev
    pending = [(str(root), 0)]
    while pending and not result["entry_limit_reached"]:
        directory, depth = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if result["entries_examined"] >= max_entries:
                        result["entry_limit_reached"] = True
                        break
                    result["entries_examined"] += 1
                    name = entry.name
                    # Do not stat or descend into known protected names,
                    # archives, or private-key extensions. No file content is read.
                    if excluded_name(name):
                        result["excluded_names"] += 1
                        continue
                    if len(entry.path) > MAX_PATH_CHARS:
                        result["unreadable_entries"] += 1
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        result["unreadable_entries"] += 1
                        continue
                    if unsafe_link(info):
                        result["links_or_reparse_points"] += 1
                    elif info.st_dev != root_device:
                        result["other_device_entries"] += 1
                    elif stat.S_ISDIR(info.st_mode):
                        if depth >= max_depth:
                            result["depth_limited_directories"] += 1
                        else:
                            pending.append((entry.path, depth + 1))
                    elif stat.S_ISREG(info.st_mode) and candidate_filename(name):
                        result["candidate_names"] += 1
                        if on_candidate is not None:
                            row = _candidate_row(entry)
                            if row is not None:
                                on_candidate(row)
        except OSError:
            result["unreadable_entries"] += 1
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HELD filename inventory prototype; no real-device scan")
    parser.add_argument("--show-paths", action="store_true",
                        help="prototype: interactive terminal paths can still be logged or remotely visible")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("BLOCKED: this owner-local command requires Windows; no drives were scanned.", file=sys.stderr)
        return 2
    if REAL_LAPTOP_SCAN_HELD:
        print("BLOCKED: real-device scanning is on safety hold; no drives were scanned.", file=sys.stderr)
        return 2
    if args.show_paths and not sys.stdout.isatty():
        print("BLOCKED: candidate paths require an interactive terminal; terminal logs may still capture them.", file=sys.stderr)
        return 2

    def show_local_path(row: dict) -> None:
        # JSON escaping keeps control characters from acting as terminal codes.
        # Three metadata fields only; no content ever reaches the callback.
        print("LOCAL_CANDIDATE " + json.dumps(row, ensure_ascii=True))

    rows = []
    try:
        for letter in DRIVES:
            row = scan_root(Path(letter + ":\\"), show_local_path if args.show_paths else None)
            rows.append({"drive": letter, **row})
    except KeyboardInterrupt:
        print("STOPPED: scan interrupted; no file contents were read or vault unlocked by this tool.", file=sys.stderr)
        return 130
    report = {
        "scope": "owner-local-bounded-filename-metadata-only",
        "drives": rows,
        "file_contents_read": False,
        "vault_unlocked_by_tool": False,
        "file_writes_attempted": False,
        "candidate_names_confirm_credentials": False,
        "all_files_searched": False,
        "windows_runtime_verified": False,
    }
    print(json.dumps(report, indent=2))
    # Exclusions, an inaccessible root, cap, or error are attention, not a
    # clean or comprehensive scan. Even a zero exit is only a scoped result.
    incomplete = any(
        row["state"] != "SCOPED_METADATA_SCAN" or row["unreadable_entries"]
        or row["excluded_names"] or row["links_or_reparse_points"] or row["other_device_entries"]
        or row["depth_limited_directories"] or row["entry_limit_reached"]
        for row in rows
    )
    return 1 if incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
