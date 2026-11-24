#!/usr/bin/env python3
"""Write a secret-free cross-agent snapshot of kit identity and runtime health."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_SYSTEM_MANIFEST_V1"
DRIVE_IDS = {
    "kit_update_source": "1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0",
    "runtime_mirror": "1uHhr6rudqBtoHv7LlWy46UWLcED37s1F",
}
GITHUB_REPOSITORY = "https://github.com/praveenkhattri51296-beep/youtube-uploader"


def _json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def build_manifest(kit_root: Path, runtime: Path) -> dict:
    version = _json(kit_root / "VERSION.json")
    heartbeat = _json(runtime / "heartbeat.json")
    scheduler = _json(runtime / "scheduler-status.json")
    nightly = _json(runtime / "nightly-status.json")
    updater = _json(runtime / "auto-updater-status.json")
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "system": {
            "kit_version": version.get("version"),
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
            "heartbeat_ok": heartbeat.get("ok"),
            "heartbeat_utc": heartbeat.get("utc") or heartbeat.get("timestamp"),
            "scheduler_tick_utc": scheduler.get("tick_utc"),
            "scheduler_jobs": sorted((scheduler.get("jobs") or {}).keys()),
            "nightly_health": (nightly.get("health") or {}).get("state") if isinstance(nightly.get("health"), dict) else nightly.get("health_state"),
            "updater_version": updater.get("current_version"),
        },
    }


def write_manifest(kit_root: Path, runtime: Path) -> Path:
    runtime.mkdir(parents=True, exist_ok=True)
    target = runtime / "SYSTEM-MANIFEST.json"
    payload = build_manifest(kit_root, runtime)
    fd, temp_name = tempfile.mkstemp(prefix=".SYSTEM-MANIFEST-", suffix=".tmp", dir=runtime)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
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
    target = write_manifest(kit_root, runtime)
    print(f"SYSTEM_MANIFEST_WRITTEN path={target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
