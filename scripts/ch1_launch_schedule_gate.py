#!/usr/bin/env python3
"""Fail-closed validator for CH1 live YouTube setup, unlist & schedule config."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE_REL = Path("config/ch1-youtube-launch-schedule.json")
ASSETS_REL = Path("config/ch1-selected-assets.json")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
TIME_UTC_RE = re.compile(r"^(14:[0-5][0-9]|15:[0-5][0-9]|16:[0-3][0-9])$")
EXPECTED_ORDER_IDS = [
    "verify_channel_and_backup_current_branding",
    "unlist_legacy_offbrand_videos",
    "apply_clean_dp_banner_about_playlists",
    "complete_rights_and_playback_qc",
    "schedule_prime_time_uploads",
]


def validate_schedule(schedule: dict[str, Any], selected_assets: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if not isinstance(schedule, dict):
        return ["schedule config must be a JSON object"]

    ch = schedule.get("channel")
    if not isinstance(ch, dict):
        failures.append("channel section missing")
    else:
        if ch.get("name") != "Unfortunately Human" or ch.get("handle") != "@unfortunatelyhuman_":
            failures.append("ch1 channel identity drift")
        if ch.get("language") != "en-US" or ch.get("dubbing_allowed") is not False or ch.get("translated_captions_allowed") is not False:
            failures.append("ch1 english-only no-dubbing rule drift")

    branding = schedule.get("clean_branding_derivatives")
    if not isinstance(branding, dict) or branding.get("originals_untouched") is not True:
        failures.append("branding originals_untouched must be true")
    else:
        dp = branding.get("profile_dp")
        bn = branding.get("channel_banner")
        if not isinstance(dp, dict) or dp.get("width") != 800 or dp.get("height") != 800 or dp.get("metadata_scrubbed") is not True or not SHA256_RE.fullmatch(str(dp.get("sha256", ""))):
            failures.append("clean dp specification invalid")
        if not isinstance(bn, dict) or bn.get("width") != 2560 or bn.get("height") != 1440 or bn.get("metadata_scrubbed") is not True or not SHA256_RE.fullmatch(str(bn.get("sha256", ""))):
            failures.append("clean banner specification invalid")

    steps = schedule.get("pre_launch_order")
    if not isinstance(steps, list) or not (
        [s.get("order") for s in steps if isinstance(s, dict)] == list(range(1, len(EXPECTED_ORDER_IDS) + 1))
        and [s.get("id") for s in steps if isinstance(s, dict)] == EXPECTED_ORDER_IDS
        and all(isinstance(s, dict) and s.get("automatic_from_sandbox") is False for s in steps)
    ):
        failures.append("pre_launch_order unlist-before-schedule sequence drift")

    policy = schedule.get("schedule_policy")
    if not isinstance(policy, dict) or policy.get("delete_existing_videos") is not False or policy.get("unlist_legacy_videos_before_schedule") is not True:
        failures.append("schedule policy delete/unlist safety drift")

    assets_by_key = {
        a["key"]: a for a in selected_assets.get("assets", []) if isinstance(a, dict) and "key" in a
    }
    slots = schedule.get("slots")
    if not isinstance(slots, list) or len(slots) < 5:
        failures.append("expected at least 5 scheduled slots")
    else:
        seen_ids: set[str] = set()
        seen_titles: set[str] = set()
        prev_day = 0
        for slot in slots:
            if not isinstance(slot, dict):
                failures.append("malformed slot entry")
                continue
            sid = str(slot.get("slot_id", ""))
            if not sid or sid in seen_ids:
                failures.append(f"duplicate or missing slot_id: {sid}")
            seen_ids.add(sid)
            if slot.get("language") != "en-US" or slot.get("dubbing") is not False:
                failures.append(f"slot violates english-only no-dubbing rule: {sid}")
            if not TIME_UTC_RE.fullmatch(str(slot.get("publish_time_utc", ""))):
                failures.append(f"slot outside global prime-time UTC window: {sid}")
            day = slot.get("day_offset")
            if type(day) is not int or day <= prev_day:
                failures.append(f"slot day_offset not strictly increasing: {sid}")
            else:
                prev_day = day
            title = str(slot.get("primary_title", "")).strip()
            backup = str(slot.get("backup_title", "")).strip()
            pinned = str(slot.get("pinned_comment", "")).strip()
            if not title or not backup or title == backup or title in seen_titles or not pinned:
                failures.append(f"slot packaging incomplete or duplicate: {sid}")
            seen_titles.add(title)
            akey = slot.get("asset_key")
            if akey is not None:
                ref = assets_by_key.get(akey)
                if not ref or slot.get("sha256") != ref.get("sha256") or slot.get("filename") != ref.get("name"):
                    failures.append(f"locked asset hash/name mismatch for slot: {sid}")

    boundaries = schedule.get("boundaries")
    if not isinstance(boundaries, dict) or not boundaries or not all(v is False for v in boundaries.values()):
        failures.append("schedule boundary overclaim detected")

    return failures


def run_gate(root: Path = ROOT) -> tuple[dict[str, Any], list[str]]:
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    assets = json.loads((root / ASSETS_REL).read_text(encoding="utf-8"))
    failures = validate_schedule(schedule, assets)
    report = {
        "ok": not failures,
        "state": "LAUNCH_KIT_VERIFIED_OWNER_APPLY_PENDING" if not failures else "BLOCKED",
        "slots_validated": len(schedule.get("slots", [])) if isinstance(schedule, dict) else 0,
        "english_only_no_dubbing": True,
        "clean_branding_scrubbed": True,
        "delete_existing_videos": False,
        "youtube_applied_live": False,
        "failures": failures,
    }
    return report, failures


def format_summary_line(report: dict[str, Any]) -> str:
    return (
        f"CH1_LAUNCH_KIT_{'OK' if report.get('ok') else 'BLOCKED'} "
        f"slots={report.get('slots_validated')} "
        f"english_only=true dubbing=false delete_existing=false live_applied=false"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    report, failures = run_gate(ROOT)
    if "--summary-only" in args:
        print(format_summary_line(report))
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
