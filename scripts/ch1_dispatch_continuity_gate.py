#!/usr/bin/env python3
"""Compare staged copies of both CH1 journals without discovering live paths.

The explicit staging layout is before/{root,kit} and candidate/{root,kit},
each containing only independent copies of the corresponding journal files.
Match bytes, not a receipt's claims: even a zero-byte intent must survive a
cutover. A match cannot prove stopped writers, complete history, successful
uploads or permission to use the slot. This command always leaves cutover held.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE_REL = Path("config/ch1-youtube-launch-schedule.json")
SCHEMA = "ch1-dispatch-continuity-review-v1"
SIDES = ("before", "candidate")
LEGACY_NAMES = {"root": "ch1-stock-ledger.json", "kit": "legal-uploads-ledger.jsonl"}
_SLOT = r"[A-Z0-9][A-Z0-9_]{0,63}"
_SLOT_ID = re.compile(_SLOT)
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|\+00:00)")
_PATTERNS = {
    surface: re.compile(rf"{prefix}({_SLOT})\.(intent|result)\.json")
    for surface, prefix in (("root", "ch1-dispatch-"), ("kit", "legal-upload-"))
}
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORDS_PER_COPY = 256
MAX_BYTES_PER_COPY = 4 * 1024 * 1024
_READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
_Stamp = tuple[int, int, int, int, int, int]


def _stamp(info: os.stat_result, *, file: bool) -> _Stamp:
    correct_type = stat.S_ISREG if file else stat.S_ISDIR
    if (not correct_type(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            or (file and (info.st_nlink != 1 or not 0 <= info.st_size <= MAX_RECORD_BYTES))
            or (hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or info.st_mode & 0o022))):
        raise ValueError("unsafe evidence entry")
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _directory_stamp(path: Path) -> _Stamp:
    stamp = _stamp(path.lstat(), file=False)
    if path != path.resolve(strict=True) or (os.name == "nt" and str(path).startswith("\\\\")):
        raise ValueError("noncanonical staging route")
    return stamp


def _read_copy(path: Path) -> tuple[bytes, _Stamp]:
    before = _stamp(path.lstat(), file=True)
    with os.fdopen(os.open(path, _READ_FLAGS), "rb") as stream:
        if _stamp(os.fstat(stream.fileno()), file=True) != before:
            raise ValueError("evidence changed during open")
        raw = stream.read(MAX_RECORD_BYTES + 1)
        if len(raw) != before[3] or _stamp(os.fstat(stream.fileno()), file=True) != before:
            raise ValueError("evidence changed during read")
    if _stamp(path.lstat(), file=True) != before:
        raise ValueError("evidence changed during readback")
    return raw, before


def _decode(raw: bytes) -> Any:
    def unique(pairs):
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("ambiguous evidence key")
            fields[key] = value
        return fields

    def non_json(_value):
        raise ValueError("not a JSON constant")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=non_json)


def _valid(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _observed_utc(value: object, now: datetime) -> bool:
    return _valid(_UTC, value) and datetime.fromisoformat(value.replace("Z", "+00:00")) <= now


def _legacy_slots(surface: str, raw: bytes, now: datetime) -> set[str]:
    """Extract slot hints from legacy schemas; never attest their outcomes."""
    if surface == "root":
        doc = _decode(raw)
        if (not isinstance(doc, dict) or set(doc) != {"schema", "uploads"}
                or doc["schema"] != "khattri-ch1-stock-ledger-v1" or not isinstance(doc["uploads"], dict)):
            raise ValueError("unrecognized root legacy ledger")
        videos = set()
        for slot, row in doc["uploads"].items():
            if (not _valid(_SLOT_ID, slot) or not isinstance(row, dict)
                    or set(row) != {"video_id", "recorded_at_utc"} or not _valid(_VIDEO_ID, row["video_id"])
                    or row["video_id"] in videos
                    or not _observed_utc(row["recorded_at_utc"], now) or not row["recorded_at_utc"].endswith("Z")):
                raise ValueError("unrecognized root legacy row")
            videos.add(row["video_id"])
        return set(doc["uploads"])
    if not raw.endswith(b"\n"):
        raise ValueError("incomplete kit history")
    slots, videos = set(), set()
    for line in raw.splitlines():
        row = _decode(line)
        if (not isinstance(row, dict) or set(row) != {"slot_id", "video_id", "authorization_id", "privacy", "uploaded_utc"}
                or not _valid(_SLOT_ID, row["slot_id"]) or not _valid(_VIDEO_ID, row["video_id"])
                or not isinstance(row["authorization_id"], str) or not row["authorization_id"].strip()
                or row["privacy"] != "private" or not _observed_utc(row["uploaded_utc"], now)
                or row["slot_id"] in slots or row["video_id"] in videos):
            raise ValueError("unrecognized kit legacy row")
        slots.add(row["slot_id"])
        videos.add(row["video_id"])
    return slots


@dataclass(frozen=True)
class _Copy:
    bytes_and_hashes: dict[str, tuple[int, str]]
    files: dict[Path, _Stamp]
    slots: set[str]
    unpaired: set[str]
    legacy_unverified: bool


def _capture(folder: Path, surface: str, now: datetime) -> _Copy:
    entries = {}
    with os.scandir(folder) as inventory:
        for entry in inventory:
            name = entry.name
            match = _PATTERNS[surface].fullmatch(name)
            if name != LEGACY_NAMES[surface] and match is None:
                raise ValueError("non-journal entry in staged copy")
            entries[folder / name] = match
            if len(entries) > MAX_RECORDS_PER_COPY:
                raise ValueError("too many staged records")
    stamps, fingerprints, transactions = {}, {}, {}
    legacy, legacy_unverified, total = set(), False, 0
    for path, match in entries.items():
        raw, stamps[path] = _read_copy(path)
        total += len(raw)
        if total > MAX_BYTES_PER_COPY:
            raise ValueError("staged journal exceeds read budget")
        fingerprints[path.name] = len(raw), hashlib.sha256(raw).hexdigest()
        if match is None:
            try:
                legacy = _legacy_slots(surface, raw, now)
            except (ValueError, RecursionError):
                legacy_unverified = True
        else:
            slot, kind = match.groups()
            transactions.setdefault(slot, set()).add(kind)
    # The modern record bodies remain opaque. Two files present is not a
    # verified binding/receipt; this is only an inventory of preserved copies.
    return _Copy(fingerprints, stamps, legacy | transactions.keys(),
                 {slot for slot, kinds in transactions.items() if len(kinds) != 2}, legacy_unverified)


def _known_slots() -> tuple[set[str], _Stamp]:
    raw, stamp = _read_copy(ROOT / SCHEDULE_REL)
    doc = _decode(raw)
    rows = doc.get("slots") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not rows or len(rows) > MAX_RECORDS_PER_COPY:
        raise ValueError("schedule scope unavailable")
    slots = set()
    for row in rows:
        slot = row.get("slot_id") if isinstance(row, dict) else None
        if not _valid(_SLOT_ID, slot) or slot in slots:
            raise ValueError("schedule scope ambiguous")
        slots.add(slot)
    return slots, stamp


def audit_staged_copies(staging: Path) -> dict[str, Any]:
    """Return redacted copy observations; never call an uploader or repair state."""
    base = {"schema": SCHEMA, "copies_match": None, "cutover_authorized": False,
            "publish_authorized": False, "single_writer_verified": False,
            "provider_outcome_verified": False, "complete_live_history_verified": False}
    try:
        folder = staging.expanduser().absolute()
        if (folder.is_relative_to(ROOT) or any(p.name.casefold() in {"core-live", "private-vault"}
                                              for p in (folder, *folder.parents))):
            raise ValueError("not an isolated staging layout")
        paths = {(side, surface): folder / side / surface for side in SIDES for surface in LEGACY_NAMES}
        directories = {p: _directory_stamp(p) for p in (folder, *(folder / side for side in SIDES), *paths.values())}
        if len({stamp[:2] for stamp in directories.values()}) != len(directories):
            raise ValueError("staged copies not independent")
        now = datetime.now(timezone.utc)
        copies = {key: _capture(path, key[1], now) for key, path in paths.items()}
        schedule = ROOT / SCHEDULE_REL
        schedule_parent = _directory_stamp(schedule.parent)
        known, schedule_stamp = _known_slots()
        # Bind the schedule used to label observed slots as well as the copies.
        # This detects observed drift; it is not an atomic filesystem snapshot.
        if (_directory_stamp(schedule.parent) != schedule_parent
                or _stamp(schedule.lstat(), file=True) != schedule_stamp
                or any(_directory_stamp(path) != stamp for path, stamp in directories.items())
                or any(_stamp(path.lstat(), file=True) != stamp
                       for copy in copies.values() for path, stamp in copy.files.items())):
            raise ValueError("copies changed during audit")
    except (OSError, ValueError, RuntimeError):
        return {**base, "state": "DISPATCH_EVIDENCE_UNVERIFIED"}

    comparison, slots_by_surface = {}, {}
    matched = True
    for surface in LEGACY_NAMES:
        before, candidate = [copies[side, surface] for side in SIDES]
        a, b = before.bytes_and_hashes, candidate.bytes_and_hashes
        row = {"before_files": len(a), "candidate_files": len(b), "missing_from_candidate": len(a.keys() - b.keys()),
               "candidate_only": len(b.keys() - a.keys()), "changed_in_candidate": sum(a[k] != b[k] for k in a.keys() & b.keys())}
        comparison[surface] = row
        matched &= a == b
        slots_by_surface[surface] = before.slots | candidate.slots
    observed = slots_by_surface["root"] | slots_by_surface["kit"]
    overlapping = slots_by_surface["root"] & slots_by_surface["kit"]
    unpaired = set().union(*(copy.unpaired for copy in copies.values()))
    legacy_unverified = sorted({surface for (_, surface), copy in copies.items() if copy.legacy_unverified})
    if not matched:
        state = "DISPATCH_COPY_DIVERGENCE"
    elif legacy_unverified:
        state = "DISPATCH_LEGACY_REVIEW_REQUIRED"
    elif overlapping:
        state = "DISPATCH_CROSS_ROUTE_REVIEW_REQUIRED"
    elif unpaired:
        state = "DISPATCH_UNPAIRED_REVIEW_REQUIRED"
    elif not any(copy.files for copy in copies.values()):
        state = "DISPATCH_EMPTY_COPIES_REVIEW_ONLY"
    else:
        state = "DISPATCH_COPIES_MATCH_REVIEW_ONLY"
    return {**base, "state": state, "copies_match": matched, "surfaces": comparison,
            "observed_scheduled_slots": sorted(observed & known),
            "overlapping_scheduled_slots": sorted(overlapping & known), "overlapping_slot_count": len(overlapping),
            "unpaired_scheduled_slots": sorted(unpaired & known), "outside_schedule_slot_count": len(observed - known),
            "legacy_unverified_surfaces": legacy_unverified}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging", type=Path, required=True, help="Existing offline copies only; never the live vault or runtime.")
    report = audit_staged_copies(parser.parse_args(argv).staging)
    print(json.dumps(report, sort_keys=True))
    return 1 if report["state"] == "DISPATCH_EVIDENCE_UNVERIFIED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
