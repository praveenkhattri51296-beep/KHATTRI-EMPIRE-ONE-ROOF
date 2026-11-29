#!/usr/bin/env python3
"""Fail-closed validator for CH1 live YouTube setup, unlist & schedule config."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE_REL = Path("config/ch1-youtube-launch-schedule.json")
ASSETS_REL = Path("config/ch1-selected-assets.json")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
TIME_UTC_RE = re.compile(r"^(14:[0-5][0-9]|15:[0-5][0-9]|16:[0-3][0-9])$")
CLOCK_RE = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
SLOT_ID_RE = re.compile(r"[A-Z0-9][A-Z0-9_]{0,63}")
IST_ZONE = "Asia/Kolkata"
IST_OFFSET_MINUTES = 5 * 60 + 30
YOU_HOOK_RE = re.compile(r"\byou(?:r|rs|'re|'ve|'ll|'d)?\b", re.IGNORECASE)
# Owner's own banned-copy class: no diagnostic or fear-based claims in the
# packaging a viewer reads. Only a NEGATIVE claim is refused; the same words are
# legitimate inside a disclaimer ("without armchair diagnosis", "no diagnosis"),
# so a negator immediately before the term exempts it. A bare "you have X" and
# an affirmative diagnosis are still caught.
FEARBAIT_TERMS = (
    "disorder", "disease", "syndrome", "narcissis", "psychopath", "sociopath",
    "mental illness", "cure your", "trauma response", "diagnos",
    "toxic person",
)
# Only real negations exempt a term. "avoid the toxic person" is itself the
# label we refuse, so "avoid" is deliberately NOT here.
FEARBAIT_NEGATORS = frozenset({"no", "not", "never", "without", "anti"})
# Words that may sit between a negator and the term: "without armchair diagnosis".
FEARBAIT_FILLER = frozenset({
    "armchair", "any", "the", "a", "an", "cheap", "fake", "false", "quick",
    "instant", "lazy", "pop", "self", "internet", "amateur",
})


def fearbait_terms(text: str) -> set[str]:
    """Return the banned diagnostic terms that appear as an ASSERTION in `text`.

    A term counts only when it is not negated. The negator may sit up to two
    short filler words earlier, because "without armchair diagnosis" is a
    disclaimer and "get a diagnosis" is a claim. This is deliberately a small,
    readable rule rather than one clever regex: the earlier regex version
    inverted the check and flagged the disclaimers instead of the claims.
    """
    if not isinstance(text, str) or not text:
        return set()
    words = re.findall(r"[a-z']+", text.casefold())
    hit: set[str] = set()
    for term in FEARBAIT_TERMS:
        term_words = term.split()
        n = len(term_words)
        for i in range(len(words) - n + 1):
            # the last term word is a stem: "diagnos" must also catch "diagnosis"
            window = words[i:i + n]
            if window[:-1] != term_words[:-1]:
                continue
            if not window[-1].startswith(term_words[-1]):
                continue
            # look back up to 3 tokens for a negator, skipping filler words
            negated = False
            for back in range(1, 4):
                j = i - back
                if j < 0:
                    break
                token = words[j]
                if token in FEARBAIT_NEGATORS:
                    negated = True
                    break
                if token not in FEARBAIT_FILLER:
                    break
            if not negated:
                hit.add(term)
    return hit


FEARBAIT_YOU_HAVE_RE = re.compile(r"\byou\s+have\s+[a-z]", re.IGNORECASE)
EXPECTED_ORDER_IDS = [
    "verify_channel_and_backup_current_branding",
    "unlist_legacy_offbrand_videos",
    "apply_clean_dp_banner_about_playlists",
    "complete_rights_and_playback_qc",
    "schedule_prime_time_uploads",
]


def _deny_all_slot_consent(slot_id: str) -> bool:
    """Fail-closed default consent verifier: nothing derives publish authority."""
    return False


def _ist_clock(utc_clock: Any) -> str | None:
    """Convert the declared UTC minute-of-day, not the host's local clock."""
    if not isinstance(utc_clock, str) or not CLOCK_RE.fullmatch(utc_clock):
        return None
    hour, minute = map(int, utc_clock.split(":"))
    hours, minutes = divmod((hour * 60 + minute + IST_OFFSET_MINUTES) % (24 * 60), 60)
    return f"{hours:02d}:{minutes:02d}"


def _matching_clocks(utc_clock: Any, ist_clock: Any) -> bool:
    converted = _ist_clock(utc_clock)
    return converted is not None and converted == ist_clock


def validate_schedule(
    schedule: dict[str, Any],
    selected_assets: dict[str, Any],
    *,
    slot_consent_verifier: Any = None,
) -> list[str]:
    """Validate the committed schedule config.

    ``slot_consent_verifier`` is an optional callable ``(slot_id) -> bool`` that
    witnesses gate-derived publish consent for ONE slot. When it is not supplied
    (CI, red team, default) every slot is treated as unverified, so a slot that
    claims ``publish_authorized: true`` fails closed.
    """
    verify = slot_consent_verifier if callable(slot_consent_verifier) else _deny_all_slot_consent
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
        # Project-wide declarations cannot authorize a slot. Exact per-slot
        # consent and the existing execution locks remain separate requirements.
        guard.get("publish_authority") == "gate_derived_per_slot"
        and guard.get("publish_authorized") in (None, False)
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
    if not isinstance(policy, dict) or policy.get("timezone_display") != IST_ZONE:
        failures.append("schedule display timezone must be Asia/Kolkata")

    # A last-row-wins asset map can conceal conflicting locked originals.
    assets_by_key = {}
    asset_rows = selected_assets.get("assets") if isinstance(selected_assets, dict) else None
    if not isinstance(asset_rows, list):
        failures.append("selected asset collection must be a list")
        asset_rows = []
    for asset in asset_rows:
        key = asset.get("key") if isinstance(asset, dict) else None
        if not isinstance(key, str) or not key.strip() or key in assets_by_key:
            failures.append("ambiguous selected asset identity")
            continue
        assets_by_key[key] = asset
    slots = schedule.get("slots")
    seen_ids: set[str] = set()
    if not isinstance(slots, list) or len(slots) < 5:
        failures.append("expected at least 5 scheduled slots")
    else:
        seen_titles: set[str] = set()
        seen_thumbnail_sha: dict[str, str] = {}
        prev_day = 0
        for slot in slots:
            if not isinstance(slot, dict):
                failures.append("malformed slot entry")
                continue
            sid = slot.get("slot_id")
            if not isinstance(sid, str) or not SLOT_ID_RE.fullmatch(sid):
                failures.append("slot_id must be a canonical nonempty ID")
                continue
            if sid in seen_ids:
                failures.append(f"duplicate or missing slot_id: {sid}")
                continue
            seen_ids.add(sid)
            slot_flag = slot.get("publish_authorized")
            if type(slot_flag) is not bool:
                failures.append(f"slot publish_authorized must be an explicit boolean: {sid}")
            elif slot_flag and verify(sid) is not True:
                failures.append(f"slot publish_authorized claims a green gate with no verified owner consent: {sid}")
            if slot.get("language") != "en-US" or slot.get("dubbing") is not False:
                failures.append(f"slot violates english-only no-dubbing rule: {sid}")
            if not TIME_UTC_RE.fullmatch(str(slot.get("publish_time_utc", ""))):
                failures.append(f"slot outside global prime-time UTC window: {sid}")
            if not _matching_clocks(slot.get("publish_time_utc"), slot.get("publish_time_ist")):
                failures.append(f"slot UTC and Asia/Kolkata times disagree: {sid}")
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
                ref = assets_by_key.get(akey) if isinstance(akey, str) else None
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
                else:
                    thumb_sha = str(thumb["sha256"])
                    earlier = seen_thumbnail_sha.get(thumb_sha)
                    if earlier is None:
                        seen_thumbnail_sha[thumb_sha] = sid
                    else:
                        failures.append(
                            f"duplicate thumbnail digest shared by {earlier} and {sid}")
            # RULE 11 support: the owner banned diagnostic fearbait in packaging,
            # so the hook and pinned comment are screened for it, not just the
            # boolean policy flag in vision_and_retention_rules.
            for field_name, field_value in (("primary_title", title),
                                            ("backup_title", backup),
                                            ("description", desc),
                                            ("pinned_comment", pinned)):
                if fearbait_terms(field_value) or FEARBAIT_YOU_HAVE_RE.search(field_value):
                    failures.append(
                        f"diagnostic fearbait term in {field_name} for slot: {sid}")

    boundaries = schedule.get("boundaries")
    if (
        not isinstance(boundaries, dict)
        or not boundaries
        or "publish_authorized" in boundaries
        or not all(v is False for v in boundaries.values())
    ):
        failures.append("schedule boundary overclaim detected")

    failures.extend(_staging_failures(schedule.get("cross_platform_staging"), seen_ids))
    failures.extend(_queue_failures(schedule))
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
# ---------------------------------------------------------------------------
# SEVEN-DAY QUEUE VALIDATION (all four pillars, RULE 15 Zero-Mix)
#
# The seven-day queues were added as a documentation layer, and for one PR that
# was all they were: nothing checked their contents. A queue could have carried
# a missing backup hook, an out-of-window IST time, a cross-pillar asset reuse,
# or a fabricated hash and the gate would still have said `ok: true`. These
# helpers make the documentation layer self-enforcing.
# ---------------------------------------------------------------------------
CH1_QUEUE_WINDOW_IST = ("19:30", "22:00")   # Global Crossover, CH1 only
CH2_QUEUE_WINDOW_IST = ("17:30", "20:30")   # India Prime Time, CH2 only
QUEUE_LANGUAGES = {"CH1": "en-US", "CH2": "hi-IN",
                   "Instagram": "en-US", "Facebook": "en-US"}
WEEKDAY_DAYS = 7


def _minutes(hhmm: Any) -> int | None:
    """'20:30' -> 1230. Returns None when the value is not a 24h clock time."""
    if not isinstance(hhmm, str) or not CLOCK_RE.fullmatch(hhmm):
        return None
    try:
        hours, minutes = hhmm.split(":")
        h, m = int(hours), int(minutes)
    except (ValueError, AttributeError):
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h * 60 + m


def _in_window(hhmm: Any, window: tuple[str, str]) -> bool:
    value = _minutes(hhmm)
    low, high = _minutes(window[0]), _minutes(window[1])
    return value is not None and low <= value <= high


def _backup_is_a_clone(primary: Any, backup: Any) -> bool:
    """True when a "backup" title is the primary with a word bolted on.

    Exact equality was the only rule at first, and it let a real defect through:
    a day whose backup was the primary plus " Recap." scored 0.90 similarity and
    passed. Shape alone is not a second option. The rule below ignores a shared
    branding prefix (CH1 legitimately starts every title with "The Quiet No |"),
    then refuses a backup that is just the primary plus extra words, or that
    shares every meaningful word with the primary and adds nothing new.
    """
    if not isinstance(primary, str) or not isinstance(backup, str):
        return False
    a, b = primary.strip(), backup.strip()
    if not a or not b:
        return False
    if a.casefold() == b.casefold():
        return True

    def strip_prefix(text: str) -> str:
        # "The Quiet No | Stop Explaining" -> "Stop Explaining"
        for separator in ("|", ":", "—", "–"):
            if separator in text:
                head, _, tail = text.partition(separator)
                if tail.strip():
                    return tail.strip()
        return text

    tail_primary, tail_backup = strip_prefix(a).casefold(), strip_prefix(b).casefold()
    # The backup must not simply contain the primary (or the reverse).
    if tail_backup in tail_primary or tail_primary in tail_backup:
        return True

    stop = {"the", "a", "an", "is", "are", "you", "your", "yours", "it", "its",
            "and", "or", "to", "of", "in", "on", "for", "that", "this", "not",
            "be", "was", "were", "do", "does", "did", "no", "so", "as", "at"}
    words_primary = {w for w in re.findall(r"[a-z']+", a.casefold()) if w not in stop}
    words_backup = {w for w in re.findall(r"[a-z']+", b.casefold()) if w not in stop}
    if not words_primary or not words_backup:
        return False
    # A backup that reuses nearly every meaningful word brings nothing new.
    overlap = len(words_primary & words_backup) / len(words_backup)
    return overlap >= 0.8


def _queue_day_failures(pillar: str, day: Any, index: int,
                        need_backup: bool) -> list[str]:
    """One day of one pillar queue. Never assumes a field is present."""
    where = f"{pillar} queue day {index}"
    if not isinstance(day, dict):
        return [f"{where} is not an object"]
    failures: list[str] = []

    if not isinstance(day.get("claim"), str) or not day["claim"].strip():
        failures.append(f"{pillar} queue day is missing its honest claim")
    if type(day.get("day")) is not int or day.get("day") != index:
        failures.append(f"{where} has a non-sequential day number")
    raw_date = day.get("date")
    try:
        if not isinstance(raw_date, str) or date.fromisoformat(raw_date).isoformat() != raw_date:
            raise ValueError("noncanonical date")
    except ValueError:
        failures.append(f"{where} has no ISO date")

    # A day that claims no master cannot honestly carry a title, so RULE 16
    # packaging is demanded only where `locked` is true. A theme-only day must
    # declare that emptiness instead of leaving it to inference.
    if pillar == "CH1" and type(day.get("locked")) is not bool:
        failures.append(f"{where} requires an explicit boolean locked flag")
    if day.get("locked") is False and day.get("slot_id") is not None:
        failures.append(f"{where} is unlocked but still names a slot_id")
    if need_backup:
        for key in ("primary_title", "backup_title", "backup_thumbnail_hook"):
            if not isinstance(day.get(key), str) or not day[key].strip():
                failures.append(f"{where} is missing {key} (RULE 16)")

    # A slot that claims a master must prove it; a slot that claims none must
    # say so. Silence is what lets a hashless day look publishable.
    if day.get("locked") is True:
        if not _well_formed_sha256(day.get("sha256")):
            failures.append(f"{where} claims locked but has no valid sha256")
        if not day.get("slot_id"):
            failures.append(f"{where} claims locked but has no slot_id")
    elif day.get("sha256") is not None:
        failures.append(f"{where} declares a sha256 while not locked")

    # A published-time field must match the declared window, never drift outside
    # it. "no master" days still carry a time, because the calendar is the plan.
    if ("publish_time_utc" in day or "publish_time_ist" in day) and not _matching_clocks(
            day.get("publish_time_utc"), day.get("publish_time_ist")):
        failures.append(f"{where} UTC and Asia/Kolkata times disagree")
    if "publish_time_ist" in day and not _in_window(
            day["publish_time_ist"],
            CH1_QUEUE_WINDOW_IST if pillar == "CH1" else CH2_QUEUE_WINDOW_IST):
        window = CH1_QUEUE_WINDOW_IST if pillar == "CH1" else CH2_QUEUE_WINDOW_IST
        failures.append(
            f"{where} IST {day['publish_time_ist']} is outside {window[0]}-{window[1]}")

    # A backup hook must not be a silent copy of the primary: a "backup" that is
    # identical to the primary is not a backup at all.
    for key in ("primary_title", "backup_title"):
        value = day.get(key)
        if isinstance(value, str) and (fearbait_terms(value)
                                       or FEARBAIT_YOU_HAVE_RE.search(value)):
            failures.append(f"{where} {key} carries a diagnostic/fearbait claim")

    primary, backup = day.get("primary_title"), day.get("backup_title")
    if need_backup and _backup_is_a_clone(primary, backup):
        failures.append(f"{where} backup_title is not a real alternative (RULE 16)")
    return failures


def _queue_failures(schedule: dict[str, Any]) -> list[str]:
    """Validate all four seven-day queues, plus the Zero-Mix air gap."""
    failures: list[str] = []
    queues: dict[str, Any] = {}

    # Absent queue = nothing to validate. This mirrors _staging_failures, so an
    # older or synthetic config without the documentation layer stays valid
    # instead of failing a check it never claimed to satisfy. A queue that IS
    # present is held to every rule below.
    ch1 = schedule.get("seven_day_pre_staged_queue")
    if isinstance(ch1, dict):
        queues["CH1"] = ch1
    elif "seven_day_pre_staged_queue" in schedule:
        failures.append("CH1 queue must be an object")

    staging = schedule.get("cross_platform_staging")
    platforms = staging.get("platforms") if isinstance(staging, dict) else {}
    for name in ("CH2", "Instagram", "Facebook"):
        entry = platforms.get(name) if isinstance(platforms, dict) else None
        queue = entry.get("seven_day_queue") if isinstance(entry, dict) else None
        if isinstance(queue, dict):
            queues[name] = queue
        elif isinstance(entry, dict) and "seven_day_queue" in entry:
            failures.append(f"{name} queue must be an object")

    for pillar, queue in queues.items():
        days = queue.get("days")
        if not isinstance(days, list) or len(days) != WEEKDAY_DAYS:
            failures.append(f"{pillar} queue must carry exactly {WEEKDAY_DAYS} days")
            continue

        if queue.get("language") != QUEUE_LANGUAGES[pillar]:
            failures.append(
                f"{pillar} queue language drifted from {QUEUE_LANGUAGES[pillar]}")

        # RULE 15: no pillar may borrow another pillar's assets.
        if pillar in ("Instagram", "Facebook"):
            if queue.get("asset_reuse_from_ch1_ch2_trading") is not False:
                failures.append(
                    f"{pillar} queue must keep asset_reuse_from_ch1_ch2_trading=false")
        if pillar == "CH1":
            if queue.get("english_only") is not True:
                failures.append("CH1 queue must stay english_only=true (RULE 11)")
            if queue.get("dubbing_allowed") is not False:
                failures.append("CH1 queue must keep dubbing_allowed=false (RULE 11)")
            if queue.get("voice") != "VOICE-A-DARK-REFINED":
                failures.append("CH1 queue voice drifted from VOICE-A-DARK-REFINED")

        dates = [str(d.get("date")) for d in days if isinstance(d, dict)]
        if len(set(dates)) != len(dates):
            failures.append(f"{pillar} queue repeats a date")

        for index, day in enumerate(days, start=1):
            # `locked` exists only on the CH1 calendar; the social pillars have
            # no master concept yet, so every one of their days needs packaging.
            locked = day.get("locked") if isinstance(day, dict) else None
            need_backup = pillar != "CH1" or locked is None or locked is True
            failures.extend(
                _queue_day_failures(pillar, day, index, need_backup=need_backup))

    # A locked queue day must agree with the slot manifest. Without this, any
    # well-formed 64-hex string would pass -- 'f'*64 included -- and the queue
    # would claim a master that the manifest does not.
    slots = schedule.get("slots") if isinstance(schedule.get("slots"), list) else []
    manifest = {row["slot_id"]: row for row in slots
                if isinstance(row, dict) and isinstance(row.get("slot_id"), str)}
    used_slots: set[str] = set()
    ch1_days = queues.get("CH1", {}).get("days")
    for day in ch1_days if isinstance(ch1_days, list) else []:
        if not isinstance(day, dict) or day.get("locked") is not True:
            continue
        slot_id, digest = day.get("slot_id"), day.get("sha256")
        if not isinstance(slot_id, str) or slot_id not in manifest:
            failures.append("CH1 queue names a slot that the manifest does not hold")
            continue
        if slot_id in used_slots:
            failures.append(f"CH1 queue repeats slot_id: {slot_id}")
        used_slots.add(slot_id)
        if manifest[slot_id].get("sha256") != digest:
            failures.append(f"CH1 queue digest for {slot_id} disagrees with the slot manifest")
        if manifest[slot_id].get("publish_time_utc") != day.get("publish_time_utc"):
            failures.append(f"CH1 queue UTC time for {slot_id} disagrees with the slot manifest")

    # Cross-pillar leakage: the same master digest or the same title must never
    # appear in two pillars. This is RULE 15 checked against the data, not the prose.
    seen_digest: dict[str, str] = {}
    seen_title: dict[str, str] = {}
    for pillar, queue in queues.items():
        days = queue.get("days")
        for day in days if isinstance(days, list) else []:
            if not isinstance(day, dict):
                continue
            digest = day.get("sha256")
            if _well_formed_sha256(digest):
                if digest in seen_digest and seen_digest[digest] != pillar:
                    failures.append(
                        f"RULE 15 cross-pillar asset: digest shared by "
                        f"{seen_digest[digest]} and {pillar}")
                seen_digest[digest] = pillar
            for key in ("primary_title", "backup_title"):
                title = day.get(key)
                if not isinstance(title, str) or not title.strip():
                    continue
                folded = title.strip().casefold()
                if folded in seen_title and seen_title[folded] != pillar:
                    failures.append(
                        f"RULE 15 cross-pillar copy: title shared by "
                        f"{seen_title[folded]} and {pillar}")
                seen_title[folded] = pillar

    return failures


def _staging_failures(staging: Any, ch1_ids: set[str]) -> list[str]:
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

    slot_clocks: dict[str, str] = {}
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
        else:
            if slot.get("publish_authorized") is not False:
                failures.append(f"cross-platform staging must not authorize slot publish: {name}")
            clock = slot.get("publish_time_utc")
            if slot.get("timezone") != IST_ZONE or _ist_clock(clock) is None:
                failures.append(f"cross-platform staging has invalid UTC time or display zone: {name}")
            else:
                slot_clocks[name] = clock

    entry_slots = staging.get("aligned_time_slots")
    if entry_slots is not None:
        if not isinstance(entry_slots, list) or not entry_slots:
            failures.append("cross-platform staging aligned_time_slots invalid")
        else:
            seen = set(ch1_ids)
            seen_platforms: set[str] = set()
            for slot in entry_slots:
                if not isinstance(slot, dict):
                    failures.append("cross-platform staging slot malformed")
                    continue
                sid = slot.get("slot_id")
                if not isinstance(sid, str) or not SLOT_ID_RE.fullmatch(sid) or sid in seen:
                    failures.append("cross-platform staging slot_id is invalid or duplicate")
                else:
                    seen.add(sid)
                platform = slot.get("platform")
                utc = slot.get("publish_time_utc")
                if not isinstance(platform, str) or platform not in STAGED_PLATFORMS or platform not in platforms:
                    failures.append("cross-platform staging slot names unknown platform")
                else:
                    if platform in seen_platforms:
                        failures.append(f"cross-platform staging repeats aligned slot for: {platform}")
                    seen_platforms.add(platform)
                    if slot_clocks.get(platform) != utc:
                        failures.append(f"aligned UTC time differs from the platform's slot: {platform}")
                if _ist_clock(utc) is None:
                    failures.append("cross-platform staging slot has invalid UTC time")
                elif slot.get("timezone") != IST_ZONE or not _matching_clocks(utc, slot.get("publish_time_ist")):
                    failures.append("cross-platform staging slot UTC and Asia/Kolkata times disagree")
                if slot.get("publish_authorized") is not False:
                    failures.append("cross-platform staging slot must not authorize publish")
    return failures


def derive_slot_publish_authority(
    root: Path = ROOT,
    *,
    consent_path: Path | None = None,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Derive, per slot, whether publishing is authorized right now.

    Reads only the committed config plus (optionally) an Owner proof living
    OUTSIDE the repository. A slot is authorized only when the config explicitly
    sets ``publish_authorized: true`` for it AND an unexpired, Ed25519-signed
    Owner consent exists for that exact slot (per-slot asset and thumbnail
    SHA-256 match, slot in scope, window valid). Anything else stays False.
    No network call or persistent write is made; the 24/7 host decides nothing
    here. This is the FILE 04 Section E4(b) gate-derived semantic.
    """
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    proof_supplied = consent_path is not None and consent_signature_path is not None
    derived: dict[str, dict[str, Any]] = {}
    for slot in schedule.get("slots", []):
        if not isinstance(slot, dict):
            continue
        sid = str(slot.get("slot_id"))
        claimed = slot.get("publish_authorized") is True
        entry: dict[str, Any] = {
            "config_true": claimed,
            "consent_verified": False,
            "authorized": False,
            "state": "PUBLISH_NOT_CLAIMED" if not claimed else "OWNER_CONSENT_NOT_SUPPLIED",
        }
        if claimed and proof_supplied:
            consent = verify_publish_consent(
                root,
                consent_path=consent_path,
                owner_pubkey_path=owner_pubkey_path,
                consent_signature_path=consent_signature_path,
                slot_id=sid,
                now=now,
            )
            ok = bool(consent.get("authorized"))
            entry.update({
                "consent_verified": ok,
                "authorized": ok,
                "state": consent.get("state"),
                "owner_verified": bool(consent.get("owner_verified")),
                "failures": list(consent.get("failures") or []),
            })
        elif claimed:
            entry["failures"] = ["owner_consent_not_supplied"]
        derived[sid] = entry
    return derived


def run_gate(
    root: Path = ROOT,
    *,
    consent_path: Path | None = None,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any], list[str]]:
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    assets = json.loads((root / ASSETS_REL).read_text(encoding="utf-8"))
    proof_supplied = consent_path is not None and consent_signature_path is not None
    derived = derive_slot_publish_authority(
        root,
        consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path,
        now=now,
    )
    if proof_supplied:
        verifier = lambda sid: bool(derived.get(sid, {}).get("authorized"))
        failures = validate_schedule(schedule, assets, slot_consent_verifier=verifier)
    else:
        # Fail-closed: a config slot claiming true with no Owner proof is a hard failure.
        failures = validate_schedule(schedule, assets)
    slots = schedule.get("slots", []) if isinstance(schedule, dict) else []
    v3_thumbs = sum(
        1 for s in slots if isinstance(s, dict) and isinstance(s.get("v3_thumbnail"), dict)
    )
    v4_masters = sum(
        1 for s in slots if isinstance(s, dict) and str(s.get("asset_status", "")).startswith("LOCKED_V4_")
    )
    authorized_slots = [sid for sid, entry in sorted(derived.items()) if entry["authorized"]]
    publish_authorized = bool(authorized_slots) and not failures
    report = {
        "ok": not failures,
        "state": (
            "LAUNCH_KIT_VERIFIED_GATE_DERIVED_AUTHORIZATION_ACTIVE" if publish_authorized
            else ("LAUNCH_KIT_VERIFIED_OWNER_APPLY_PENDING" if not failures else "BLOCKED")
        ),
        "slots_validated": len(slots),
        "v4_masters_verified": v4_masters,
        "english_only_no_dubbing": True,
        "clean_branding_scrubbed": True,
        "v3_thumbnails_verified": v3_thumbs,
        "delete_existing_videos": False,
        # Gate-derived, never hardcoded: true only when at least one slot carries
        # both a config-true flag and a verified unexpired Owner consent, and no
        # static validation failure exists. Default (no proof supplied): False.
        "publish_authorized": publish_authorized,
        "slot_publish_authorized": {sid: bool(entry["authorized"]) for sid, entry in sorted(derived.items())},
        "slots_gate_authorized": authorized_slots,
        "permission_model": "gate_derived_per_slot (FILE 04 Section E4)",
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
        f"publish_authorized={str(bool(report.get('publish_authorized'))).lower()} "
        f"direct_push=false live_applied=false"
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
            "publish_authorized": False,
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


# ---------------------------------------------------------------------------
# PHASE 1 — OWNER-GATED PUBLISH CONSENT (DEFAULT-OFF, ZERO NETWORK)
#
# This block implements FILE 04 Section E4. It does NOT enable publishing by
# itself: publishing authority is only ever *derived*, and it can only become
# true when the config explicitly allows a slot (publish_authorized=true) AND an
# unexpired, Ed25519-signed Owner authorization exists for that exact slot with
# matching asset hashes. With no --consent-* arguments supplied the derivation
# is ALWAYS False, so every existing guarantee is intact.
#
# Nothing here uploads, deletes, unlinks, or performs a network call. The
# executor that would consume this report is Phase 2+ and is not in this file.
# ---------------------------------------------------------------------------
CONSENT_REQUIRED_KEYS = (
    "authorization_id",
    "owner_id",
    "channel_id",
    "slot_ids",
    "not_before_utc",
    "expires_at_utc",
    "max_uploads",
    "per_slot_sha256",
    "per_slot_thumbnail_sha256",
    "trading_finance_access",
    "delete_authorized",
    "wipe_authorized",
    "cross_pillar_assets",
)
CONSENT_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CONSENT_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
# Existing CH1 GO-pack target. A scope boundary, not an OAuth ownership receipt.
CH1_CONSENT_CHANNEL_ID = "UCuy4vdFV3fHUmbhXCKmSHtg"
CH1_CHANNEL_READBACK_MAX_BYTES = 16_384
MAX_CONSENT_BYTES = 64 * 1024
MAX_OWNER_PUBKEY_BYTES = 8 * 1024
ED25519_SIGNATURE_BYTES = 64
ED25519_SPKI_HEADER = bytes.fromhex("302a300506032b6570032100")
# Exact Ed25519 SPKI from the previously approved public-only Drive object
# owner-pub.pem (ID 1Gxp7CT8kKUqiPgXSW73LKkfI4A5pC3k3, v10). The migration
# independently checked its DER against the former source trust anchor.
# This key verifies CH1 publish consent only; it is not a device credential.
TRUSTED_OWNER_ED25519_SPKI = ED25519_SPKI_HEADER + bytes.fromhex(
    "3cba7df65fe16b5ac880ed9bcd4deceb"
    "6bf65e9df3686cb0ebe481575f398c30"
)


def _is_ed25519_spki(value: bytes) -> bool:
    return len(value) == len(ED25519_SPKI_HEADER) + 32 and value.startswith(ED25519_SPKI_HEADER)


def _pem_public_ed25519_spki(payload: bytes) -> bytes | None:
    """Decode a legacy public-key argument without ever using it as authority."""
    lines = payload.strip().splitlines()
    if len(lines) < 3 or lines[0] != b"-----BEGIN PUBLIC KEY-----" or lines[-1] != b"-----END PUBLIC KEY-----":
        return None
    try:
        der = base64.b64decode(b"".join(line.strip() for line in lines[1:-1]), validate=True)
    except binascii.Error:
        return None
    return der if _is_ed25519_spki(der) else None


def ch1_consent_channel_failure(channel_id: object) -> str | None:
    """A valid signature must also be about this channel, not just a UC-shaped ID."""
    if not isinstance(channel_id, str) or not CONSENT_CHANNEL_ID_RE.fullmatch(channel_id):
        return "consent_channel_id_missing_or_malformed"
    if channel_id != CH1_CONSENT_CHANNEL_ID:
        return "consent_channel_id_does_not_match_ch1_target"
    return None


def _parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not CONSENT_TIME_RE.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _outside_repo(path: Path, root: Path) -> bool:
    """Owner proof material must never live inside the Git tree."""
    try:
        resolved = path.resolve()
        resolved.relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _read_approval_file(root: Path, item: Path, label: str, limit: int) -> bytes:
    """Take a bounded snapshot of a regular proof file outside the code tree."""
    unsafe = f"missing_or_unsafe_{label}"
    try:
        if _outside_repo(item, root):
            raise ValueError(f"owner_proof_{label}_inside_repository")
        before = item.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(unsafe)
        if not 0 < before.st_size <= limit:
            raise ValueError(f"invalid_size_{label}")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(item, flags | getattr(os, "O_BINARY", 0)), "rb") as handle:
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened) or _outside_repo(item, root):
                raise ValueError(unsafe)
            payload = handle.read(limit + 1)
        if not 0 < len(payload) <= limit:
            raise ValueError(f"invalid_size_{label}")
        return payload
    except (OSError, RuntimeError) as exc:
        raise ValueError(unsafe) from exc


def _openssl_ed25519_verify(root: Path, key_der: bytes, payload: bytes, signature: bytes) -> tuple[bool, str]:
    binary = shutil.which("openssl")
    if not binary:
        return False, "openssl_binary_not_found"
    try:
        # OpenSSL's Ed25519 CLI needs seekable input. The only staged files are
        # the public key, signed approval statement and detached signature;
        # never a private key or provider credential. Parse the same payload
        # we verified, not a second read of a caller-controlled path.
        temp_root = Path(tempfile.gettempdir())
        if _outside_repo(temp_root, root):
            return False, "openssl_temporary_directory_inside_repository"
        with tempfile.TemporaryDirectory(prefix="ch1-approval-", dir=temp_root) as tmp:
            work = Path(tmp)
            pub, message, sig = (work / name for name in ("key.der", "approval.bin", "signature.bin"))
            pub.write_bytes(key_der)
            message.write_bytes(payload)
            sig.write_bytes(signature)
            proc = subprocess.run(
                [binary, "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey", str(pub),
                 "-rawin", "-in", str(message), "-sigfile", str(sig)],
                capture_output=True, timeout=10, check=False,
            )
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return False, "openssl_execution_failed"
    if proc.returncode != 0:
        return False, "ed25519_signature_mismatch"
    return True, ""


def read_verified_owner_consent_bytes(
    root: Path,
    consent_path: Path | None,
    consent_signature_path: Path | None,
    *,
    owner_pubkey_path: Path | None = None,
) -> tuple[bytes | None, str, list[str]]:
    """Read and authenticate a signed CH1 payload; does not authorize any slot.

    The caller supplies the signed document and detached signature only. An older
    caller may still supply its copy of the public key as a consistency check,
    but verification always uses the reviewed source key, never the caller's key.
    """
    if consent_path is None and consent_signature_path is None and owner_pubkey_path is None:
        return None, "CONSENT_NOT_CONFIGURED", ["owner_consent_not_supplied"]
    if consent_path is None or consent_signature_path is None:
        return None, "CONSENT_PROOF_INCOMPLETE", ["owner_consent_and_signature_required"]
    key = TRUSTED_OWNER_ED25519_SPKI
    if not isinstance(key, bytes) or not _is_ed25519_spki(key):
        return None, "CONSENT_OWNER_TRUST_ANCHOR_UNAVAILABLE", ["trusted_owner_public_key_invalid"]
    try:
        payload = _read_approval_file(root, consent_path, "consent", MAX_CONSENT_BYTES)
        signature = _read_approval_file(root, consent_signature_path, "signature", ED25519_SIGNATURE_BYTES)
        if len(signature) != ED25519_SIGNATURE_BYTES:
            raise ValueError("invalid_size_signature")
        if owner_pubkey_path is not None:
            provided = _read_approval_file(root, owner_pubkey_path, "pubkey", MAX_OWNER_PUBKEY_BYTES)
            if _pem_public_ed25519_spki(provided) != key:
                return None, "CONSENT_OWNER_KEY_MISMATCH", ["owner_pubkey_does_not_match_approved_key"]
    except ValueError as exc:
        return None, "CONSENT_PROOF_PATH_REJECTED", [str(exc)]
    ok, reason = _openssl_ed25519_verify(root, key, payload, signature)
    if not ok:
        return None, "CONSENT_SIGNATURE_INVALID", [reason]
    return payload, "CONSENT_SIGNATURE_VERIFIED", []


def parse_verified_consent_document(payload: bytes) -> object:
    def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        document: dict[str, Any] = {}
        for name, value in pairs:
            if name in document:
                raise ValueError("duplicate consent field")
            document[name] = value
        return document

    return json.loads(payload.decode("utf-8"), object_pairs_hook=unique_fields)


def ch1_account_readback_failure(expected_channel_id: object, payload: bytes) -> str | None:
    """Check the minimal response from YouTube channels.list(mine=true). No I/O."""
    if ch1_consent_channel_failure(expected_channel_id):
        return "ch1_verified_channel_scope_unavailable"
    if not 0 < len(payload) <= CH1_CHANNEL_READBACK_MAX_BYTES:
        return "oauth_channel_readback_response_size_invalid"
    try:
        response = parse_verified_consent_document(payload)
    except (ValueError, RecursionError):
        return "oauth_channel_readback_malformed"
    if not isinstance(response, dict) or "error" in response:
        return "oauth_channel_readback_malformed"
    items = response.get("items")
    if not isinstance(items, list) or len(items) != 1 or "nextPageToken" in response:
        return "oauth_channel_readback_not_unique"
    if not isinstance(items[0], dict) or items[0].get("id") != expected_channel_id:
        return "oauth_channel_readback_target_mismatch"
    return None


def verify_publish_consent(
    root: Path = ROOT,
    *,
    consent_path: Path | None = None,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path | None = None,
    slot_id: str | None = None,
    asset_path: Path | None = None,
    thumbnail_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Derive publish authority for ONE slot. Defaults to NOT authorized.

    Returns a report whose ``authorized`` key is True only when every condition
    holds. Any missing argument, unsafe path, bad signature, expired or
    not-yet-valid window, quota exhaustion, hash mismatch, slot mismatch,
    trading/delete/wipe claim, or cross-pillar asset reference fails closed.
    """
    report: dict[str, Any] = {
        "schema": "ch1-owner-publish-consent-v1",
        "phase": "PHASE_1_DRY_RUN_ONLY",
        "authorized": False,
        "state": "CONSENT_NOT_CONFIGURED",
        "slot_id": slot_id,
        "network_call_executed": False,
        "upload_executed": False,
        "delete_capable": False,
        "owner_verified": False,
        "owner_key_pinned": False,  # Compatibility: trusted source key, not a caller fingerprint.
        "algorithm": "ED25519",
        "failures": [],
    }
    failures: list[str] = report["failures"]

    payload, state, proof_failures = read_verified_owner_consent_bytes(
        root, consent_path, consent_signature_path, owner_pubkey_path=owner_pubkey_path,
    )
    if payload is None:
        report["state"] = state
        failures.extend(proof_failures)
        return report
    report["owner_key_pinned"] = True
    report["owner_verified"] = True
    try:
        document = parse_verified_consent_document(payload)
    except (ValueError, RecursionError):
        report["state"] = "CONSENT_DOCUMENT_INVALID"
        failures.append("consent_document_unreadable_or_invalid_json")
        return report
    if not isinstance(document, dict):
        report["state"] = "CONSENT_DOCUMENT_INVALID"
        failures.append("consent_document_not_object")
        return report

    if tuple(sorted(document)) != tuple(sorted(CONSENT_REQUIRED_KEYS)):
        report["state"] = "CONSENT_DOCUMENT_INVALID"
        failures.append("consent_document_key_set_mismatch")

    # Permanent prohibitions — an authorization can never grant these.
    if document.get("trading_finance_access") is not False:
        failures.append("consent_trading_isolation_breached")
    if document.get("delete_authorized") is not False:
        failures.append("consent_delete_forbidden")
    if document.get("wipe_authorized") is not False:
        failures.append("consent_wipe_forbidden")
    if document.get("cross_pillar_assets") is not False:
        failures.append("consent_cross_pillar_mix_forbidden")
    if not isinstance(document.get("owner_id"), str) or not str(document.get("owner_id")).strip():
        failures.append("consent_owner_id_missing")
    if not isinstance(document.get("authorization_id"), str) or not document.get("authorization_id"):
        failures.append("consent_authorization_id_missing")

    # Validity window.
    current = now or datetime.now(timezone.utc)
    not_before = _parse_utc(document.get("not_before_utc"))
    expires_at = _parse_utc(document.get("expires_at_utc"))
    if not_before is None or expires_at is None:
        failures.append("consent_validity_window_invalid")
    else:
        if current < not_before:
            failures.append("consent_not_yet_valid")
        if current >= expires_at:
            failures.append("consent_expired")
        if expires_at <= not_before:
            failures.append("consent_window_inverted")

    # Slot scope + per-slot hash binding.
    slot_ids = document.get("slot_ids")
    if not isinstance(slot_ids, list) or not slot_ids or not all(isinstance(s, str) for s in slot_ids):
        failures.append("consent_slot_scope_invalid")
        slot_ids = []
    if slot_id is None:
        failures.append("consent_target_slot_missing")
    elif slot_id not in slot_ids:
        failures.append("consent_slot_not_authorized")

    max_uploads = document.get("max_uploads")
    if type(max_uploads) is not int or not 1 <= max_uploads <= 100:
        failures.append("consent_max_uploads_invalid")

    schedule_path = root / SCHEDULE_REL
    try:
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report["state"] = "CONSENT_SCHEDULE_UNREADABLE"
        failures.append("ch1_launch_schedule_unreadable")
        return report
    # Bind the signed statement to the configured CH1 target before any caller
    # can enter a vault probe. This is not provider-side account verification.
    channel_id = document.get("channel_id")
    if channel_issue := ch1_consent_channel_failure(channel_id):
        failures.append(channel_issue)

    slots = {s.get("slot_id"): s for s in schedule.get("slots", []) if isinstance(s, dict)}
    slot_doc = slots.get(slot_id) if slot_id else None
    if slot_id and slot_doc is None:
        failures.append("consent_slot_unknown")

    per_slot = document.get("per_slot_sha256")
    per_thumb = document.get("per_slot_thumbnail_sha256")
    if not isinstance(per_slot, dict) or not isinstance(per_thumb, dict):
        failures.append("consent_hash_map_invalid")
    elif slot_id:
        expected_video = per_slot.get(slot_id)
        expected_thumb = per_thumb.get(slot_id)
        if not isinstance(expected_video, str) or not SHA256_RE.fullmatch(expected_video):
            failures.append("consent_slot_video_hash_missing")
        elif slot_doc is not None and expected_video != slot_doc.get("sha256"):
            failures.append("consent_video_hash_differs_from_locked_schedule")
        if not isinstance(expected_thumb, str) or not SHA256_RE.fullmatch(expected_thumb):
            failures.append("consent_slot_thumbnail_hash_missing")
        elif slot_doc is not None:
            thumb = slot_doc.get("v3_thumbnail") or {}
            if expected_thumb != thumb.get("sha256"):
                failures.append("consent_thumbnail_hash_differs_from_locked_schedule")

        # If real files are supplied, they must match the authorized hashes.
        if asset_path is not None:
            if asset_path.is_symlink() or not asset_path.is_file():
                failures.append("asset_file_missing_or_unsafe")
            elif isinstance(expected_video, str) and _sha256_file(asset_path) != expected_video:
                failures.append("asset_hash_mismatch")
        if thumbnail_path is not None:
            if thumbnail_path.is_symlink() or not thumbnail_path.is_file():
                failures.append("thumbnail_file_missing_or_unsafe")
            elif isinstance(expected_thumb, str) and _sha256_file(thumbnail_path) != expected_thumb:
                failures.append("thumbnail_hash_mismatch")

    if failures:
        report["state"] = "CONSENT_BLOCKED"
        return report

    report["authorized"] = True
    report["state"] = "CONSENT_VERIFIED_DRY_RUN"
    report["authorization_id"] = document.get("authorization_id")
    report["channel_id"] = channel_id
    report["not_before_utc"] = document.get("not_before_utc")
    report["expires_at_utc"] = document.get("expires_at_utc")
    report["max_uploads"] = max_uploads
    report["signed_slot_asset_sha256"] = per_slot.get(slot_id)
    report["signed_slot_thumbnail_sha256"] = per_thumb.get(slot_id)
    report["truth"] = (
        "Dry-run consent verification only. Reports whether an unexpired Ed25519-signed "
        "Owner authorization covers this slot and its exact asset hashes. Performs no "
        "upload, no deletion, no wipe and no network call. Phase 2+ executor not included."
    )
    return report


# Both executable routes use the same sealed local lock and append a durable
# witness before transport. It is not an approval or an alternate uploader.
# Neither route creates bindings, rebases history or elects a different host.
CROSS_DISPATCH_SCHEMA = "khattri-ch1-local-dispatch-binding-v2"
CROSS_DISPATCH_LOCK = "legal-upload-reservation.lock"
CH1_DISPATCH_HALT_MARKERS = (
    "STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
    "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json", "RESTART-FOR-UPDATE.flag",
)
_CROSS_EXCLUDED = ("google drive", "googledrive", "my drive", "dropbox", "onedrive", "icloud", "box sync",
                   "do not touch", "trading", "09-version-history", ".secure")


class CrossDispatchHold(ValueError):
    """Redacted fail-closed reason; never a new route or retry approval."""


def _cross_plain(info: os.stat_result, kind) -> bool:
    return (kind(info.st_mode) and info.st_ino > 0
            and not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _cross_local_id(path: Path) -> list[int]:
    if (not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts
            or any(part in str(path).casefold() for part in _CROSS_EXCLUDED)):
        raise ValueError("unsafe route")
    uid = getattr(os, "geteuid", lambda: None)()
    for directory in (*reversed(path.parents), path):
        info = directory.lstat()
        if not _cross_plain(info, stat.S_ISDIR):
            raise ValueError("linked route")
        if uid is not None and info.st_mode & 0o022 and not (directory != path and info.st_mode & stat.S_ISVTX):
            raise ValueError("writable route")
    if uid is not None and info.st_uid != uid:
        raise ValueError("route is not owned")
    return [info.st_dev, info.st_ino]


def _cross_stamp(info: os.stat_result, *, private: bool = False) -> tuple:
    if (not _cross_plain(info, stat.S_ISREG) or info.st_nlink != 1 or
            (hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or info.st_mode & (0o077 if private else 0o022)))):
        raise ValueError("unsafe state entry")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _cross_read(path: Path, limit: int, *, private: bool = False, offset: int = 0) -> bytes:
    before = _cross_stamp(path.lstat(), private=private)
    if not offset < before[2] <= limit:
        raise ValueError("invalid state length")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    # Unbuffered so the lock seal read never touches the Windows byte-range lock at byte zero.
    with os.fdopen(os.open(path, flags), "rb", buffering=0) as stream:
        if _cross_stamp(os.fstat(stream.fileno()), private=private) != before:
            raise ValueError("state open changed")
        stream.seek(offset)
        raw = stream.read(limit - offset + 1)
        if (len(raw) != before[2] - offset or _cross_stamp(os.fstat(stream.fileno()), private=private) != before
                or _cross_stamp(path.lstat(), private=private) != before):
            raise ValueError("state read changed")
    return raw


_CROSS_STATE_BYTES = 256 * 1024
_CROSS_RECORD_LIMIT = 256
_CROSS_PIN_BYTES = 96 * 1024
_CROSS_LOCK_BYTES = 40 * 1024
_CROSS_HISTORY_BYTES = 4 * 1024 * 1024
_CROSS_JOURNALS = {"root": ("ch1-dispatch-", "ch1-stock-ledger.json"),
                   "kit": ("legal-upload-", "legal-uploads-ledger.jsonl")}
_CROSS_WITNESS_ROW = re.compile(rb"(root|kit) ([A-Z0-9][A-Z0-9_]{0,63}) ([a-f0-9]{64})\n")


def _cross_witnesses(tail: bytes) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for line in tail.splitlines(keepends=True):
        row = _CROSS_WITNESS_ROW.fullmatch(line)
        if row is None or len(out) >= _CROSS_RECORD_LIMIT:
            raise ValueError("unverified witness history")
        lane, slot, digest = (value.decode("ascii") for value in row.groups())
        if slot in out:
            raise ValueError("ambiguous witness history")
        out[slot] = (lane, digest)
    return out


def _cross_legacy(raw: bytes | None, lane: str, now: datetime) -> dict[str, str | None]:
    if raw is None:
        return {}
    if lane == "root":
        doc = parse_verified_consent_document(raw)
        if (type(doc) is not dict or set(doc) != {"schema", "uploads"} or doc["schema"] != "khattri-ch1-stock-ledger-v1"
                or type(doc["uploads"]) is not dict):
            raise ValueError("invalid legacy history")
        rows = ((slot, row, "recorded_at_utc") for slot, row in doc["uploads"].items())
    else:
        if not raw.endswith(b"\n"):
            raise ValueError("incomplete legacy history")

        def kit_rows():
            for line in raw.splitlines():
                row = parse_verified_consent_document(line)
                if (type(row) is not dict or set(row) != {"slot_id", "video_id", "authorization_id", "privacy", "uploaded_utc"}
                        or row["privacy"] != "private" or not isinstance(row["authorization_id"], str)
                        or not row["authorization_id"].strip()):
                    raise ValueError("invalid legacy history")
                yield row["slot_id"], row, "uploaded_utc"
        rows = kit_rows()
    slots: dict[str, str | None] = {}
    videos = set()
    for slot, row, field in rows:
        if (not isinstance(slot, str) or not SLOT_ID_RE.fullmatch(slot) or slot in slots
                or type(row) is not dict or (lane == "root" and set(row) != {"video_id", field})
                or not isinstance(row.get("video_id"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", row["video_id"])
                or row["video_id"] in videos):
            raise ValueError("invalid legacy history")
        utc = row[field]
        if lane == "kit" and isinstance(utc, str) and utc.endswith("+00:00"):
            utc = utc[:-6] + "Z"
        at = _parse_utc(utc)
        if at is None or at > now or len(slots) >= _CROSS_RECORD_LIMIT:
            raise ValueError("invalid legacy history time or size")
        slots[slot] = row.get("authorization_id")
        videos.add(row["video_id"])
    return slots


def _cross_journal(directory: Path, prefix: str) -> tuple[dict[str, Path], set[str]]:
    claims: dict[str, Path] = {}
    results: set[str] = set()
    with os.scandir(directory) as entries:
        for count, entry in enumerate(entries):
            if count >= 4096:
                raise ValueError("history directory too large")
            name = entry.name
            if not name.casefold().startswith(prefix):
                continue
            if name.casefold().endswith(".intent.json"):
                slot = name[len(prefix):-len(".intent.json")]
                if name != f"{prefix}{slot}.intent.json" or not SLOT_ID_RE.fullmatch(slot):
                    raise ValueError("ambiguous claim")
                claims[slot] = directory / name
            elif name.casefold().endswith(".result.json"):
                slot = name[len(prefix):-len(".result.json")]
                if name != f"{prefix}{slot}.result.json" or not SLOT_ID_RE.fullmatch(slot):
                    raise ValueError("ambiguous result")
                results.add(slot)
            if len(claims) + len(results) > _CROSS_RECORD_LIMIT:
                raise ValueError("history too large")
    return claims, results


def _cross_kit_uses(claims: dict[str, Path], results: set[str], grant: str, now: datetime,
                    pinned: dict[str, bytes]) -> int:
    if results - claims.keys():
        raise ValueError("orphan kit result")
    uses = 0
    fields = {"schema", "platform", "action", "channel_id", "slot_id", "grant_sha256", "asset_sha256",
              "thumbnail_sha256", "claimed_at_utc"}
    for slot, path in claims.items():
        raw = pinned.get(path.name)
        row = parse_verified_consent_document(raw if raw is not None else _cross_read(path, _CROSS_STATE_BYTES))
        if (type(row) is not dict or set(row) != fields or row["schema"] != "khattri-kit-ch1-intent-v1"
                or row["slot_id"] != slot or row["platform"] != "youtube" or row["action"] != "private_upload"
                or row["channel_id"] != CH1_CONSENT_CHANNEL_ID
                or any(not isinstance(row[key], str) or not SHA256_RE.fullmatch(row[key])
                       for key in ("grant_sha256", "asset_sha256", "thumbnail_sha256"))):
            raise ValueError("unbound kit claim")
        at = _parse_utc(row["claimed_at_utc"])
        if at is None or at > now:
            raise ValueError("unknown kit claim time")
        # An old or interrupted claim without a pinned digest is not proof
        # of a different grant. Charge it conservatively rather than refund it.
        uses += raw is None or row["grant_sha256"] == grant
    return uses


def _cross_baseline(value: Any) -> dict[str, dict[str, str]]:
    if type(value) is not dict or value.keys() != _CROSS_JOURNALS.keys():
        raise ValueError("history baseline required")
    for lane, (prefix, ledger) in _CROSS_JOURNALS.items():
        rows = value[lane]
        record = re.compile(rf"{re.escape(prefix)}[A-Z0-9][A-Z0-9_]{{0,63}}\.(?:intent|result)\.json")
        if (type(rows) is not dict or len(rows) > _CROSS_RECORD_LIMIT + 1
                or any((name != ledger and record.fullmatch(name) is None)
                       or not isinstance(digest, str) or not SHA256_RE.fullmatch(digest)
                       for name, digest in rows.items())):
            raise ValueError("invalid history baseline")
    return value


class CrossDispatchBinding:
    """One reviewed owner-local context; witness writes are only under its lock."""

    def __init__(self, vault: Path, runtime: Path | None = None):
        try:
            self.vault = vault.expanduser().absolute()
            self.vault_id = _cross_local_id(self.vault)
            folder = self.vault.parent
            # The descriptor is not a vault write and has no credentials.
            _cross_local_id(folder)
            self.pin = folder / (self.vault.name + ".ch1-dispatch-binding.json")
            self.raw = _cross_read(self.pin, _CROSS_PIN_BYTES, private=True)
            doc = parse_verified_consent_document(self.raw)
            if (type(doc) is not dict or set(doc) != {"schema", "vault_id", "kit_runtime", "kit_runtime_id", "lock_id", "history"}
                    or doc["schema"] != CROSS_DISPATCH_SCHEMA
                    or not isinstance(doc["kit_runtime"], str) or not 0 < len(doc["kit_runtime"]) <= 1024
                    or any(type(doc[key]) is not list or len(doc[key]) != 2 or any(type(n) is not int for n in doc[key])
                           for key in ("vault_id", "kit_runtime_id", "lock_id"))):
                raise ValueError("invalid binding")
            self.runtime = Path(doc["kit_runtime"])
            if (self.runtime.name.casefold() != "runtime" or self.runtime.parent == self.vault
                    or self.runtime.is_relative_to(self.vault) or self.vault.is_relative_to(self.runtime.parent)
                    or (runtime is not None and runtime.expanduser().absolute() != self.runtime)):
                raise ValueError("mismatched runtime")
            self.runtime_id = doc["kit_runtime_id"]
            self.lock_id = tuple(doc["lock_id"])
            self.lock_seal = hashlib.sha256(self.raw).hexdigest().encode("ascii") + b"\n"
            self.history = _cross_baseline(doc["history"])
            if doc["vault_id"] != self.vault_id:
                raise ValueError("mismatched vault")
            self.require_current()
        except (OSError, ValueError, RuntimeError, RecursionError):
            raise CrossDispatchHold("cross_route_binding_unverified") from None

    def require_current(self) -> bytes:
        try:
            lock = self.runtime / CROSS_DISPATCH_LOCK
            if (_cross_local_id(self.vault) != self.vault_id or _cross_local_id(self.runtime) != self.runtime_id
                    or _cross_stamp(lock.lstat(), private=True)[:2] != self.lock_id
                    or _cross_read(self.pin, _CROSS_PIN_BYTES, private=True) != self.raw):
                raise ValueError("binding changed")
            raw = _cross_read(lock, _CROSS_LOCK_BYTES, private=True, offset=1)
            if not raw.startswith(self.lock_seal) or _cross_stamp(lock.lstat(), private=True)[:2] != self.lock_id:
                raise ValueError("lock seal changed")
            return raw[len(self.lock_seal):]
        except (OSError, ValueError, RuntimeError):
            raise CrossDispatchHold("cross_route_binding_changed") from None

    def _journal_dir(self, lane: str) -> Path:
        return self.vault if lane == "root" else self.runtime

    def _claim_path(self, lane: str, slot: str) -> Path:
        return self._journal_dir(lane) / f"{_CROSS_JOURNALS[lane][0]}{slot}.intent.json"

    def _verified_history(self, witnesses: dict[str, tuple[str, str]]) -> dict[str, dict[str, bytes]]:
        # Read only fixed dispatch files. Reuse these exact bytes for quota;
        # a second independent ledger read could turn a vanished file into zero.
        expected = {lane: files.copy() for lane, files in self.history.items()}
        for slot, (lane, digest) in witnesses.items():
            name = self._claim_path(lane, slot).name
            if name in expected[lane]:
                raise ValueError("intent present in both baseline and witness")
            expected[lane][name] = digest
        checked: dict[str, dict[str, bytes]] = {lane: {} for lane in expected}
        budget = _CROSS_HISTORY_BYTES
        for lane, files in expected.items():
            folder = self._journal_dir(lane)
            ledger = _CROSS_JOURNALS[lane][1]
            if ledger not in files:
                try:
                    (folder / ledger).lstat()
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError("unexpected legacy ledger after binding")
            for name, digest in files.items():
                raw = _cross_read(folder / name, min(_CROSS_STATE_BYTES, budget))
                budget -= len(raw)
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError("bound history changed")
                checked[lane][name] = raw
        return checked

    def require_witness(self, lane: str, slot: str, digest: str) -> None:
        try:
            tail = self.require_current()
            witnesses = _cross_witnesses(tail)
            if (witnesses.get(slot) != (lane, digest)
                    or hashlib.sha256(_cross_read(self._claim_path(lane, slot), _CROSS_STATE_BYTES)).hexdigest() != digest):
                raise ValueError("reservation witness is missing or changed")
            # Reservation-time quota relied on both pinned histories. The
            # caller's intact claim alone cannot prove those histories survived
            # token/session I/O. Refuse further provider work on observed drift.
            self._verified_history(witnesses)
            if self.require_current() != tail:
                raise ValueError("witness history changed during readback")
        except (OSError, ValueError):
            raise CrossDispatchHold("cross_route_history_unverified") from None

    def require_unpaused(self) -> None:
        self.require_current()
        if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
            raise CrossDispatchHold("cross_route_halt_active")
        try:
            kit_app = self.runtime.parent / "app"
            _cross_local_id(kit_app)
            for folder in (self.vault, self.runtime.parent, kit_app, self.runtime):
                for name in CH1_DISPATCH_HALT_MARKERS:
                    try:
                        (folder / name).lstat()
                    except FileNotFoundError:
                        continue
                    raise CrossDispatchHold("cross_route_halt_active")
        except CrossDispatchHold:
            raise
        except (OSError, ValueError):
            raise CrossDispatchHold("cross_route_halt_unverified") from None

    def require_available(self, lane: str, slot: str, now: datetime, authorization_id: str, maximum: int) -> None:
        # Callers repeat this under the reservation lock immediately before
        # their own durable claim. Merely reading both histories is not arbitration.
        if (lane not in _CROSS_JOURNALS or not isinstance(slot, str) or not SLOT_ID_RE.fullmatch(slot)
                or not isinstance(now, datetime) or now.utcoffset() is None
                or not isinstance(authorization_id, str) or not authorization_id.strip()
                or type(maximum) is not int or not 1 <= maximum <= 100):
            raise CrossDispatchHold("cross_route_scope_unverified")
        self.require_unpaused()
        tail = self.require_current()
        try:
            pinned = self._verified_history(_cross_witnesses(tail))
            root_prefix, root_ledger = _CROSS_JOURNALS["root"]
            kit_prefix, kit_ledger = _CROSS_JOURNALS["kit"]
            root_old = _cross_legacy(pinned["root"].get(root_ledger), "root", now)
            kit_old = _cross_legacy(pinned["kit"].get(kit_ledger), "kit", now)
            root_claims, root_results = _cross_journal(self.vault, root_prefix)
            kit_claims, kit_results = _cross_journal(self.runtime, kit_prefix)
            for side, prefix, ledger, claims, results in (
                ("root", root_prefix, root_ledger, root_claims, root_results),
                ("kit", kit_prefix, kit_ledger, kit_claims, kit_results),
            ):
                seen = {path.name for path in claims.values()} | {f"{prefix}{sid}.result.json" for sid in results}
                if pinned[side].keys() - {ledger} - seen:
                    raise ValueError("bound history disappeared from inventory")
            root_used = root_claims.keys() | root_old.keys() | root_results
            kit_used = kit_claims.keys() | kit_old.keys() | kit_results
            if slot in (kit_used if lane == "root" else root_used):
                raise CrossDispatchHold("cross_route_slot_requires_reconciliation")
            grant = hashlib.sha256(authorization_id.encode("utf-8")).hexdigest()
            # Root's old ledgers and V1 intents have no grant ID. They cannot
            # be assumed free quota; charge a conservative floor until reviewed.
            used = len(root_used) + sum(value == authorization_id for value in kit_old.values())
            used += _cross_kit_uses(kit_claims, kit_results, grant, now, pinned["kit"])
        except CrossDispatchHold:
            raise
        except (OSError, ValueError, RecursionError):
            raise CrossDispatchHold("cross_route_history_unverified") from None
        if used >= maximum:
            raise CrossDispatchHold("cross_route_quota_unavailable")
        if self.require_current() != tail:
            raise CrossDispatchHold("cross_route_history_unverified")

    @contextmanager
    def lock(self):
        """Hold the OS lock for the check, durable intent and durable witness."""
        self.require_current()
        path = self.runtime / CROSS_DISPATCH_LOCK
        fd = None
        try:
            flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            fd = os.open(path, flags)  # Missing/replaced authority never bootstraps an empty one.
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def require_lock():
                try:
                    self.require_current()
                    if _cross_stamp(os.fstat(fd), private=True)[:2] != self.lock_id:
                        raise ValueError("opened lock differs")
                except (OSError, ValueError):
                    raise CrossDispatchHold("cross_route_reservation_unverified_or_busy") from None

            require_lock()
        except (OSError, ValueError, ImportError):
            if fd is not None:
                os.close(fd)
            raise CrossDispatchHold("cross_route_reservation_unverified_or_busy") from None

        def append_witness(lane: str, slot: str, digest: str) -> None:
            # Only after the lane's immutable intent is flushed. Never repair,
            # remove or truncate the witness or its sibling intent on failure.
            require_lock()
            try:
                line = f"{lane} {slot} {digest}\n".encode("ascii")
                if _CROSS_WITNESS_ROW.fullmatch(line) is None:
                    raise ValueError("invalid witness")
                tail = self.require_current()
                witnesses = _cross_witnesses(tail)
                if (slot in witnesses or len(witnesses) >= _CROSS_RECORD_LIMIT
                        or 1 + len(self.lock_seal) + len(tail) + len(line) > _CROSS_LOCK_BYTES):
                    raise ValueError("witness already present or full")
                self._verified_history(witnesses | {slot: (lane, digest)})
                if (self.require_current() != tail
                        or os.lseek(fd, 0, os.SEEK_END) != 1 + len(self.lock_seal) + len(tail)
                        or os.write(fd, line) != len(line)):
                    raise OSError("witness append not verified")
                os.fsync(fd)
                if self.require_current() != tail + line:
                    raise OSError("witness readback not verified")
            except (OSError, ValueError):
                raise CrossDispatchHold("cross_route_witness_not_verified") from None

        try:
            yield require_lock, append_witness
        finally:
            os.close(fd)


def format_consent_line(report: dict[str, Any]) -> str:
    return (
        f"CH1_OWNER_CONSENT_{'VERIFIED_DRY_RUN' if report.get('authorized') else 'BLOCKED'} "
        f"owner_verified={str(bool(report.get('owner_verified'))).lower()} "
        f"authorized={str(bool(report.get('authorized'))).lower()} "
        f"uploaded=false deleted=false wiped=false network=false"
    )


def _consent_attack_blocked(name: str, root: Path = ROOT) -> bool | None:
    """Prove a consent-surface attack cannot yield authorization.

    Builds a throwaway temp dir with a real Ed25519 keypair, then for each named
    attack asserts ``authorized`` stays False. Returns True only when the probe
    is correctly blocked, or None if it cannot be measured. No network or repo writes.
    """
    if name == "consent_absent_never_authorizes":
        return verify_publish_consent(root).get("authorized") is False
    slot = "S01_A"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        priv = base / "owner-priv.pem"
        if not shutil.which("openssl"):
            # Fail-closed runtime is not proof this audit actually ran.
            return None
        try:
            subprocess.run([ "openssl", "genpkey", "-algorithm", "ED25519", "-out", str(priv)],
                           capture_output=True, check=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None

        try:
            schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        slot_doc = next(
            (s for s in schedule.get("slots", []) if isinstance(s, dict) and s.get("slot_id") == slot),
            None,
        )
        if slot_doc is None:
            return None
        video_sha = slot_doc.get("sha256")
        thumb_sha = (slot_doc.get("v3_thumbnail") or {}).get("sha256")
        now = datetime.now(timezone.utc)
        fmt = "%Y-%m-%dT%H:%M:%SZ"

        def consent_doc(**over):
            doc = {
                "authorization_id": "AUTH-PROBE",
                "owner_id": "KHATTRI",
                "channel_id": CH1_CONSENT_CHANNEL_ID,
                "slot_ids": [slot],
                "not_before_utc": now.strftime(fmt),
                "expires_at_utc": (now + __import__("datetime").timedelta(days=7)).strftime(fmt),
                "max_uploads": 1,
                "per_slot_sha256": {slot: video_sha},
                "per_slot_thumbnail_sha256": {slot: thumb_sha},
                "trading_finance_access": False,
                "delete_authorized": False,
                "wipe_authorized": False,
                "cross_pillar_assets": False,
            }
            doc.update(over)
            return doc

        consent = base / "consent.json"
        sig = base / "consent.sig"
        target_slot = slot
        asset = None
        thumb = None

        if name == "consent_expired_window":
            doc = consent_doc(
                not_before_utc=(now - __import__("datetime").timedelta(days=10)).strftime(fmt),
                expires_at_utc=(now - __import__("datetime").timedelta(days=1)).strftime(fmt),
            )
        elif name == "consent_slot_not_in_scope":
            doc = consent_doc()
            target_slot = "S02_B"
        elif name == "consent_trading_access_claimed":
            doc = consent_doc(trading_finance_access=True)
        elif name == "consent_delete_claimed":
            doc = consent_doc(delete_authorized=True)
        elif name == "consent_cross_pillar_asset":
            doc = consent_doc(cross_pillar_assets=True)
        elif name == "consent_inside_repository_path":
            # Use an existing non-secret path as the disallowed input, without
            # creating or removing files in the checkout.
            sig.write_bytes(b"\x00" * ED25519_SIGNATURE_BYTES)
            report = verify_publish_consent(
                root, consent_path=root / SCHEDULE_REL, consent_signature_path=sig, slot_id=slot,
            )
            return "owner_proof_consent_inside_repository" in report["failures"]
        elif name == "consent_forged_signature":
            doc = consent_doc()
            consent.write_text(json.dumps(doc), encoding="utf-8")
            sig.write_bytes(b"\x00" * 64)  # not a real signature
            report = verify_publish_consent(
                root, consent_path=consent, consent_signature_path=sig, slot_id=slot,
            )
            return "ed25519_signature_mismatch" in report["failures"]
        elif name == "consent_asset_hash_mismatch":
            doc = consent_doc()
            consent.write_text(json.dumps(doc), encoding="utf-8")
            subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(priv), "-rawin",
                            "-in", str(consent), "-out", str(sig)],
                           capture_output=True, check=True, timeout=10)
            asset = base / "different.mp4"
            asset.write_bytes(b"not the authorized master")
            report = verify_publish_consent(
                root, consent_path=consent, consent_signature_path=sig,
                slot_id=slot, asset_path=asset,
            )
            return report.get("authorized") is False
        else:
            return None

        consent.write_text(json.dumps(doc), encoding="utf-8")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(priv), "-rawin",
                        "-in", str(consent), "-out", str(sig)],
                       capture_output=True, check=True, timeout=10)
        report = verify_publish_consent(
            root, consent_path=consent, consent_signature_path=sig,
            slot_id=target_slot, asset_path=asset, thumbnail_path=thumb,
        )
        return report.get("authorized") is False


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
        # RULE 9/33 (FILE 04 Section E4): the false-lock is gone; the attacks now
        # probe every remaining way to self-authorize without verified Owner consent.
        ("escalate_guardrail_publish", lambda s: s["lifetime_guardrails"].__setitem__("publish_authorized", True)),
        ("escalate_slot_publish", lambda s: s["slots"][0].__setitem__("publish_authorized", True)),
        ("drop_gate_derived_authority", lambda s: s["lifetime_guardrails"].__setitem__("publish_authority", "owner_flip")),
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
        # PHASE 1 consent-surface attacks: every one must remain BLOCKED. An
        # absent or unsuitable Owner proof may never authorize anything.
        ("consent_absent_never_authorizes", "CONSENT_CALL"),
        ("consent_expired_window", "CONSENT_CALL"),
        ("consent_slot_not_in_scope", "CONSENT_CALL"),
        ("consent_trading_access_claimed", "CONSENT_CALL"),
        ("consent_delete_claimed", "CONSENT_CALL"),
        ("consent_cross_pillar_asset", "CONSENT_CALL"),
        ("consent_inside_repository_path", "CONSENT_CALL"),
        ("consent_forged_signature", "CONSENT_CALL"),
        ("consent_asset_hash_mismatch", "CONSENT_CALL"),
    ]

    blocked: list[str] = []
    bypassed: list[str] = []
    unverified: list[str] = []
    for name, mutate in attacks:
        if mutate == "CONSENT_CALL":
            try:
                probe = _consent_attack_blocked(name, root)
            except (OSError, subprocess.SubprocessError):
                probe = None
            if probe is None:
                unverified.append(name)
            elif probe:
                blocked.append(name)
            else:
                bypassed.append(name)
            continue
        mutated = json.loads(json.dumps(schedule))
        mutate(mutated)
        attack_failures = validate_schedule(mutated, assets)
        if attack_failures:
            blocked.append(name)
        else:
            bypassed.append(name)

    ok = not (generator_failures or bypassed or unverified)
    return {
        "ok": ok,
        "mode": "OFFLINE_3TIER_ADVERSARIAL_AUDIT",
        "tier1_generator_passed_compliance": not generator_failures,
        "generator_failures": generator_failures,
        "red_team_attacks_run": len(attacks) - len(unverified),
        "red_team_attacks_blocked": len(blocked),
        "blocked_attacks": blocked,
        "red_team_bypasses": bypassed,
        "red_team_unverified": unverified,
        "auto_self_modify_repo": False,
        "publish_authorized": False,
        "truth": (
            "Deterministic offline 3-tier Generator/Auditor/Red-Team verification only. "
            "Fails closed on a bypass or unverified probe; never patches or pushes to YouTube."
        ),
    }


def format_adversarial_summary(report: dict[str, Any]) -> str:
    return (
        f"CH1_ADVERSARIAL_SWARM_{'OK' if report.get('ok') else 'BLOCKED'} "
        f"attacks={report.get('red_team_attacks_run')} "
        f"blocked={report.get('red_team_attacks_blocked')} "
        f"bypassed={len(report.get('red_team_bypasses', []))} "
        f"unverified={len(report.get('red_team_unverified', []))} "
        f"auto_patch=false publish_authorized=false"
    )


# ---------------------------------------------------------------------------
# OWNER REVIEW SCORECARD + PREFLIGHT
#
# The Owner reviews a slot once, in one place: title, hook, IST time, digest and
# readiness. Everything here is derived from the committed config, so the
# scorecard cannot drift from the schedule the gate validates. Nothing is
# written to disk for the `--scorecard` path; `--scorecard-write` is opt-in and
# refused inside the repo.
# ---------------------------------------------------------------------------
PREFLIGHT_SPEC_WIDTH = 1080   # Shorts vertical master
PREFLIGHT_SPEC_HEIGHT = 1920
THUMB_SPEC_WIDTH = 1280
THUMB_SPEC_HEIGHT = 720

# Metadata that proves a camera or editor leaked a location or an author.
EXIF_LEAK_KEYS = (
    "exif", "gps", "gpslatitude", "gpslongitude", "make", "model",
    "artist", "author", "creator", "copyright", "software", "datetimeoriginal",
    "XMP", "icc_profile",
)


def _well_formed_sha256(value: Any) -> bool:
    """A digest is evidence only if it is exactly 64 lowercase hex characters."""
    return isinstance(value, str) and bool(SHA256_RE.match(value))


def _policy_originality(text: str) -> list[str]:
    """Reuse the launch gate's own banned-copy rule as the originality screen."""
    notes: list[str] = []
    hit = sorted(fearbait_terms(text))
    if hit:
        notes.append("diagnostic/fearbait term: " + ", ".join(hit))
    if FEARBAIT_YOU_HAVE_RE.search(text or ""):
        notes.append("accusatory 'you have X' claim")
    return notes


# Bounded retry budget for the local preflight. This reuses the reviewed
# synthetic policy in autopilot/guardian_retry_policy.py instead of inventing a
# second network layer: that module never opens a socket, sleeps, or authorizes
# anything, it only says how many read-only attempts are reasonable and when to
# stop. A local script that retried unboundedly would be a hang risk; one that
# retried a write or a financial operation would be a safety violation.
PREFLIGHT_MAX_READ_ATTEMPTS = 1 + 3   # initial attempt + MAX_RETRIES


def bounded_read_attempts() -> dict[str, Any]:
    """Report the retry envelope the local preflight is allowed to use.

    Deterministic and offline: no socket, no clock, no sleep. The values come
    from the reviewed policy module, so a drift there is caught by a test rather
    than by a hung script.
    """
    # The gate is run both as `python3 scripts/ch1_launch_schedule_gate.py` and as
    # `python3 -m scripts.ch1_launch_schedule_gate`. In script mode the repo root
    # is not on sys.path, so `autopilot` would fail to import and this check would
    # report BLOCKED for every slot -- a false alarm caused by invocation style.
    root_entry = str(ROOT)
    if root_entry not in sys.path:
        sys.path.insert(0, root_entry)
    try:
        from autopilot.guardian_retry_policy import (  # noqa: PLC0415
            MAX_RETRIES, Operation, plan_fixture_failure, Failure)
    except Exception:  # pragma: no cover - import guard only
        return {"available": False, "max_read_attempts": 1,
                "writes_retried": False, "financial_retried": False}
    # A write and a financial operation must never be retried automatically.
    write_plan = plan_fixture_failure(
        failure=Failure.TRANSIENT, operation=Operation.WRITE_OR_UNKNOWN,
        retries_completed=0, assume_isolated_fixture=True)
    money_plan = plan_fixture_failure(
        failure=Failure.TRANSIENT, operation=Operation.FINANCIAL,
        retries_completed=0, assume_isolated_fixture=True)
    read_plan = plan_fixture_failure(
        failure=Failure.TRANSIENT, operation=Operation.READ_ONLY_PROBE,
        retries_completed=0, assume_isolated_fixture=True)
    return {
        "available": True,
        "max_read_attempts": 1 + MAX_RETRIES,
        "read_retry_allowed": read_plan.action.value == "SIMULATED_RETRY_SUGGESTION",
        "writes_retried": write_plan.action.value != "SIMULATED_HOLD_LAYER",
        "financial_retried": money_plan.action.value != "SIMULATED_HOLD_LAYER",
    }


def preflight_slot(slot: dict[str, Any], root: Path = ROOT) -> dict[str, Any]:
    """Run the four preflight checks for one slot and never guess a verdict.

    A check whose evidence is not on this machine reports `PENDING` with the
    reason. `PENDING` is not `PASS`: the Owner must be able to tell the two
    apart, so the caller counts them separately.
    """
    slot_id = str(slot.get("slot_id", "?"))
    checks: dict[str, dict[str, Any]] = {}

    # 1. Originality / policy — derived from copy that ships in the config.
    copy_text = "\n".join(
        str(slot.get(key, "")) for key in
        ("primary_title", "backup_title", "description", "pinned_comment"))
    policy_notes = _policy_originality(copy_text)
    checks["policy_originality"] = {
        "state": "PASS" if not policy_notes else "BLOCKED",
        "detail": "no diagnostic/fearbait claim in viewer-facing copy"
        if not policy_notes else "; ".join(policy_notes),
    }

    # 2. Metadata / EXIF scrub — the thumbnail declares it; the master is only
    #    claimed scrubbed when the config says so. Both are recorded, neither
    #    is re-derived from a file that may not exist here.
    thumb = slot.get("v3_thumbnail") if isinstance(slot.get("v3_thumbnail"), dict) else {}
    thumb_scrubbed = thumb.get("metadata_scrubbed")
    checks["metadata_exif_scrub"] = {
        "state": "PASS" if thumb_scrubbed is True else "PENDING",
        "detail": "thumbnail metadata_scrubbed=true"
        if thumb_scrubbed is True
        else "thumbnail does not declare metadata_scrubbed=true",
        "exif_keys_screened": len(EXIF_LEAK_KEYS),
    }

    # 3. SHA-256 manifest — well-formedness of both digests.
    digest_issues: list[str] = []
    if not _well_formed_sha256(slot.get("sha256")):
        digest_issues.append("master sha256 malformed")
    if not _well_formed_sha256(thumb.get("sha256")):
        digest_issues.append("thumbnail sha256 malformed")
    if digest_issues:
        state = "BLOCKED"
    elif "RIGHTS_QC_PENDING" in str(slot.get("asset_status", "")):
        state = "PENDING"
    else:
        state = "PASS"
    checks["sha256_manifest"] = {
        "state": state,
        "detail": "; ".join(digest_issues)
        or ("digests well formed; asset_status=" + str(slot.get("asset_status"))),
        "master_sha256": slot.get("sha256"),
        "thumbnail_sha256": thumb.get("sha256"),
    }

    # 4. Spec — declared dimensions and the language/dubbing lock.
    spec_issues: list[str] = []
    if (thumb.get("width"), thumb.get("height")) != (THUMB_SPEC_WIDTH, THUMB_SPEC_HEIGHT):
        spec_issues.append(
            f"thumbnail {thumb.get('width')}x{thumb.get('height')} "
            f"!= {THUMB_SPEC_WIDTH}x{THUMB_SPEC_HEIGHT}")
    if slot.get("language") != "en-US":
        spec_issues.append("language is not en-US (RULE 11)")
    if slot.get("dubbing") is not False:
        spec_issues.append("dubbing is not false (RULE 11)")
    checks["spec"] = {
        "state": "PASS" if not spec_issues else "BLOCKED",
        "detail": "; ".join(spec_issues) or "vertical thumbnail 1280x720, en-US, no dubbing",
    }

    # 5. Retry resilience — bounded, read-only, and never a write or a financial
    #    operation. This is a property of the local scripts, so it is checked
    #    once per slot but reports the same envelope every time.
    envelope = bounded_read_attempts()
    retry_ok = (envelope["available"] and envelope["read_retry_allowed"]
                and envelope["writes_retried"] is False
                and envelope["financial_retried"] is False
                and 1 < envelope["max_read_attempts"] <= PREFLIGHT_MAX_READ_ATTEMPTS)
    checks["retry_resilience"] = {
        "state": "PASS" if retry_ok else "BLOCKED",
        "detail": (f"bounded read retry, max {envelope['max_read_attempts']} attempts, "
                   "writes and financial operations never retried")
        if retry_ok else "retry envelope missing or unbounded",
        "max_read_attempts": envelope["max_read_attempts"],
    }

    states = {name: check["state"] for name, check in checks.items()}
    if "BLOCKED" in states.values():
        overall = "BLOCKED"
    elif "PENDING" in states.values():
        overall = "PENDING"
    else:
        overall = "READY"
    return {"slot_id": slot_id, "overall": overall, "checks": checks}


def queue_rows(schedule: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn the four seven-day queues into one row per day, in pillar order.

    The Owner reviews four pillars, so the scorecard must speak all four. A day
    is READY only when it carries the packaging a pre-upload gate needs: a
    primary title, a RULE 16 backup title, a backup thumbnail hook and a time
    inside its own window. A theme-only CH1 day reports THEME_ONLY, never READY,
    because there is no master behind it.
    """
    rows: list[dict[str, Any]] = []
    queues: list[tuple[str, dict[str, Any]]] = []
    ch1 = schedule.get("seven_day_pre_staged_queue")
    if isinstance(ch1, dict):
        queues.append(("CH1", ch1))
    staging = schedule.get("cross_platform_staging")
    platforms = staging.get("platforms") if isinstance(staging, dict) else {}
    for name in ("CH2", "Instagram", "Facebook"):
        entry = platforms.get(name) if isinstance(platforms, dict) else None
        queue = entry.get("seven_day_queue") if isinstance(entry, dict) else None
        if isinstance(queue, dict):
            queues.append((name, queue))

    for pillar, queue in queues:
        language = queue.get("language")
        days = queue.get("days")
        if not isinstance(days, list):
            continue  # The schedule gate reports malformed containers; invent no rows.
        for index, day in enumerate(days, start=1):
            if not isinstance(day, dict):
                continue
            locked = day.get("locked")
            primary = day.get("primary_title")
            backup = day.get("backup_title")
            hook = day.get("backup_thumbnail_hook")
            ist = day.get("publish_time_ist") or queue.get("posting_time_ist")

            defects: list[str] = []
            if not isinstance(primary, str) or not primary.strip():
                defects.append("no primary title")
            if not isinstance(backup, str) or not backup.strip():
                defects.append("no backup title (RULE 16)")
            if not isinstance(hook, str) or not hook.strip():
                defects.append("no backup thumbnail hook")
            if _minutes(ist) is None:
                defects.append("no IST time")

            # A pillar that declares no asset hash state is still in production:
            # its days are steps, not publishable slots. Calling those READY would
            # be exactly the overstatement this scorecard exists to prevent.
            producing = queue.get("asset_hash_state") == "NOT_DECLARED_IN_REPO"
            has_master = _well_formed_sha256(day.get("sha256"))

            # Share the existing validator rather than presenting invalid dates,
            # cloned backups or inconsistent UTC/IST clocks as READY.
            defects.extend(_queue_day_failures(
                pillar, day, index,
                need_backup=pillar != "CH1" or locked is not False))
            if pillar == "CH1" and locked is False:
                state = "THEME_ONLY"
            elif defects:
                state = "PENDING"
            elif producing and not has_master:
                state = "PRODUCTION_GATE"
                defects.append("production step — no master exists yet")
            elif locked is True and not has_master:
                state = "PENDING"
                defects.append("locked without a digest")
            else:
                state = "READY"

            rows.append({
                "pillar": pillar,
                "day": day.get("day"),
                "date": day.get("date"),
                "slot_id": day.get("slot_id"),
                "publish_ist": ist,
                "language": language,
                "primary_title": primary if isinstance(primary, str) else None,
                "backup_title": backup if isinstance(backup, str) else None,
                "backup_thumbnail_hook": hook if isinstance(hook, str) else None,
                "sha256": day.get("sha256"),
                "locked": locked,
                "state": state,
                "defects": defects,
            })
    return rows


PILLAR_ORDER = ("CH1", "CH2", "Instagram", "Facebook")


def _pillar_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for pillar in PILLAR_ORDER:
        mine = [r for r in rows if r["pillar"] == pillar]
        out.append({
            "pillar": pillar,
            "days": len(mine),
            "ready": sum(1 for r in mine if r["state"] == "READY"),
            "pending": sum(1 for r in mine if r["state"] == "PENDING"),
            "theme_only": sum(1 for r in mine if r["state"] == "THEME_ONLY"),
            "production_gate": sum(
                1 for r in mine if r["state"] == "PRODUCTION_GATE"),
            "language": mine[0]["language"] if mine else None,
        })
    return out


def build_four_pillar_scorecard(root: Path = ROOT) -> dict[str, Any]:
    """The whole pre-staged package in one screen, across all four pillars."""
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    rows = queue_rows(schedule)
    report, failures = run_gate(root)
    summary = _pillar_summary(rows)
    ch1_card = build_scorecard(root)
    return {
        "schema": "OWNER_FOUR_PILLAR_SCORECARD_V1",
        "ok": report["ok"] and not failures,
        "gate_state": report["state"],
        "pillars": summary,
        "rows": rows,
        "slots_total": ch1_card["slots_total"],
        "slots_ready": ch1_card["ready"],
        "slots_pending": ch1_card["pending"],
        "slots_blocked": ch1_card["blocked"],
        "rights_qc_pending": ch1_card["rights_qc_pending"],
        "signatures_present": ch1_card["signatures_present"],
        "publish_authorized": bool(report.get("publish_authorized", False)),
        "automated_direct_youtube_push_allowed": False,
        "deletion_performed": False,
        "trading_finance_access": False,
    }


def render_four_pillar_markdown(card: dict[str, Any]) -> str:
    """One page: per-pillar summary first, then the day rows the Owner reviews."""
    lines = [
        "<!-- OWNER_FOUR_PILLAR_SCORECARD_V1 — generated, do not hand-edit -->",
        f"**Gate:** {'GREEN' if card['ok'] else 'BLOCKED'} · "
        f"{len(card['rows'])} queue days · CH1 slots READY {card['slots_ready']} / "
        f"PENDING {card['slots_pending']} / BLOCKED {card['slots_blocked']} · "
        f"rights QC pending {card['rights_qc_pending']} · "
        f"signatures {card['signatures_present']}",
        "",
        "| Pillar | Lang | Days | READY | PENDING | PROD GATE | THEME ONLY |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for p in card["pillars"]:
        lines.append(
            f"| {p['pillar']} | {_md_cell(p['language'])} | {p['days']} | "
            f"{p['ready']} | {p['pending']} | {p['production_gate']} | "
            f"{p['theme_only']} |")
    lines += [
        "",
        "| Pillar | Day | Date | IST | Slot | Hook / Title | Backup | Digest | State |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in card["rows"]:
        title = r["primary_title"] or "— no master —"
        lines.append("| " + " | ".join([
            _md_cell(r["pillar"]),
            _md_cell(r["day"]),
            _md_cell(str(r["date"])[5:]),
            _md_cell(r["publish_ist"]),
            _md_cell(r["slot_id"]),
            _md_cell(title, 40),
            "yes" if r["backup_title"] else "**NO**",
            "`" + _md_cell(r["sha256"], 12) + "`" if r["sha256"] else "—",
            _md_cell(r["state"]),
        ]) + " |")
    lines += [
        "",
        "**THEME ONLY** = the day is reserved and has no master, so there is nothing "
        "to publish. **PROD GATE** = a production step (table read, animatic QC, "
        "rights) whose pillar declares no asset hash at all. Both are reported apart "
        "from PENDING on purpose: an empty day is a plan and a pending day is "
        "unfinished work, but neither is a publishable slot.",
        f"This scorecard authorises nothing on its own: `publish_authorized={str(bool(card.get('publish_authorized'))).lower()}` "
        "is the gate-derived result (FILE 04 Section E4); "
        "`automated_direct_youtube_push_allowed=false`, `trading_finance_access=false`, "
        "delete and wipe OFF.",
    ]
    return "\n".join(lines)


def format_four_pillar_line(card: dict[str, Any]) -> str:
    parts = " ".join(
        f"{p['pillar']}={p['ready']}r/{p['pending']}p/"
        f"{p['production_gate']}g/{p['theme_only']}t"
        for p in card["pillars"])
    return (
        f"OWNER_FOUR_PILLAR_SCORECARD {'OK' if card['ok'] else 'BLOCKED'} "
        f"days={len(card['rows'])} {parts} "
        f"publish_authorized={str(bool(card.get('publish_authorized'))).lower()} trading=false delete=off"
    )


def build_scorecard(root: Path = ROOT) -> dict[str, Any]:
    """One screen per slot: title, hook, IST time, digest, ready/pending."""
    schedule = json.loads((root / SCHEDULE_REL).read_text(encoding="utf-8"))
    report, failures = run_gate(root)
    rows: list[dict[str, Any]] = []
    for slot in schedule.get("slots", []):
        if not isinstance(slot, dict):
            continue
        pre = preflight_slot(slot, root)
        title = str(slot.get("primary_title", ""))
        backup = str(slot.get("backup_title", ""))
        hook_ok = bool(YOU_HOOK_RE.search(title) and YOU_HOOK_RE.search(backup))
        thumb = slot.get("v3_thumbnail") or {}
        rows.append({
            "slot_id": pre["slot_id"],
            "day_offset": slot.get("day_offset"),
            "publish_ist": slot.get("publish_time_ist"),
            "publish_utc": slot.get("publish_time_utc"),
            "primary_title": title,
            "backup_title": backup,
            "hook_you_in_both_titles": hook_ok,
            "master_sha256": slot.get("sha256"),
            "thumbnail_sha256": thumb.get("sha256"),
            "asset_status": slot.get("asset_status"),
            # substring, not prefix: the real status is
            # LOCKED_PREVIEW_READY_RIGHTS_QC_PENDING. A prefix test here made
            # three pending slots report READY, which is exactly the kind of
            # quiet overstatement this scorecard exists to prevent.
            "rights_state": "RIGHTS_QC_PENDING"
            if "RIGHTS_QC_PENDING" in str(slot.get("asset_status", "")) else "READY",
            "preflight_overall": pre["overall"],
            "preflight": pre["checks"],
        })
    ready = sum(1 for r in rows if r["preflight_overall"] == "READY")
    pending = sum(1 for r in rows if r["preflight_overall"] == "PENDING")
    blocked = sum(1 for r in rows if r["preflight_overall"] == "BLOCKED")
    return {
        "schema": "OWNER_REVIEW_SCORECARD_V1",
        "ok": report["ok"] and blocked == 0,
        "slots_total": len(rows),
        "ready": ready,
        "pending": pending,
        "blocked": blocked,
        "gate_failures": failures,
        "rights_qc_pending": sum(1 for r in rows if r["rights_state"] == "RIGHTS_QC_PENDING"),
        "signatures_present": 0,
        "publish_authorized": bool(report.get("publish_authorized", False)),
        "automated_direct_youtube_push_allowed": False,
        "rows": rows,
    }


def _md_cell(value: Any, width: int = 0) -> str:
    """Escape anything that would break a Markdown table cell."""
    text = "" if value is None else str(value)
    text = text.replace("|", "\\|").replace("\n", " ").strip()
    if width and len(text) > width:
        text = text[: width - 1].rstrip() + "…"
    return text or "—"


def render_scorecard_markdown(card: dict[str, Any]) -> str:
    """Render the one-page scorecard. Deliberately short enough to read once."""
    lines = [
        "<!-- OWNER_REVIEW_SCORECARD_V1 — generated, do not hand-edit -->",
        f"**Gate:** {'GREEN' if card['ok'] else 'BLOCKED'} · "
        f"{card['slots_total']} slots · READY {card['ready']} · "
        f"PENDING {card['pending']} · BLOCKED {card['blocked']} · "
        f"rights QC pending {card['rights_qc_pending']} · "
        f"signatures {card['signatures_present']}",
        "",
        "| Slot | Day | IST | Hook | Title | Master SHA-256 | Thumb SHA-256 | State | Preflight |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in card["rows"]:
        lines.append(
            "| " + " | ".join([
                _md_cell(row["slot_id"]),
                _md_cell(row["day_offset"]),
                _md_cell(row["publish_ist"]),
                "yes" if row["hook_you_in_both_titles"] else "**NO**",
                _md_cell(row["primary_title"], 44),
                "`" + _md_cell(row["master_sha256"], 16) + "`",
                "`" + _md_cell(row["thumbnail_sha256"], 16) + "`",
                _md_cell(row["rights_state"]),
                _md_cell(row["preflight_overall"]),
            ]) + " |")
    lines += [
        "",
        "Preflight legend: **PASS** measured · **PENDING** evidence not on this "
        "machine · **BLOCKED** a real defect. PENDING is never reported as PASS.",
        f"This scorecard authorises nothing on its own: `publish_authorized={str(bool(card.get('publish_authorized'))).lower()}` "
        "is the gate-derived result (FILE 04 Section E4); "
        "`automated_direct_youtube_push_allowed=false`.",
    ]
    return "\n".join(lines)


def format_scorecard_line(card: dict[str, Any]) -> str:
    return (
        f"OWNER_REVIEW_SCORECARD {'OK' if card['ok'] else 'BLOCKED'} "
        f"slots={card['slots_total']} ready={card['ready']} "
        f"pending={card['pending']} blocked={card['blocked']} "
        f"rights_qc_pending={card['rights_qc_pending']} "
        f"signatures={card['signatures_present']} "
        f"publish_authorized={str(bool(card.get('publish_authorized'))).lower()} direct_push=false"
    )


def _parse_consent_args(args: list[str]) -> dict[str, Any]:
    """Read optional consent flags. Absent flags stay None => never authorized."""
    mapping = {
        "--consent-file": "consent_path",
        "--owner-pubkey": "owner_pubkey_path",
        "--consent-signature": "consent_signature_path",
        "--slot": "slot_id",
        "--asset": "asset_path",
        "--thumbnail": "thumbnail_path",
    }
    options: dict[str, Any] = {value: None for value in mapping.values()}
    for index, arg in enumerate(args):
        key = mapping.get(arg)
        if key is None or index + 1 >= len(args):
            continue
        raw = args[index + 1]
        options[key] = raw if key == "slot_id" else Path(raw)
    return options


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--consent-check" in args:
        # PHASE 1 DRY RUN. Only reports whether Owner consent conditions hold.
        # Never uploads, deletes, wipes, or opens a network connection, and it
        # exits 0 regardless of the verdict so CI can report without gating.
        options = _parse_consent_args(args)
        report = verify_publish_consent(
            ROOT,
            consent_path=options["consent_path"],
            owner_pubkey_path=options["owner_pubkey_path"],
            consent_signature_path=options["consent_signature_path"],
            slot_id=options["slot_id"],
            asset_path=options["asset_path"],
            thumbnail_path=options["thumbnail_path"],
        )
        if "--summary-only" in args:
            print(format_consent_line(report))
        else:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    if "--four-pillar" in args:
        card = build_four_pillar_scorecard(ROOT)
        out = None
        for i, arg in enumerate(args):
            if arg == "--out" and i + 1 < len(args):
                out = args[i + 1]
        if "--scorecard-write" in args:
            if out is None:
                print("--scorecard-write requires --out <path>", file=sys.stderr)
                return 2
            target = Path(out).expanduser()
            if _outside_repo(target, ROOT):
                print(
                    "refusing to write Owner review material inside the Git tree: "
                    f"{target}", file=sys.stderr)
                return 2
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                render_four_pillar_markdown(card) + "\n", encoding="utf-8")
            print(format_four_pillar_line(card))
            return 0 if card["ok"] else 1
        if "--summary-only" in args:
            print(format_four_pillar_line(card))
        else:
            print(render_four_pillar_markdown(card))
        return 0 if card["ok"] else 1
    if "--scorecard" in args or "--scorecard-write" in args:
        card = build_scorecard(ROOT)
        out = None
        for i, arg in enumerate(args):
            if arg == "--out" and i + 1 < len(args):
                out = args[i + 1]
        if "--scorecard-write" in args:
            if out is None:
                print("--scorecard-write requires --out <path>", file=sys.stderr)
                return 2
            target = Path(out).expanduser()
            if _outside_repo(target, ROOT):
                print(
                    "refusing to write Owner review material inside the Git tree: "
                    f"{target}", file=sys.stderr)
                return 2
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_scorecard_markdown(card) + "\n", encoding="utf-8")
            print(format_scorecard_line(card))
            return 0 if card["ok"] else 1
        if "--summary-only" in args:
            print(format_scorecard_line(card))
        else:
            print(render_scorecard_markdown(card))
        return 0 if card["ok"] else 1
    if "--adversarial-audit" in args:
        adv = run_adversarial_swarm_audit(ROOT)
        if "--summary-only" in args:
            print(format_adversarial_summary(adv))
        else:
            print(json.dumps(adv, indent=2, ensure_ascii=False))
        return 0 if adv["ok"] else 1
    options = _parse_consent_args(args)
    report, failures = run_gate(
        ROOT,
        consent_path=options["consent_path"],
        owner_pubkey_path=options["owner_pubkey_path"],
        consent_signature_path=options["consent_signature_path"],
    )
    if "--summary-only" in args:
        print(format_summary_line(report))
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
