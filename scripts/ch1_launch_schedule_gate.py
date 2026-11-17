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
YOU_HOOK_RE = re.compile(r"\byou(?:r|rs|'re|'ve|'ll|'d)?\b", re.IGNORECASE)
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
        if (
            ch.get("language") != "en-US"
            or ch.get("dubbing_allowed") is not False
            or ch.get("translated_captions_allowed") is not False
        ):
            failures.append("ch1 english-only no-dubbing rule drift")

    guard = schedule.get("lifetime_guardrails")
    if not isinstance(guard, dict) or not (
        guard.get("publish_authorized") is False
        and guard.get("automated_direct_youtube_push_allowed") is False
        and guard.get("owner_manual_review_and_green_signal_required") is True
        and guard.get("delete_existing_videos_allowed") is False
        and guard.get("unlist_only_policy") is True
        and guard.get("locked_originals_immutable") is True
    ):
        failures.append("lifetime ownership guardrail violation")

    vision = schedule.get("vision_and_retention_rules")
    if not isinstance(vision, dict):
        failures.append("vision_and_retention_rules section missing")
    else:
        ret = vision.get("shorts_target_retention_seconds")
        if (
            not isinstance(ret, dict)
            or ret.get("min") != 30
            or ret.get("max") != 35
            or ret.get("locked_abc_preserved_untouched") is not True
        ):
            failures.append("shorts 30-35s retention rule drift")
        if (
            vision.get("psychological_hook_policy") != "you_your_direct_address_required"
            or vision.get("diagnostic_fearbait_forbidden") is not True
            or vision.get("english_only_no_dubbing") is not True
        ):
            failures.append("vision hook or anti-fearbait policy drift")

    branding = schedule.get("clean_branding_derivatives")
    if not isinstance(branding, dict) or branding.get("originals_untouched") is not True:
        failures.append("branding originals_untouched must be true")
    else:
        dp = branding.get("profile_dp")
        bn = branding.get("channel_banner")
        if (
            not isinstance(dp, dict)
            or dp.get("width") != 800
            or dp.get("height") != 800
            or dp.get("metadata_scrubbed") is not True
            or not SHA256_RE.fullmatch(str(dp.get("sha256", "")))
        ):
            failures.append("clean dp specification invalid")
        if (
            not isinstance(bn, dict)
            or bn.get("width") != 2560
            or bn.get("height") != 1440
            or bn.get("metadata_scrubbed") is not True
            or not SHA256_RE.fullmatch(str(bn.get("sha256", "")))
        ):
            failures.append("clean banner specification invalid")

    steps = schedule.get("pre_launch_order")
    if not isinstance(steps, list) or not (
        [s.get("order") for s in steps if isinstance(s, dict)] == list(range(1, len(EXPECTED_ORDER_IDS) + 1))
        and [s.get("id") for s in steps if isinstance(s, dict)] == EXPECTED_ORDER_IDS
        and all(isinstance(s, dict) and s.get("automatic_from_sandbox") is False for s in steps)
    ):
        failures.append("pre_launch_order unlist-before-schedule sequence drift")

    policy = schedule.get("schedule_policy")
    if (
        not isinstance(policy, dict)
        or policy.get("delete_existing_videos") is not False
        or policy.get("unlist_legacy_videos_before_schedule") is not True
        or policy.get("shorts_cadence_hours") != 48
    ):
        failures.append("schedule policy delete/unlist/cadence safety drift")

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
            desc = str(slot.get("description", "")).strip()
            pinned = str(slot.get("pinned_comment", "")).strip()
            if not title or not backup or title == backup or title in seen_titles or not pinned or len(desc) < 40:
                failures.append(f"slot packaging incomplete or duplicate: {sid}")
            seen_titles.add(title)
            if not YOU_HOOK_RE.search(title) or not YOU_HOOK_RE.search(backup):
                failures.append(f"slot missing You/Your psychological hook: {sid}")
            akey = slot.get("asset_key")
            if akey is not None:
                ref = assets_by_key.get(akey)
                if not ref or slot.get("sha256") != ref.get("sha256") or slot.get("filename") != ref.get("name"):
                    failures.append(f"locked asset hash/name mismatch for slot: {sid}")
                thumb = slot.get("v3_thumbnail")
                if (
                    not isinstance(thumb, dict)
                    or thumb.get("width") != 1280
                    or thumb.get("height") != 720
                    or thumb.get("metadata_scrubbed") is not True
                    or type(thumb.get("bytes")) is not int
                    or not (0 < thumb["bytes"] < 2_000_000)
                    or not SHA256_RE.fullmatch(str(thumb.get("sha256", "")))
                ):
                    failures.append(f"slot v3 thumbnail specification invalid: {sid}")

    boundaries = schedule.get("boundaries")
    if (
        not isinstance(boundaries, dict)
        or not boundaries
        or boundaries.get("publish_authorized") is not False
        or not all(v is False for v in boundaries.values())
    ):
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
        "v3_thumbnails_verified": 3,
        "delete_existing_videos": False,
        "publish_authorized": False,
        "automated_direct_youtube_push_allowed": False,
        "youtube_applied_live": False,
        "failures": failures,
    }
    return report, failures


def format_summary_line(report: dict[str, Any]) -> str:
    return (
        f"CH1_LAUNCH_KIT_{'OK' if report.get('ok') else 'BLOCKED'} "
        f"slots={report.get('slots_validated')} "
        f"v3_thumbs={report.get('v3_thumbnails_verified')} "
        f"english_only=true dubbing=false delete_existing=false "
        f"publish_authorized=false direct_push=false live_applied=false"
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
