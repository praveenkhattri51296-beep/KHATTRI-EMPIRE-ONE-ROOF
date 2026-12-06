#!/usr/bin/env python3
"""Owner-approval-gated voice-lock verification and bounded repair primitive.

This module is deliberately not wired into any publisher or workflow yet.
The preference file must carry a valid owner approval and explicit automation
switches before this primitive can repair or publish anything. It never chooses
a voice: repair callbacks receive only the exact owner-approved provider ID.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
PREFERENCES_REL = Path("config/owner-voice-theme-preferences.json")
HEAL_LOG_REL = Path("state/voice-theme-heal-log.json")
MANIFEST_SCHEMA = "OWNER_VOICE_RENDER_RECEIPT_V1"
HEAL_LOG_SCHEMA = "OWNER_VOICE_THEME_HEAL_LOG_V1"
MAX_PREFERENCES_BYTES = 256 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_REPAIR_ATTEMPTS = 2
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CHANNELS = {"CH1": "CH1", "CH3": "CH3", "INSTAGRAM": "Instagram"}


class VoiceThemeLockError(RuntimeError):
    """Fail-closed error carrying a stable machine-readable reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _read_json(path: Path, *, limit: int) -> tuple[dict[str, Any], bytes]:
    if path.is_symlink() or not path.is_file():
        raise VoiceThemeLockError("INPUT_MISSING_OR_UNSAFE", f"missing or unsafe JSON file: {path.name}")
    try:
        raw = path.read_bytes()
        if len(raw) > limit:
            raise VoiceThemeLockError("INPUT_TOO_LARGE", f"JSON file exceeds {limit} bytes: {path.name}")
        value = json.loads(raw.decode("utf-8"))
    except VoiceThemeLockError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VoiceThemeLockError("INPUT_INVALID", f"invalid JSON file: {path.name}") from exc
    if not isinstance(value, dict):
        raise VoiceThemeLockError("INPUT_INVALID", f"JSON root is not an object: {path.name}")
    return value, raw


def _root_file(root: Path, relative: Path, *, must_exist: bool = True) -> Path:
    root = Path(root).resolve()
    path = root / relative
    cursor = root
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise VoiceThemeLockError("PATH_UNSAFE", f"symlink not allowed: {relative.as_posix()}")
    try:
        resolved = path.resolve(strict=must_exist)
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise VoiceThemeLockError("PATH_UNSAFE", f"path escapes or is missing: {relative.as_posix()}") from exc
    return resolved


def canonical_channel(channel: str) -> str:
    if not isinstance(channel, str):
        raise VoiceThemeLockError("CHANNEL_INVALID", "channel must be a string")
    canonical = CHANNELS.get(channel.strip().upper())
    if canonical is None:
        raise VoiceThemeLockError("CHANNEL_INVALID", f"unsupported voice-lock channel: {channel!r}")
    return canonical


def preference_digest(document: dict[str, Any]) -> str:
    """Digest the exact proposed identities, visual personas, blacklist and automation policy.

    Approval metadata is intentionally excluded so recording an approval does
    not change the lock it approves. This is the same canonical digest printed
    on the owner-review frame.
    """
    payload = {
        "channels": document.get("channels"),
        "rejected_voice_ids": document.get("rejected_voice_ids"),
        "automation_proposal": document.get("automation_proposal"),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _voice_rejected(voice_id: str, rejected_ids: set[str]) -> bool:
    candidate = voice_id.strip().casefold()
    tokens = {token.casefold() for token in re.split(r"[:/\\]", candidate) if token}
    rejected = {item.casefold() for item in rejected_ids}
    return candidate in rejected or bool(tokens & rejected)


def _load_approved_lock(root: Path) -> tuple[dict[str, Any], str, set[str]]:
    path = _root_file(root, PREFERENCES_REL)
    document, _raw = _read_json(path, limit=MAX_PREFERENCES_BYTES)
    if document.get("schema") != "OWNER_VOICE_THEME_PREFERENCES_V1" or type(document.get("version")) is not int:
        raise VoiceThemeLockError("LOCK_SCHEMA_INVALID", "voice/theme lock schema or version is invalid")
    if document.get("approval_state") != "APPROVED_OWNER_LOCK":
        raise VoiceThemeLockError("OWNER_APPROVAL_PENDING", "voice/theme preference lock is not owner-approved")
    approval = document.get("owner_approval")
    if not isinstance(approval, dict) or approval.get("approved") is not True:
        raise VoiceThemeLockError("OWNER_APPROVAL_PENDING", "owner approval record is not affirmative")
    if not isinstance(approval.get("approved_by"), str) or not approval["approved_by"].strip():
        raise VoiceThemeLockError("APPROVAL_BINDING_INVALID", "approval has no owner identity")
    if not isinstance(approval.get("approved_at_utc"), str) or not approval["approved_at_utc"].strip():
        raise VoiceThemeLockError("APPROVAL_BINDING_INVALID", "approval has no UTC timestamp")
    if not isinstance(approval.get("approval_digest"), str):
        raise VoiceThemeLockError("APPROVAL_BINDING_INVALID", "approval digest is missing")
    digest = preference_digest(document)
    if not SHA256_RE.fullmatch(approval["approval_digest"]) or approval["approval_digest"] != digest:
        raise VoiceThemeLockError("APPROVAL_BINDING_INVALID", "approval digest does not match the current preference lock")

    rejected_value = document.get("rejected_voice_ids")
    if (
        not isinstance(rejected_value, list)
        or not rejected_value
        or any(not isinstance(value, str) or not value.strip() for value in rejected_value)
        or len(set(rejected_value)) != len(rejected_value)
    ):
        raise VoiceThemeLockError("REJECT_LIST_INVALID", "rejected voice ID list is missing or invalid")
    rejected = set(rejected_value)
    channels = document.get("channels")
    if not isinstance(channels, dict):
        raise VoiceThemeLockError("CHANNEL_LOCKS_INVALID", "channel lock map is missing")
    for channel in CHANNELS.values():
        row = channels.get(channel)
        voice = row.get("voice") if isinstance(row, dict) else None
        voice_id = voice.get("owner_approved_voice_id") if isinstance(voice, dict) else None
        if (
            not isinstance(voice_id, str)
            or not voice_id.strip()
            or voice.get("approval_state") != "OWNER_APPROVED"
            or _voice_rejected(voice_id, rejected)
        ):
            raise VoiceThemeLockError("CHANNEL_VOICE_UNAPPROVED", f"{channel} voice is missing, unapproved, or rejected")
    automation = document.get("automation_proposal")
    automation = automation if isinstance(automation, dict) else {}
    if automation.get("effective_auto_heal_enabled_now") is not True:
        raise VoiceThemeLockError("AUTO_HEAL_DISABLED", "voice-lock auto-heal switch is not enabled")
    if automation.get("effective_auto_publish_enabled_now") is not True:
        raise VoiceThemeLockError("AUTO_PUBLISH_DISABLED", "post-repair publish switch is not enabled")
    if automation.get("publishing_authorized_now") is not True:
        raise VoiceThemeLockError("PUBLISH_NOT_AUTHORIZED", "voice-lock preference does not authorize post-repair publish")
    after = automation.get("after_owner_approval")
    after = after if isinstance(after, dict) else {}
    attempts = after.get("max_repair_attempts_per_asset")
    if type(attempts) is not int or not 1 <= attempts <= MAX_REPAIR_ATTEMPTS:
        raise VoiceThemeLockError("REPAIR_POLICY_INVALID", "repair attempt limit must be between one and two")
    return document, digest, rejected


def approved_voice_id(channel: str, *, root: Path = ROOT) -> str:
    canonical = canonical_channel(channel)
    document, _digest, _rejected = _load_approved_lock(root)
    return str(document["channels"][canonical]["voice"]["owner_approved_voice_id"])


def _safe_video_path(root: Path, video_path: Path) -> tuple[Path, str]:
    root = Path(root).resolve()
    path = Path(video_path)
    if not path.is_absolute():
        path = root / path
    try:
        if path.is_symlink():
            raise ValueError("video path is a symlink")
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file() or resolved.stat().st_size <= 0:
            raise ValueError("video file is empty or not regular")
    except (OSError, RuntimeError, ValueError) as exc:
        raise VoiceThemeLockError("VIDEO_UNSAFE_OR_MISSING", "rendered video is missing or outside the repository") from exc
    digest = hashlib.sha256()
    try:
        with resolved.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise VoiceThemeLockError("VIDEO_UNREADABLE", "rendered video could not be hashed") from exc
    return resolved, digest.hexdigest()


def voice_receipt_path(video_path: Path) -> Path:
    return Path(video_path).with_name(Path(video_path).name + ".voice.json")


def write_voice_render_receipt(
    channel: str,
    video_path: Path,
    actual_voice_id: str,
    *,
    root: Path = ROOT,
) -> Path:
    """Write a hash-bound receipt only for the exact approved, non-rejected voice."""
    canonical = canonical_channel(channel)
    document, digest, rejected = _load_approved_lock(root)
    expected = str(document["channels"][canonical]["voice"]["owner_approved_voice_id"])
    if not isinstance(actual_voice_id, str) or actual_voice_id != expected:
        raise VoiceThemeLockError("RENDERED_VOICE_MISMATCH", "renderer did not report the exact owner-approved voice")
    if _voice_rejected(actual_voice_id, rejected):
        raise VoiceThemeLockError("REJECTED_VOICE", "rejected voice IDs cannot receive a render receipt")
    safe_video, video_sha256 = _safe_video_path(root, video_path)
    root_resolved = Path(root).resolve()
    relative = safe_video.relative_to(root_resolved).as_posix()
    receipt = {
        "schema": MANIFEST_SCHEMA,
        "channel": canonical,
        "video_path": relative,
        "video_sha256": video_sha256,
        "actual_voice_id": actual_voice_id,
        "preference_digest": digest,
        "rendered_at_utc": datetime.now(timezone.utc).isoformat(),
        "authorizes_publish": False,
    }
    out = voice_receipt_path(safe_video)
    if out.exists() and out.is_symlink():
        raise VoiceThemeLockError("RECEIPT_PATH_UNSAFE", "voice receipt path is a symlink")
    _atomic_json_write(out, receipt, root=root_resolved, max_bytes=MAX_MANIFEST_BYTES)
    return out


def _read_voice_receipt(
    channel: str,
    video_path: Path,
    *,
    root: Path,
    lock_digest: str,
    rejected: set[str],
) -> tuple[bool, str, Path]:
    canonical = canonical_channel(channel)
    safe_video, video_sha = _safe_video_path(root, video_path)
    receipt_path = voice_receipt_path(safe_video)
    try:
        document, _raw = _read_json(receipt_path, limit=MAX_MANIFEST_BYTES)
    except VoiceThemeLockError as exc:
        return False, exc.code, safe_video
    receipt_rel = safe_video.relative_to(Path(root).resolve()).as_posix()
    voice_id = document.get("actual_voice_id")
    if (
        document.get("schema") != MANIFEST_SCHEMA
        or document.get("channel") != canonical
        or document.get("video_path") != receipt_rel
        or document.get("video_sha256") != video_sha
        or document.get("preference_digest") != lock_digest
        or document.get("authorizes_publish") is not False
        or not isinstance(voice_id, str)
        or not voice_id.strip()
    ):
        return False, "VOICE_RECEIPT_MISMATCH", safe_video
    if _voice_rejected(voice_id, rejected):
        return False, "REJECTED_RENDERED_VOICE", safe_video
    return True, voice_id, safe_video


def _atomic_json_write(path: Path, payload: dict[str, Any], *, root: Path, max_bytes: int) -> None:
    root = Path(root).resolve()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.resolve(strict=True).relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise VoiceThemeLockError("WRITE_PATH_UNSAFE", "JSON destination is outside root or unsafe") from exc
    if path.is_symlink():
        raise VoiceThemeLockError("WRITE_PATH_UNSAFE", "JSON destination is a symlink")
    raw = (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    if len(raw) > max_bytes:
        raise VoiceThemeLockError("OUTPUT_TOO_LARGE", "JSON output exceeds its configured bound")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except OSError as exc:
        raise VoiceThemeLockError("WRITE_FAILED", f"could not write {path.name}") from exc
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def _append_heal_event(root: Path, event: dict[str, Any]) -> None:
    path = _root_file(root, HEAL_LOG_REL, must_exist=False)
    if path.exists():
        document, _raw = _read_json(path, limit=MAX_LOG_BYTES)
        if document.get("schema") != HEAL_LOG_SCHEMA or not isinstance(document.get("events"), list):
            raise VoiceThemeLockError("HEAL_LOG_INVALID", "existing voice heal log schema is invalid")
        events = document["events"]
    else:
        events = []
    events.append(event)
    # Retain a bounded tail to keep the persistent audit file small.
    payload = {"schema": HEAL_LOG_SCHEMA, "events": events[-1000:]}
    _atomic_json_write(path, payload, root=Path(root).resolve(), max_bytes=MAX_LOG_BYTES)


def publish_after_voice_lock(
    channel: str,
    video_path: Path,
    *,
    rerender: Callable[[str, Path], Path | dict[str, Any]] | None,
    publish: Callable[[Path], Any],
    root: Path = ROOT,
) -> Any:
    """Verify, optionally repair at most twice, then invoke the existing publisher.

    The function refuses while approval/automation switches are pending. A
    successful repair is logged durably before the publisher callback runs.
    The callback must still enforce all existing channel-specific rights, QC,
    quota, deduplication, and release gates.
    """
    if not callable(publish):
        raise VoiceThemeLockError("PUBLISH_CALLBACK_MISSING", "existing publisher callback is required")
    canonical = canonical_channel(channel)
    document, digest, rejected = _load_approved_lock(root)
    voice_id = str(document["channels"][canonical]["voice"]["owner_approved_voice_id"])
    if _voice_rejected(voice_id, rejected):
        raise VoiceThemeLockError("REJECTED_APPROVED_VOICE", "owner-approved voice is on the rejected list")
    ok, status, safe_video = _read_voice_receipt(
        canonical, video_path, root=root, lock_digest=digest, rejected=rejected
    )
    if ok and status == voice_id:
        return publish(safe_video)

    automation = document["automation_proposal"]
    after = automation["after_owner_approval"]
    max_attempts = after["max_repair_attempts_per_asset"]
    if not callable(rerender):
        raise VoiceThemeLockError("RERENDER_CALLBACK_MISSING", f"voice mismatch cannot be repaired ({status})")

    for attempt in range(1, max_attempts + 1):
        try:
            result = rerender(voice_id, safe_video)
            candidate_path = Path(result.get("video_path")) if isinstance(result, dict) else Path(result)
            valid, observed, verified_path = _read_voice_receipt(
                canonical, candidate_path, root=root, lock_digest=digest, rejected=rejected
            )
            if valid and observed == voice_id:
                _append_heal_event(root, {
                    "at_utc": datetime.now(timezone.utc).isoformat(),
                    "channel": canonical,
                    "video_sha256": _safe_video_path(root, verified_path)[1],
                    "preference_digest": digest,
                    "attempt": attempt,
                    "outcome": "HEALED_EXACT_OWNER_VOICE",
                })
                return publish(verified_path)
            outcome = "RENDERED_VOICE_REJECTED" if observed == "REJECTED_RENDERED_VOICE" else "RENDER_RECEIPT_MISMATCH"
        except VoiceThemeLockError as exc:
            outcome = f"REPAIR_BLOCKED_{exc.code}"
        except Exception as exc:  # noqa: BLE001 - callback failure is a logged hold
            outcome = f"REPAIR_CALLBACK_FAILED_{type(exc).__name__}"
        _append_heal_event(root, {
            "at_utc": datetime.now(timezone.utc).isoformat(),
            "channel": canonical,
            "video_sha256": _safe_video_path(root, safe_video)[1],
            "preference_digest": digest,
            "attempt": attempt,
            "outcome": outcome,
        })
    raise VoiceThemeLockError("VOICE_REPAIR_EXHAUSTED", f"voice mismatch remained after {max_attempts} bounded repair attempts")
