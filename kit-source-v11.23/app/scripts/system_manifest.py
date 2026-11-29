#!/usr/bin/env python3
"""Write a secret-free cross-agent snapshot of kit identity and runtime health."""
from __future__ import annotations

import json
import math
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_SYSTEM_MANIFEST_V1"
DRIVE_IDS = {
    "kit_update_source": "1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0",
    "runtime_mirror": "1uHhr6rudqBtoHv7LlWy46UWLcED37s1F",
}
GITHUB_REPOSITORY = "https://github.com/praveenkhattri51296-beep/youtube-uploader"


MAX_REPORT_BYTES = 256 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous report")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite report")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite report")
    return number


def _plain_route(folder: Path, *, allow_missing=False):
    result = []
    for parent in (*reversed(folder.parents), folder):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            if allow_missing:
                continue
            raise
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise OSError("unsafe manifest route")
        result.append((info.st_dev, info.st_ino, info.st_mode))
    return tuple(result)


def _json(path: Path) -> dict:
    try:
        path = path.absolute()
        route = _plain_route(path.parent)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400
                or not 0 < info.st_size <= MAX_REPORT_BYTES):
            return {}
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(info, opened):
                return {}
            raw = stream.read(MAX_REPORT_BYTES + 1)
            after = os.fstat(stream.fileno())
        fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_nlink")
        current = path.lstat()
        if (len(raw) != info.st_size or any(getattr(info, k) != getattr(after, k) for k in fields)
                or any(getattr(info, k) != getattr(current, k) for k in fields)
                or _plain_route(path.parent) != route):
            return {}
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant,
                           parse_float=_finite_float)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _version_label(value):
    # A named scalar field is not permission to forward arbitrary report text.
    return value if isinstance(value, str) and re.fullmatch(r'[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}', value) else None


def _time_label(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', value):
        return None
    if value.endswith('-00:00'):
        return None  # RFC3339 unknown local offset is not observed UTC.
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return value if stamp.tzinfo is not None and stamp.utcoffset() is not None else None
    except ValueError:
        return None


def _health_label(value):
    return value if isinstance(value, str) and value in {'healthy', 'attention', 'critical', 'unknown', 'degraded'} else None


def build_manifest(kit_root: Path, runtime: Path) -> dict:
    version = _json(kit_root / "VERSION.json")
    heartbeat = _json(runtime / "heartbeat.json")
    scheduler = _json(runtime / "scheduler-status.json")
    nightly = _json(runtime / "nightly-status.json")
    updater = _json(runtime / "auto-updater-status.json")
    jobs = scheduler.get("jobs")
    known_jobs = {"integrity", "thermal", "suite", "backup", "stage1", "e4d", "storage"}
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "system": {
            "kit_version": _version_label(version.get("version")),
            "canonical_display_name": "KHATTRI SUPREME V1",
            "canonical_windows_root": r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1",
            "legacy_windows_root": r"D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11",
            "publish_authorized": False,
            "bootstrap_pr": 87,
        },
        "sources": {
            "google_drive_folder_ids": DRIVE_IDS,
            "github_repositories": [GITHUB_REPOSITORY],
        },
        "health": {
            "heartbeat_ok": heartbeat.get("ok") if type(heartbeat.get("ok")) is bool else None,
            # Prefer the current worker schema; a malformed canonical value
            # must not be masked by a stale legacy alias. Still report-only.
            "heartbeat_utc": (_time_label(heartbeat.get("updated_at_utc")) if "updated_at_utc" in heartbeat
                              else _time_label(heartbeat.get("utc")) or _time_label(heartbeat.get("timestamp"))),
            "scheduler_tick_utc": _time_label(scheduler.get("tick_utc")),
            "scheduler_jobs": sorted(known_jobs.intersection(jobs)) if isinstance(jobs, dict) else [],
            "nightly_health": _health_label(nightly["health"].get("state") if isinstance(nightly.get("health"), dict) else nightly.get("health_state")),
            "updater_version": _version_label(updater.get("current_version")),
        },
    }


def write_manifest(kit_root: Path, runtime: Path) -> Path:
    runtime = runtime.absolute()
    _plain_route(runtime, allow_missing=True)  # Before mkdir can traverse links.
    runtime.mkdir(parents=True, exist_ok=True)
    route = _plain_route(runtime)
    target = runtime / "SYSTEM-MANIFEST.json"
    def fingerprint(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    def target_identity():
        try:
            info = target.lstat()
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise OSError("unsafe manifest target")
        return fingerprint(info)
    original = target_identity()
    payload = build_manifest(kit_root, runtime)
    fd, temp_name = tempfile.mkstemp(prefix=".SYSTEM-MANIFEST-", suffix=".tmp", dir=runtime)
    scratch, created = Path(temp_name), None
    def owned():
        try:
            info = scratch.lstat()
            return (created is not None and _plain_route(runtime) == route
                    and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and not getattr(info, "st_file_attributes", 0) & 0x400
                    and os.path.samestat(info, created))
        except OSError:
            return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            created = os.fstat(stream.fileno())
            json.dump(payload, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            completed = fingerprint(os.fstat(stream.fileno()))
        if not owned() or fingerprint(scratch.lstat()) != completed or target_identity() != original:
            raise OSError("manifest changed before replacement")
        os.replace(scratch, target)
        if _plain_route(runtime) != route or fingerprint(target.lstat())[:6] != completed[:6]:
            raise OSError("manifest changed after replacement")
    finally:
        if owned():
            scratch.unlink(missing_ok=True)
    return target


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kit-root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--runtime", default="runtime")
    args = ap.parse_args(argv)
    kit_root = Path(args.kit_root).expanduser()
    runtime = Path(args.runtime).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    try:
        target = write_manifest(kit_root, runtime)
    except (OSError, ValueError):
        print("SYSTEM_MANIFEST_HOLD reason=unsafe_or_unavailable_runtime")
        return 1
    print(f"SYSTEM_MANIFEST_WRITTEN path={target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
