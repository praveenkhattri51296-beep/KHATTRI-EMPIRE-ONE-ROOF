#!/usr/bin/env python3
"""Report fixed-drive capacity for the existing V1 scheduler.

The only output is its replaceable runtime receipt. No drive contents, old
logs, ledger archives, backups or keys are enumerated or read. Compression,
duplicate removal and cold routing are retired from unattended V1 operation.
A capacity observation is not approval to move or delete anything.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_STORAGE_POOL_V1"
REPORT_NAME = "storage-pool.json"
WINDOWS_POOL_DRIVES = ("C:", "D:", "E:", "F:", "G:")
DRIVE_FIXED = 3
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def clean_path_arg(raw: str) -> str:
    path = raw.strip().strip('"').strip()
    return path or "."


def _fixed_windows_roots(get_drive_type=None) -> list[str]:
    if get_drive_type is None:
        from ctypes import WinDLL, wintypes

        get_drive_type = WinDLL("kernel32", use_last_error=True).GetDriveTypeW
        get_drive_type.argtypes = (wintypes.LPCWSTR,)
        get_drive_type.restype = wintypes.UINT
    roots = [drive + "\\" for drive in WINDOWS_POOL_DRIVES]
    return [root for root in roots if get_drive_type(root) == DRIVE_FIXED]


def scan_drives() -> list[dict]:
    """Only collect capacity; no directory listing or network-mapped roots."""
    try:
        roots = _fixed_windows_roots() if sys.platform == "win32" else ["/"]
    except (OSError, AttributeError, ImportError):
        return []
    drives = []
    for root in roots:
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        if usage.total > 0 and 0 <= usage.free <= usage.total:
            drives.append({
                "device": root.rstrip("\\") if sys.platform == "win32" else root,
                "free_bytes": usage.free,
                "total_bytes": usage.total,
                "free_mb": round(usage.free / (1024 ** 2), 1),
                "total_mb": round(usage.total / (1024 ** 2), 1),
                "pct_free": round(100.0 * usage.free / usage.total, 1),
            })
    return drives


def pick_freest(drives: list[dict], current_device: str) -> dict | None:
    current = current_device.upper().rstrip("\\/")
    candidates = [row for row in drives if row["device"] in WINDOWS_POOL_DRIVES and row["device"] != current]
    return min(candidates, key=lambda row: (-row["free_bytes"], row["device"]), default=None)


def build_report(runtime: Path) -> dict:
    drives = scan_drives()
    current = runtime.absolute().drive.upper() if sys.platform == "win32" else "/"
    capacity_observed = any(row["device"] == current for row in drives)
    freest = pick_freest(drives, current)
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": "ok" if capacity_observed else "capacity_unavailable",
        "mode": "capacity_only",
        "capacity_scope": "windows_fixed_pool" if sys.platform == "win32" else "non_windows_root_only",
        "drives": drives,
        "current_device": current,
        "freest_pool_drive": freest["device"] if freest else None,
        "cold_target": None,
        "retention": {"compressed": 0, "deduped": 0, "skip_reasons": {"history_preserved": 1}},
        "routing": {"moved": 0, "skip_reasons": {"history_preserved": 1}},
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def _plain(info: os.stat_result, kind) -> bool:
    return kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & REPARSE_POINT


def _write_receipt(runtime: Path, report: dict) -> None:
    # Never follow a redirected runtime tree, target or pre-created temp name.
    if not all(_plain(path.lstat(), stat.S_ISDIR) for path in runtime.parents):
        raise OSError("runtime_parent_unconfirmed")
    runtime.mkdir(exist_ok=True)
    if not _plain(runtime.lstat(), stat.S_ISDIR):
        raise OSError("runtime_unconfirmed")
    target = runtime / REPORT_NAME
    try:
        info = target.lstat()
        if not _plain(info, stat.S_ISREG) or info.st_nlink != 1:
            raise OSError("report_target_unconfirmed")
    except FileNotFoundError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".storage-pool-", suffix=".tmp", dir=runtime)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kit-root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--runtime", default="runtime")
    args = ap.parse_args(argv)
    kit = Path(clean_path_arg(args.kit_root)).expanduser().absolute()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    runtime = runtime if runtime.is_absolute() else kit / runtime
    if ".." in runtime.parts or str(runtime).startswith("\\\\") or runtime != kit / "runtime":
        print("STORAGE_POOL_HOLD reason=runtime_route_unconfirmed", flush=True)
        return 2
    report = build_report(runtime)
    try:
        _write_receipt(runtime, report)
    except OSError:
        print("STORAGE_POOL_HOLD reason=report_write_unconfirmed", flush=True)
        return 2
    if report["state"] != "ok":
        print("STORAGE_POOL_HOLD reason=capacity_unavailable history_actions=0", flush=True)
        return 2
    print(f"STORAGE_POOL_OK mode=capacity_only drives={len(report['drives'])} history_actions=0", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
