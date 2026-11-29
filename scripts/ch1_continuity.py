#!/usr/bin/env python3
"""Local-only CH1 continuity checks. No cloud access, mutation, or publishing.

The selection pins identify the owner's three chosen preview/voice pairs. They
are a locally recorded baseline, not an independently reviewed attestation,
cryptographic signature, or live cloud observation. Language inputs are
declarations, not content verification.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from autopilot.safety import stop_requested  # noqa: E402

PIN_SHA256 = "49f347561879a0a334b8ceabdfaaf1bc0df2c507a3e37e6d7f27b6f49f68550e"
ASSET_KEYS = ("A_video", "A_voice", "B_video", "B_voice", "C_video", "C_voice")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
ENGLISH = re.compile(r"en(?:-(?:[A-Za-z]{2}|[0-9]{3}))?\Z", re.IGNORECASE)
MAX_DOCUMENT_BYTES = 16_384
MAX_ASSET_BYTES = 10_000_000
BLOCK_BYTES = 4 * 1024 * 1024
READ_BYTES = 256 * 1024
SCOPE = "local_selected_media_only"
CLOCK = "local_system_clock_unverified"
ASSET_STATES = frozenset({"MATCH", "MISSING", "DRIFT", "UNSAFE", "UNAVAILABLE"})
HAS_SAFE_DIR_FD = (os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd
                   and os.stat in os.supports_follow_symlinks
                   and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"))


class UnsafeInput(ValueError):
    """An input could not be safely inspected."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("non-finite JSON constant")


def _parse_json(raw: bytes) -> Any:
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("document too large")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                      parse_constant=_reject_constant)


def _open_directory(path: Path) -> int:
    """Open every directory component without following links (POSIX only)."""
    if not HAS_SAFE_DIR_FD or os.name != "posix":
        raise UnsafeInput("safe directory descriptors unavailable")
    if ".." in path.parts:
        raise UnsafeInput("parent traversal is not supported")
    absolute = Path(os.path.abspath(os.fspath(path)))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(os.path.sep, flags)
    try:
        for part in absolute.parts[1:]:
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _snapshot(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _checked_open(parent: int, name: str, maximum: int,
                  exact_size: int | None = None) -> tuple[int, os.stat_result]:
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise UnsafeInput("unsafe file name")
    before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or before.st_size < 0 or before.st_size > maximum:
        raise UnsafeInput("input is not a bounded regular file")
    if exact_size is not None and before.st_size != exact_size:
        raise SizeDrift
    flags = (os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_CLOEXEC", 0))
    fd = os.open(name, flags, dir_fd=parent)
    try:
        if (_snapshot(before) != _snapshot(os.fstat(fd))
                or _snapshot(before) != _snapshot(os.stat(name, dir_fd=parent, follow_symlinks=False))):
            raise UnsafeInput("input changed before reading")
        return fd, before
    except BaseException:
        os.close(fd)
        raise


def _verify_unchanged(parent: int, name: str, fd: int, before: os.stat_result) -> None:
    if (_snapshot(before) != _snapshot(os.fstat(fd))
            or _snapshot(before) != _snapshot(os.stat(name, dir_fd=parent, follow_symlinks=False))):
        raise UnsafeInput("input changed during reading")


def _read_document(path: Path) -> bytes:
    parent = _open_directory(path.parent)
    try:
        fd, before = _checked_open(parent, path.name, MAX_DOCUMENT_BYTES)
        try:
            chunks: list[bytes] = []
            remaining = MAX_DOCUMENT_BYTES + 1
            while remaining:
                chunk = os.read(fd, min(READ_BYTES, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            if len(raw) != before.st_size or len(raw) > MAX_DOCUMENT_BYTES:
                raise UnsafeInput("document size changed")
            _verify_unchanged(parent, path.name, fd, before)
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def load_pins(root: Path = ROOT) -> dict[str, dict[str, Any]]:
    """Load exactly the versioned baseline; modifying it requires explicit review."""
    raw = _read_document(root / "config/ch1-selected-assets.json")
    if hashlib.sha256(raw).hexdigest() != PIN_SHA256:
        raise UnsafeInput("selection baseline changed")
    doc = _parse_json(raw)
    if (type(doc) is not dict or set(doc) != {"schema", "channel", "scope", "source",
            "source_drive_id", "source_record_sha256", "assets"}
            or type(doc["schema"]) is not int or doc["schema"] != 1
            or doc["channel"] != "CH1" or doc["scope"] != "selected_preview_media_only"
            or doc["source"] != "owner-selected-lock-record"
            or doc["source_drive_id"] != "1RigpheV8ukCKQnp5TzPYxkKclMFhGBnR"
            or type(doc["source_record_sha256"]) is not str
            or not SHA256.fullmatch(doc["source_record_sha256"])
            or type(doc["assets"]) is not list or len(doc["assets"]) != len(ASSET_KEYS)):
        raise UnsafeInput("selection baseline schema invalid")
    output: dict[str, dict[str, Any]] = {}
    names: set[str] = set()
    for row in doc["assets"]:
        if (type(row) is not dict or set(row) != {"key", "name", "bytes", "sha256",
                "dropbox_content_hash", "drive_id", "dropbox_id"}
                or row["key"] not in ASSET_KEYS or row["key"] in output
                or type(row["name"]) is not str
                or not re.fullmatch(r"[A-Za-z0-9_-]+\.(?:mp4|mp3)", row["name"])
                or row["name"].casefold() in names
                or type(row["bytes"]) is not int or not 0 < row["bytes"] <= MAX_ASSET_BYTES
                or any(type(row[k]) is not str or not SHA256.fullmatch(row[k])
                       for k in ("sha256", "dropbox_content_hash"))
                or type(row["drive_id"]) is not str or not row["drive_id"]
                or type(row["dropbox_id"]) is not str or not row["dropbox_id"].startswith("id:")):
            raise UnsafeInput("selection asset schema invalid")
        names.add(row["name"].casefold())
        output[row["key"]] = row
    if set(output) != set(ASSET_KEYS):
        raise UnsafeInput("selection baseline incomplete")
    return output


class SizeDrift(ValueError):
    """A regular local file has a different length from the selected asset."""


def _asset_hashes(fd: int, expected_size: int) -> tuple[str, str, int]:
    """Stream raw SHA-256 and Dropbox's SHA-256-of-4-MiB-block-digests."""
    raw_hash = hashlib.sha256()
    block_hash = hashlib.sha256()
    dropbox_hash = hashlib.sha256()
    block_size = total = 0
    while total <= expected_size:
        chunk = os.read(fd, min(READ_BYTES, expected_size + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        raw_hash.update(chunk)
        offset = 0
        while offset < len(chunk):
            take = min(BLOCK_BYTES - block_size, len(chunk) - offset)
            block_hash.update(chunk[offset:offset + take])
            block_size += take
            offset += take
            if block_size == BLOCK_BYTES:
                dropbox_hash.update(block_hash.digest())
                block_hash = hashlib.sha256()
                block_size = 0
    if block_size:
        dropbox_hash.update(block_hash.digest())
    return raw_hash.hexdigest(), dropbox_hash.hexdigest(), total


def _check_asset(parent: int, asset: dict[str, Any]) -> str:
    try:
        fd, before = _checked_open(parent, asset["name"], MAX_ASSET_BYTES, asset["bytes"])
        try:
            raw, dropbox, count = _asset_hashes(fd, asset["bytes"])
            _verify_unchanged(parent, asset["name"], fd, before)
            if count != asset["bytes"]:
                return "UNSAFE"
            return "MATCH" if (raw == asset["sha256"]
                               and dropbox == asset["dropbox_content_hash"]) else "DRIFT"
        finally:
            os.close(fd)
    except FileNotFoundError:
        return "MISSING"
    except SizeDrift:
        return "DRIFT"
    except UnsafeInput:
        return "UNSAFE"
    except OSError:
        return "UNAVAILABLE"


def _time(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()


def probe(media_dir: Path, sequence: int = 1, *, root: Path = ROOT,
          now: datetime | None = None) -> dict[str, Any]:
    """One local comparison; never use this as a cloud or release verifier."""
    event: dict[str, Any] = {
        "schema": 1, "event": "ch1_probe", "sequence": sequence,
        "observed_at": _time(now), "clock": CLOCK, "scope": SCOPE,
        "pins": "BLOCKED", "assets": {key: "UNAVAILABLE" for key in ASSET_KEYS},
        "status": "BLOCKED",
    }
    try:
        pins = load_pins(root)
    except (OSError, ValueError, RecursionError):
        return event
    event["pins"] = "MATCH"
    try:
        parent = _open_directory(media_dir)
    except UnsafeInput:
        event["assets"] = {key: "UNSAFE" for key in ASSET_KEYS}
    except OSError:
        # No inference about what might exist in an inaccessible or missing directory.
        event["assets"] = {key: "UNAVAILABLE" for key in ASSET_KEYS}
    else:
        try:
            event["assets"] = {key: _check_asset(parent, pins[key]) for key in ASSET_KEYS}
        finally:
            os.close(parent)
    event["status"] = "MATCH" if all(v == "MATCH" for v in event["assets"].values()) else "ATTENTION"
    return event


def _english(value: Any) -> bool:
    return type(value) is str and ENGLISH.fullmatch(value) is not None


def validate_candidate(doc: Any, pins: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Validate declarations only. Even success never clears a candidate for release."""
    failures: list[str] = []
    required = {"schema", "channel", "selection", "video_sha256", "voice_sha256",
                "languages", "audio_tracks", "caption_tracks"}
    if type(doc) is not dict or set(doc) != required:
        failures.append("DOCUMENT_SCHEMA")
        doc = {}
    if type(doc.get("schema")) is not int or doc.get("schema") != 1 or doc.get("channel") != "CH1":
        failures.append("CHANNEL_OR_SCHEMA")
    selection = doc.get("selection")
    if selection not in ("A", "B", "C", "NEW"):
        failures.append("SELECTION")
    for field in ("video_sha256", "voice_sha256"):
        digest = doc.get(field)
        if digest is not None and (type(digest) is not str or not SHA256.fullmatch(digest)):
            failures.append("DIGEST_FORMAT")
    if selection in ("A", "B", "C"):
        if (doc.get("video_sha256") != pins[selection + "_video"]["sha256"]
                or doc.get("voice_sha256") != pins[selection + "_voice"]["sha256"]):
            failures.append("SELECTED_VIDEO_OR_VOICE_DRIFT")
    elif (selection == "NEW" and type(doc.get("video_sha256")) is str
          and doc["video_sha256"] in {pins[key]["sha256"]
                                      for key in ("A_video", "B_video", "C_video")}):
        failures.append("SELECTED_VIDEO_MISLABELLED_AS_NEW")

    languages = doc.get("languages")
    if (type(languages) is not dict
            or set(languages) != {"script", "on_screen_text", "title", "description"}
            or not all(_english(v) for v in languages.values())):
        failures.append("LANGUAGE_DECLARATIONS")
    tracks = doc.get("audio_tracks")
    valid_audio = type(tracks) is list and 1 <= len(tracks) <= 16
    spoken = 0
    if valid_audio:
        for track in tracks:
            if (type(track) is not dict or set(track) != {"kind", "language", "dubbed"}
                    or track.get("dubbed") is not False):
                valid_audio = False
                continue
            kind = track.get("kind")
            if kind in ("narration", "dialogue"):
                spoken += 1
                valid_audio = valid_audio and _english(track.get("language"))
            elif kind in ("instrumental", "sfx"):
                valid_audio = valid_audio and track.get("language") is None
            else:
                valid_audio = False
    if not valid_audio or spoken == 0:
        failures.append("AUDIO_DECLARATIONS")
    captions = doc.get("caption_tracks")
    if (type(captions) is not list or not 1 <= len(captions) <= 8
            or any(type(row) is not dict or set(row) != {"language", "translated"}
                   or not _english(row.get("language")) or row.get("translated") is not False
                   for row in captions)):
        failures.append("CAPTION_DECLARATIONS")
    return {
        "schema": 1,
        "declarations": "ACCEPTED" if not failures else "BLOCKED",
        "failures": sorted(set(failures)),
        "media_content_checked": False,
        "english_or_no_dubbing_proven": False,
        "rights_status": "UNVERIFIED",
        "human_review_status": "UNVERIFIED",
        "publication_authorized": False,
        "release_state": "HOLD",
    }


def assess_heartbeat(raw: bytes, max_age_seconds: int, now: datetime | None = None) -> dict[str, Any]:
    """Assess one caller-supplied event; this does not authenticate its origin."""
    result = {"schema": 1, "state": "INVALID", "source_authenticated": False,
              "cloud_or_uptime_verified": False}
    if type(max_age_seconds) is not int or not 1 <= max_age_seconds <= 86_400:
        return result
    try:
        doc = _parse_json(raw)
        keys = {"schema", "event", "sequence", "observed_at", "clock", "scope", "pins", "assets", "status"}
        if (type(doc) is not dict or set(doc) != keys or type(doc["schema"]) is not int
                or doc["schema"] != 1 or doc["event"] != "ch1_probe"
                or type(doc["sequence"]) is not int or doc["sequence"] < 1
                or doc["clock"] != CLOCK or doc["scope"] != SCOPE
                or doc["pins"] not in ("MATCH", "BLOCKED")
                or type(doc["assets"]) is not dict or set(doc["assets"]) != set(ASSET_KEYS)
                or any(type(v) is not str or v not in ASSET_STATES for v in doc["assets"].values())
                or type(doc["observed_at"]) is not str):
            return result
        all_match = all(v == "MATCH" for v in doc["assets"].values())
        expected = "BLOCKED" if doc["pins"] == "BLOCKED" else "MATCH" if all_match else "ATTENTION"
        if doc["status"] != expected:
            return result
        stamp = doc["observed_at"]
        if (not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
                             r'(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', stamp)
                or stamp.endswith('-00:00')):
            return result
        observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        reference = datetime.now(timezone.utc) if now is None else now
        if (not isinstance(reference, datetime) or observed.tzinfo is None
                or reference.tzinfo is None):
            return result
        age = (reference.astimezone(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds()
        if age < 0:
            result["state"] = "FUTURE"
        elif age > max_age_seconds:
            result["state"] = "STALE"
        elif expected != "MATCH":
            result["state"] = "ATTENTION"
        else:
            result["state"] = "FRESH_LOCAL_MATCH"
        return result
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        return result


def _emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, separators=(",", ":"), ensure_ascii=True), flush=True)


def _stop_event() -> dict[str, Any]:
    return {"schema": 1, "event": "ch1_worker_stopped", "observed_at": _time(),
            "clock": CLOCK, "scope": SCOPE}


def watch(media_dir: Path, interval: int, cycles: int, *, root: Path = ROOT) -> int:
    """Repeated local checks, emitting JSON lines only. No persistent daemon is installed."""
    sequence = 0
    any_problem = False
    while not cycles or sequence < cycles:
        if stop_requested(root)[0]:
            _emit(_stop_event())
            return 2
        sequence += 1
        event = probe(media_dir, sequence, root=root)
        _emit(event)
        any_problem |= event["status"] != "MATCH"
        if cycles and sequence >= cycles:
            return 1 if any_problem else 0
        deadline = time.monotonic() + interval
        while True:
            if stop_requested(root)[0]:
                _emit(_stop_event())
                return 2
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 1.0))
    return 1 if any_problem else 0


def _bounded_int(minimum: int, maximum: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("must be an integer") from None
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"must be between {minimum} and {maximum}")
        return number
    return parse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local-only CH1 continuity checks; never publishes")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check the six selected local files once")
    check.add_argument("--media-dir", type=Path, required=True)
    runner = sub.add_parser("watch", help="repeat local checks while this process runs")
    runner.add_argument("--media-dir", type=Path, required=True)
    runner.add_argument("--interval", type=_bounded_int(30, 86_400), default=300, help="seconds")
    runner.add_argument("--cycles", type=_bounded_int(0, 10_000), default=0, help="0 means until stopped")
    candidate = sub.add_parser("candidate", help="validate CH1 metadata declarations, not media")
    candidate.add_argument("--file", type=Path, required=True)
    heartbeat = sub.add_parser("heartbeat", help="assess one JSON event read from standard input")
    heartbeat.add_argument("--max-age-seconds", type=_bounded_int(1, 86_400), default=900)
    args = parser.parse_args(argv)

    if args.command == "heartbeat":
        result = assess_heartbeat(sys.stdin.buffer.read(MAX_DOCUMENT_BYTES + 1), args.max_age_seconds)
        _emit(result)
        return 0 if result["state"] == "FRESH_LOCAL_MATCH" else 1
    if stop_requested(ROOT)[0]:
        _emit(_stop_event())
        return 2
    if args.command == "check":
        event = probe(args.media_dir)
        _emit(event)
        return 0 if event["status"] == "MATCH" else 1
    if args.command == "watch":
        try:
            return watch(args.media_dir, args.interval, args.cycles)
        except KeyboardInterrupt:
            _emit(_stop_event())
            return 130
    try:
        pins = load_pins()
        doc = _parse_json(_read_document(args.file))
        result = validate_candidate(doc, pins)
    except (OSError, ValueError, RecursionError):
        result = {"schema": 1, "declarations": "BLOCKED", "failures": ["INPUT_OR_PINS_INVALID"],
                  "media_content_checked": False, "english_or_no_dubbing_proven": False,
                  "rights_status": "UNVERIFIED", "human_review_status": "UNVERIFIED",
                  "publication_authorized": False, "release_state": "HOLD"}
    _emit(result)
    return 0 if result["declarations"] == "ACCEPTED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
