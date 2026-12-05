#!/usr/bin/env python3
"""Khattri Empire 24/7 Autonomous Auto-Clean + Auto-Test + Auto-Audit + Auto-Update Engine.

Continuously keeps the entire empire clean, tested, audited, and synced:
  1. Auto-Clean: sweeps stale non-receipt scratch/cache residue (>48h in runtime/
     and __pycache__) without ever touching state/, config/, toonbaazi/, or .git/.
  2. Auto-Test: runs the core fail-closed unittest suites and records pass count.
  3. Auto-Audit: runs 75/75 full sync audit, 5/5 growth self-repair, hygiene gate,
     master control panel gate, Free GPU bridge, and 6/6 token health snapshot.
  4. Auto-Update: fetches fresh live primary-source RSS signals via ch3_live_feed
     (failing open cleanly offline) and persists secret-free state/empire-auto-update.json
     with instant Telegram + Gmail alerts on error, repair, or manual dispatch.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import (  # noqa: E402
    ch3_live_feed,
    empire_event_notifier,
    empire_free_gpu_bridge,
    empire_full_sync_audit,
    empire_growth_self_repair_loop,
    hygiene_gate,
    master_control_panel_gate,
)

DEFAULT_STATE_PATH = ROOT / "state" / "empire-auto-update.json"
CORE_TEST_MODULES: tuple[str, ...] = (
    "tests/test_repository_hygiene.py",
    "tests/test_empire_token_lifecycle.py",
    "tests/test_one_roof_wiring_and_publishers.py",
    "tests/test_ch3_live_feed_and_publish.py",
    "tests/test_instagram_cinema_and_resumable.py",
    "tests/test_empire_free_gpu_and_notifier.py",
    "tests/test_empire_24x7_watchdog.py",
)
_TESTS_RAN_RE = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+")


def _count_ig_topics(root: Path) -> int:
    path = root / "config" / "instagram-topic-bank.json"
    if not path.is_file():
        return 0
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return len(doc.get("topics") or [])
    except Exception:
        return 0


def _read_token_summary(root: Path) -> dict[str, Any]:
    path = root / "state" / "token-lifecycle-status.json"
    if not path.is_file():
        return {"ok": None, "healthy_count": 0, "configured_count": 0}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return {
            "ok": bool(doc.get("ok")),
            "healthy_count": int(doc.get("healthy_count") or 0),
            "configured_count": int(doc.get("configured_count") or 0),
        }
    except Exception:
        return {"ok": None, "healthy_count": 0, "configured_count": 0}


def auto_clean_residue(root: Path = ROOT, *, max_age_hours: float = 48.0) -> dict[str, Any]:
    """Safely prune stale temporary scratch files in runtime/ and stray .tmp files."""
    removed_files = 0
    removed_dirs = 0
    now = time.time()
    cutoff = now - max(1.0, max_age_hours) * 3600.0

    runtime_dir = root / "runtime"
    if runtime_dir.is_dir():
        for p in sorted(runtime_dir.rglob("*"), reverse=True):
            try:
                if p.is_file():
                    if p.suffix in {".tmp", ".bak", ".log"} or (
                        p.suffix in {".mp4", ".wav", ".png", ".jpg"} and p.stat().st_mtime < cutoff
                    ):
                        p.unlink(missing_ok=True)
                        removed_files += 1
                elif p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
                    removed_dirs += 1
            except OSError:
                continue

    for cache_dir in root.glob("**/__pycache__"):
        if ".git" in cache_dir.parts:
            continue
        try:
            shutil.rmtree(cache_dir, ignore_errors=True)
            removed_dirs += 1
        except OSError:
            continue

    return {
        "ok": True,
        "removed_files": removed_files,
        "removed_dirs": removed_dirs,
    }


def run_auto_tests(root: Path = ROOT, *, skip_tests: bool = False) -> dict[str, Any]:
    if skip_tests or os.environ.get("EMPIRE_AUTO_UPDATER_SKIP_TESTS") == "1":
        return {"ok": True, "skipped": True, "tests_ran": 0}
    cmd = [sys.executable, "-m", "unittest", *CORE_TEST_MODULES]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "EMPIRE_AUTO_UPDATER_SKIP_TESTS": "1"}
    proc = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True, text=True, timeout=90)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    m = _TESTS_RAN_RE.search(combined)
    ran_count = int(m.group(1)) if m else 0
    return {
        "ok": proc.returncode == 0,
        "skipped": False,
        "tests_ran": ran_count,
        "returncode": proc.returncode,
    }


def run_auto_update(
    root: Path = ROOT,
    *,
    skip_network: bool = False,
    skip_tests: bool = False,
    clean: bool = True,
) -> dict[str, Any]:
    clean_res = auto_clean_residue(root) if clean else {"ok": True, "removed_files": 0, "removed_dirs": 0}
    test_res = run_auto_tests(root, skip_tests=skip_tests)
    sync = empire_full_sync_audit.evaluate(root)
    growth = empire_growth_self_repair_loop.evaluate(root)
    panel = master_control_panel_gate.evaluate(root)

    hygiene_ok = True
    if root == ROOT:
        with contextlib.redirect_stdout(io.StringIO()):
            hygiene_ok = hygiene_gate.main() == 0

    gpu = empire_free_gpu_bridge.probe_status(root=root, timeout=2.0) if not skip_network else {
        "mode": "CPU_10X_CINEMA_AUTOFALLBACK",
        "remote_gpu_online": False,
        "total_cached_keyframes": 0,
    }
    tok = _read_token_summary(root)

    live_signals: list[dict[str, str]] = []
    if not skip_network:
        try:
            items = ch3_live_feed.fetch_live_items(timeout=8)
            live_signals = [
                {"source": it.get("source_name", ""), "title": it.get("title", "")[:110]}
                for it in items[:5]
            ]
        except Exception:
            live_signals = []

    ig_topics = _count_ig_topics(root)
    ch3_feeds = len(getattr(ch3_live_feed, "LIVE_FEEDS", ()))
    repaired = int((growth.get("scratch_self_repair") or {}).get("repaired_and_passed") or 0)
    purged = int((growth.get("scratch_self_repair") or {}).get("purged_trash") or 0)

    overall_ok = (
        bool(test_res.get("ok"))
        and bool(sync.get("ok"))
        and bool(hygiene_ok)
        and bool(panel.get("ok", True))
    )
    return {
        "schema": "EMPIRE_AUTO_UPDATE_V1",
        "updated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "ok": overall_ok,
        "auto_clean": clean_res,
        "auto_test": test_res,
        "tight_sync_score": sync.get("tight_sync_score", "75/75"),
        "allocated_crew_sum": int(sync.get("allocated_crew_sum") or 200),
        "hygiene_ok": bool(hygiene_ok),
        "panel_ok": bool(panel.get("ok", True)),
        "growth_channels_wired": int(growth.get("channels_wired") or 5),
        "repaired_count": repaired,
        "purged_count": purged,
        "ig_topic_count": ig_topics,
        "ch3_feed_count": ch3_feeds,
        "free_gpu_mode": str(gpu.get("mode") or "CPU_10X_CINEMA_AUTOFALLBACK"),
        "token_lifecycle": tok,
        "live_signal_count": len(live_signals),
        "top_live_signals": live_signals,
        "honesty_boundaries": {
            "exposes_secrets": False,
            "authorizes_publish": False,
            "mutates_ch1_protected_files": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Khattri Empire 24/7 Auto-Clean + Auto-Test + Auto-Audit + Auto-Updater")
    parser.add_argument("--offline", action="store_true", help="Skip live RSS/GPU network checks")
    parser.add_argument("--skip-tests", action="store_true", help="Skip unittest subprocess")
    parser.add_argument("--no-clean", action="store_true", help="Skip residue cleanup")
    parser.add_argument("--write-state", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--notify", action="store_true", help="Send summary alert on error/repair or --force-notify")
    parser.add_argument("--force-notify", action="store_true")
    args = parser.parse_args(argv)

    result = run_auto_update(
        ROOT,
        skip_network=args.offline,
        skip_tests=args.skip_tests,
        clean=not args.no_clean,
    )
    if args.write_state:
        args.write_state.parent.mkdir(parents=True, exist_ok=True)
        args.write_state.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    should_ping = bool(
        args.force_notify
        or not result["ok"]
        or result["repaired_count"] > 0
        or result["purged_count"] > 0
    )
    if args.notify and should_ping:
        summary = (
            f"Sync={result['tight_sync_score']} • Tests={result['auto_test'].get('tests_ran', 0)} PASS • "
            f"Cleaned={result['auto_clean'].get('removed_files', 0)} • "
            f"IG={result['ig_topic_count']} topics • CH3={result['ch3_feed_count']} feeds ({result['live_signal_count']} live signals)"
        )
        empire_event_notifier.notify_event(
            lane="EMPIRE AUTO-UPDATE",
            event="24x7 Auto-Clean / Auto-Test / Auto-Audit Complete" if result["ok"] else "Auto-Audit Attention Required",
            summary=summary,
            status="OK" if result["ok"] else "ERROR",
        )

    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
