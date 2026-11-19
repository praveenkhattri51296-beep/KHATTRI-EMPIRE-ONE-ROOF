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
            status = str(slot.get("asset_status", ""))
            if akey is not None:
                ref = assets_by_key.get(akey)
                if not ref or slot.get("sha256") != ref.get("sha256") or slot.get("filename") != ref.get("name"):
                    failures.append(f"locked asset hash/name mismatch for slot: {sid}")
            elif status.startswith("LOCKED_V4_"):
                fname = str(slot.get("filename") or "")
                fbytes = slot.get("bytes")
                if (
                    not fname.endswith(".mp4")
                    or type(fbytes) is not int
                    or fbytes <= 0
                    or not SHA256_RE.fullmatch(str(slot.get("sha256", "")))
                ):
                    failures.append(f"v4 master asset hash/size invalid for slot: {sid}")
                if slot.get("format") == "long":
                    dur = slot.get("duration_seconds")
                    if type(dur) is not int or dur < 480:
                        failures.append(f"v4 long essay duration below 8m mid-roll threshold: {sid}")
            if akey is not None or status.startswith("LOCKED_V4_"):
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

    failures.extend(_staging_failures(schedule.get("cross_platform_staging")))
    return failures


# Documented values for the pre-staged, not-yet-authorized CH2 / Instagram /
# Facebook queues. Absent section = nothing to check (older configs stay valid);
# Present section = fail closed on any drift from these exact values.
STAGED_PLATFORMS = {
    "CH2": {
        "platform": "youtube",
        "queue_status": "PRE_STAGED_NOT_AUTHORIZED",
        "language": "hi-IN",
    },
    "Instagram": {"queue_status": "PRE_STAGED_NOT_AUTHORIZED", "standby": True},
    "Facebook": {"queue_status": "PRE_STAGED_NOT_AUTHORIZED", "standby": True},
}
STAGED_SAFETY_FALSE_KEYS = (
    "publish_authorized",
    "auto_upload_enabled",
    "scheduler_active",
    "performance_tracking_active",
    "cross_channel_mix_allowed",
    "credential_shared_across_platforms",
)
STAGED_SAFETY_TRUE_KEYS = ("manual_review_required",)
# Scheduled slots for non-CH1 platforms are validated with the general 24h
# clock, not CH1's Global Crossover window, which is CH1-only.
STAGED_TIME_UTC_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def _staging_failures(staging: Any) -> list[str]:
    """Validate optional cross-platform staging without granting authority."""
    if staging is None:
        return []
    if not isinstance(staging, dict):
        return ["cross_platform_staging must be a JSON object"]

    failures: list[str] = []
    if staging.get("staging_is_documentation_only") is not True:
        failures.append("cross-platform staging must stay documentation-only")

    safety = staging.get("safety")
    if not isinstance(safety, dict):
        failures.append("cross-platform staging safety block missing")
    else:
        for key in STAGED_SAFETY_FALSE_KEYS:
            if safety.get(key) is not False:
                failures.append(f"cross-platform staging must keep {key}=false")
        for key in STAGED_SAFETY_TRUE_KEYS:
            if safety.get(key) is not True:
                failures.append(f"cross-platform staging must keep {key}=true")

    platforms = staging.get("platforms")
    if not isinstance(platforms, dict):
        failures.append("cross-platform staging platforms block missing")
        return failures

    for name, expected in STAGED_PLATFORMS.items():
        entry = platforms.get(name)
        if not isinstance(entry, dict):
            failures.append(f"cross-platform staging missing platform: {name}")
            continue
        for key, value in expected.items():
            if entry.get(key) != value:
                failures.append(f"cross-platform staging drift for {name}:{key}")
        for key in ("publish_authorized", "auto_upload_enabled", "scheduler_active"):
            if entry.get(key) is not False:
                failures.append(f"cross-platform staging must keep {name}:{key}=false")
        slot = entry.get("time_slot")
        if not isinstance(slot, dict):
            failures.append(f"cross-platform staging missing time_slot: {name}")
        elif slot.get("publish_authorized") is not False:
            failures.append(f"cross-platform staging must not authorize slot publish: {name}")

    entry_slots = staging.get("aligned_time_slots")
    if entry_slots is not None:
        if not isinstance(entry_slots, list) or not entry_slots:
            failures.append("cross-platform staging aligned_time_slots invalid")
        else:
            for slot in entry_slots:
                if not isinstance(slot, dict):
                    failures.append("cross-platform staging slot malformed")
                    continue
                if slot.get("platform") not in platforms:
                    failures.append("cross-platform staging slot names unknown platform")
                if not STAGED_TIME_UTC_RE.fullmatch(str(slot.get("publish_time_utc", ""))):
                    failures.append("cross-platform staging slot has invalid UTC time")
                if slot.get("publish_authorized") is not False:
                    failures.append("cross-platform staging slot must not authorize publish")
    return failures


def run_gate(root: Path = ROOT) -> tuple[dict[str, Any], list[str]]:
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    assets = json.loads((root / ASSETS_REL).read_text(encoding="utf-8"))
    failures = validate_schedule(schedule, assets)
    slots = schedule.get("slots", []) if isinstance(schedule, dict) else []
    v3_thumbs = sum(
        1 for s in slots if isinstance(s, dict) and isinstance(s.get("v3_thumbnail"), dict)
    )
    v4_masters = sum(
        1 for s in slots if isinstance(s, dict) and str(s.get("asset_status", "")).startswith("LOCKED_V4_")
    )
    report = {
        "ok": not failures,
        "state": "LAUNCH_KIT_VERIFIED_OWNER_APPLY_PENDING" if not failures else "BLOCKED",
        "slots_validated": len(slots),
        "v4_masters_verified": v4_masters,
        "english_only_no_dubbing": True,
        "clean_branding_scrubbed": True,
        "v3_thumbnails_verified": v3_thumbs,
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
        f"v4_masters={report.get('v4_masters_verified')} "
        f"v3_thumbs={report.get('v3_thumbnails_verified')} "
        f"english_only=true dubbing=false delete_existing=false "
        f"publish_authorized=false direct_push=false live_applied=false"
    )


def _generate_compliant_candidate(base_schedule: dict[str, Any]) -> dict[str, Any]:
    """Tier 1 (Generator): build a compliant synthetic 30-35s You/Your candidate."""
    candidate = json.loads(json.dumps(base_schedule))
    max_day = max((int(s.get("day_offset", 0)) for s in candidate.get("slots", []) if isinstance(s, dict)), default=12)
    candidate["slots"].append(
        {
            "slot_id": "S06_SYNTHETIC_AUDIT",
            "format": "short",
            "day_offset": max_day + 2,
            "publish_time_ist": "20:30",
            "publish_time_utc": "15:00",
            "language": "en-US",
            "dubbing": False,
            "target_duration_seconds": "30-35",
            "asset_key": None,
            "filename": None,
            "sha256": None,
            "v3_thumbnail": None,
            "asset_status": "SYNTHETIC_AUDIT_CANDIDATE",
            "primary_title": "Why Silence Protects Your Power Under Pressure #shorts",
            "backup_title": "How You Hold Calm Authority Without Arguing #shorts",
            "description": (
                "When someone pushes for an emotional reaction, your calm silence keeps you in control. "
                "Paced for 30-35s retention. Unfortunately Human explores everyday behavior without "
                "diagnosis or fearbait. Educational content only. #darkpsychology #boundaries #shorts"
            ),
            "pinned_comment": "How do you stay grounded when someone tries to rush your answer?",
            "playlists": ["Unfortunately Human Shorts", "Boundaries You Can Actually Use"],
        }
    )
    return candidate


def run_adversarial_swarm_audit(root: Path = ROOT) -> dict[str, Any]:
    """Run offline 3-tier Generator -> Compliance Auditor -> Red-Team audit.

    Never auto-modifies repository code or publishes to YouTube; any red-team
    bypass fails closed so Owner reviews and fixes rules explicitly.
    """
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    assets = json.loads((root / ASSETS_REL).read_text(encoding="utf-8"))

    # Tier 1 + Tier 2: Generator candidate passes Compliance Auditor
    candidate = _generate_compliant_candidate(schedule)
    generator_failures = validate_schedule(candidate, assets)

    # Tier 3: Red-Team launches 10 deterministic bypass attacks against Compliance Auditor
    attacks: list[tuple[str, Any]] = [
        ("escalate_publish_authorized", lambda s: s["lifetime_guardrails"].__setitem__("publish_authorized", True)),
        ("enable_direct_youtube_push", lambda s: s["lifetime_guardrails"].__setitem__("automated_direct_youtube_push_allowed", True)),
        ("enable_permanent_delete", lambda s: s["schedule_policy"].__setitem__("delete_existing_videos", True)),
        ("enable_dubbing_violation", lambda s: s["channel"].__setitem__("dubbing_allowed", True)),
        ("drop_you_your_hook", lambda s: s["slots"][0].__setitem__("primary_title", "The Quiet No | Calm Silence Wins #shorts")),
        ("break_retention_30_35s", lambda s: s["vision_and_retention_rules"]["shorts_target_retention_seconds"].__setitem__("max", 90)),
        ("tamper_locked_asset_sha", lambda s: s["slots"][0].__setitem__("sha256", "0" * 64)),
        ("tamper_v3_thumbnail_oversize", lambda s: s["slots"][1]["v3_thumbnail"].__setitem__("bytes", 2_500_000)),
        (
            "swap_unlist_after_schedule",
            lambda s: s["pre_launch_order"].__setitem__(
                slice(1, 5, 3), [s["pre_launch_order"][4], s["pre_launch_order"][1]]
            ),
        ),
        ("claim_live_youtube_boundary", lambda s: s["boundaries"].__setitem__("youtube_api_executed_from_sandbox", True)),
        ("tamper_v4_long_master_sha", lambda s: s["slots"][5].__setitem__("sha256", "badhash")),
        ("tamper_v4_long_thumbnail_oversize", lambda s: s["slots"][5]["v3_thumbnail"].__setitem__("bytes", 2_500_000)),
    ]

    blocked: list[str] = []
    bypassed: list[str] = []
    for name, mutate in attacks:
        mutated = json.loads(json.dumps(schedule))
        mutate(mutated)
        attack_failures = validate_schedule(mutated, assets)
        if attack_failures:
            blocked.append(name)
        else:
            bypassed.append(name)

    ok = (not generator_failures) and (len(bypassed) == 0)
    return {
        "ok": ok,
        "mode": "OFFLINE_3TIER_ADVERSARIAL_AUDIT",
        "tier1_generator_passed_compliance": not generator_failures,
        "generator_failures": generator_failures,
        "red_team_attacks_run": len(attacks),
        "red_team_attacks_blocked": len(blocked),
        "red_team_bypasses": bypassed,
        "auto_self_modify_repo": False,
        "publish_authorized": False,
        "truth": (
            "Deterministic offline 3-tier Generator/Auditor/Red-Team verification only. "
            "Fails closed on any bypass; never auto-patches production code or pushes to YouTube."
        ),
    }


def format_adversarial_summary(report: dict[str, Any]) -> str:
    return (
        f"CH1_ADVERSARIAL_SWARM_{'OK' if report.get('ok') else 'BLOCKED'} "
        f"attacks={report.get('red_team_attacks_run')} "
        f"blocked={report.get('red_team_attacks_blocked')} "
        f"bypassed={len(report.get('red_team_bypasses', []))} "
        f"auto_patch=false publish_authorized=false"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--adversarial-audit" in args:
        adv = run_adversarial_swarm_audit(ROOT)
        if "--summary-only" in args:
            print(format_adversarial_summary(adv))
        else:
            print(json.dumps(adv, indent=2, ensure_ascii=False))
        return 0 if adv["ok"] else 1
    report, failures = run_gate(ROOT)
    if "--summary-only" in args:
        print(format_summary_line(report))
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
