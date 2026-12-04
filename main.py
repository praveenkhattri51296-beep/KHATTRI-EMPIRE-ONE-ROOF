#!/usr/bin/env python3
"""Creator control-plane CLI. External actions remain fail-closed by default."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

SLUG_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,78}[a-z0-9])?\Z")
CHANNEL_ID_PATTERN = re.compile(r"UC[A-Za-z0-9_-]{20,24}\Z")
# R-HASH evidence shape: a real lowercase sha256 digest, nothing shorter.
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
ROOT = Path(__file__).resolve().parent
CH1_LAUNCH_SCHEDULE_REL = Path("config/ch1-youtube-launch-schedule.json")
YT_ALLOWED_SCOPES = frozenset({
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
})
YT_ALLOWED_PRIVACY = frozenset({"private", "unlisted"})
YT_FORBIDDEN_EXACT_SCOPES = frozenset({
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtubepartner",
})
YT_FORBIDDEN_SCOPE_SUBSTRINGS = (
    "gmail",
    "mail.google.com",
    "drive",
    "cloud-platform",
    "userinfo",
    "contacts",
    "photos",
    "calendar",
    "force-ssl",
    "youtubepartner",
)


def validate_slug(value: str) -> str:
    if not isinstance(value, str) or not SLUG_PATTERN.fullmatch(value):
        raise ValueError("slug must be 1-80 lowercase letters, digits, underscores, or hyphens; it must start and end with a letter or digit")
    return value


def audit_youtube_oauth_scopes(scopes: list[str] | tuple[str, ...]) -> dict[str, Any]:
    """Fail-closed least-privilege firewall for YouTube OAuth scopes.

    Allows ONLY youtube.upload and youtube.readonly so personal Google data
    (Gmail/Drive/Contacts/Photos) and video deletion (youtube / force-ssl)
    are mathematically inaccessible even to the tool itself.
    """
    if not isinstance(scopes, (list, tuple)) or not scopes:
        return {
            "ok": False,
            "state": "OAUTH_SCOPE_EMPTY_REJECTED",
            "allowed_scopes": sorted(YT_ALLOWED_SCOPES),
            "failures": ["oauth_scopes_empty"],
            "delete_video_possible": False,
            "personal_google_data_accessible": False,
        }
    cleaned = [str(s).strip() for s in scopes if str(s).strip()]
    failures: list[str] = []
    for scope in cleaned:
        low = scope.casefold()
        if low in YT_FORBIDDEN_EXACT_SCOPES:
            failures.append(f"forbidden_delete_or_full_scope:{scope}")
            continue
        if any(tok in low for tok in YT_FORBIDDEN_SCOPE_SUBSTRINGS):
            failures.append(f"forbidden_personal_or_broad_scope:{scope}")
            continue
        if scope not in YT_ALLOWED_SCOPES:
            failures.append(f"unapproved_scope:{scope}")
    ok = not failures and bool(cleaned)
    return {
        "ok": ok,
        "state": "LEAST_PRIVILEGE_YT_SCOPES_VERIFIED" if ok else "OAUTH_SCOPE_FIREWALL_BLOCKED",
        "verified_scopes": sorted(set(cleaned)) if ok else [],
        "allowed_scopes": sorted(YT_ALLOWED_SCOPES),
        "delete_video_possible": False,
        "personal_google_data_accessible": False,
        "failures": failures,
    }


def _validate_rfc3339_timestamp(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("publish_at must be a non-empty RFC-3339 timestamp with timezone")
    candidate = value.strip()
    norm = candidate[:-1] + "+00:00" if candidate.endswith("Z") else candidate
    try:
        dt = datetime.fromisoformat(norm)
    except ValueError as exc:
        raise ValueError("publish_at must be valid RFC-3339 (e.g. 2026-11-24T20:30:00+05:30)") from exc
    if dt.tzinfo is None:
        raise ValueError("publish_at must include explicit timezone offset (e.g. +05:30 or Z)")
    return candidate


CH1_SESSION_SCOPES = ("youtube.upload", "youtube.readonly")
OAUTH_TOKEN_FILENAME = "ch1-youtube-oauth.json"
PRIVATE_VAULT_ENV = "KHATTRI_PRIVATE_VAULT"


def default_private_vault() -> Path:
    """Owner private vault. Never inside the Git tree, never a synced folder.

    Mirrors the blind_inspector contract: private material lives only under the
    Owner's local private vault, never in Drive/Dropbox/OneDrive.
    """
    override = os.environ.get(PRIVATE_VAULT_ENV)
    if override:
        return Path(override).expanduser()
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        return Path(local_appdata) / "KhattriSovereignCore" / "private-vault"
    return Path.home() / ".khattri-sovereign-core" / "private-vault"


def assert_vault_is_private(vault: Path, root: Path = ROOT) -> Path:
    """Fail closed unless the vault is a real directory outside Git and off-cloud."""
    resolved = vault.expanduser().resolve()
    if resolved.is_symlink():
        raise ValueError("vault_must_not_be_symlink")
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        pass
    else:
        raise ValueError("vault_inside_repository_rejected")
    folded = str(resolved).casefold()
    for marker in ("google drive", "googledrive", "dropbox", "onedrive", "icloud", "box sync"):
        if marker in folded:
            raise ValueError(f"vault_inside_synced_folder_rejected:{marker}")
    return resolved


def load_oauth_session(vault: Path, root: Path = ROOT) -> dict[str, Any]:
    """Load the Owner OAuth session from the private vault only.

    The session file is never read from the repository, from a synced folder, or
    from an environment variable. Missing file, symlink, oversized or malformed
    content all fail closed.
    """
    vault = assert_vault_is_private(vault, root)
    token_path = vault / OAUTH_TOKEN_FILENAME
    if token_path.is_symlink() or not token_path.is_file():
        raise ValueError("oauth_session_missing_in_private_vault")
    if not 0 < token_path.stat().st_size <= 64 * 1024:
        raise ValueError("oauth_session_size_invalid")
    try:
        session = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("oauth_session_unreadable_or_invalid_json") from exc
    if not isinstance(session, dict):
        raise ValueError("oauth_session_not_object")
    for key in ("client_id", "client_secret", "refresh_token"):
        value = session.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"oauth_session_missing_{key}")
    scope = session.get("scope")
    scopes = scope.split() if isinstance(scope, str) else list(scope or [])
    audit = audit_youtube_oauth_scopes(scopes)
    if not audit["ok"]:
        raise ValueError("oauth_session_scope_firewall_blocked:" + ",".join(audit["failures"]))
    return session


def verify_owner_consent_for_slot(
    root: Path = ROOT,
    *,
    slot_id: str,
    consent_path: Path,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path,
) -> dict[str, Any]:
    """Delegate to the single CH1 consent authority; never reimplement it."""
    from scripts.ch1_launch_schedule_gate import verify_publish_consent

    return verify_publish_consent(
        root,
        consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path,
        slot_id=slot_id,
    )


def build_upload_execution_gate(
    root: Path = ROOT,
    *,
    slot_id: str,
    vault: Path | None = None,
    consent_path: Path | None = None,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path | None = None,
    asset_path: Path | None = None,
    thumbnail_path: Path | None = None,
) -> dict[str, Any]:
    """Check the offline CH1 preconditions WITHOUT any network call.

    Order is deliberate: consent first (cheapest, most authoritative), then the
    vault, then the OAuth scope firewall, then asset hash binding. The report is
    the only thing CI or the Owner laptop may act on, and it is closed by
    default: any missing input leaves ``upload_authorized`` False.
    """
    report: dict[str, Any] = {
        "schema": "khattri-ch1-upload-execution-gate-v1",
        "slot_id": slot_id,
        "upload_authorized": False,  # Offline gate only; never a live publish grant.
        "provider_account_binding_verified": False,
        "publish_authorized": False,
        "owner_offline_publish_authorized": False,
        "network_call_executed": False,
        "upload_executed": False,
        "delete_capable": False,
        "wipe_capable": False,
        "public_publish_possible": False,
        "failures": [],
    }
    failures: list[str] = report["failures"]

    consent = verify_owner_consent_for_slot(
        root,
        slot_id=slot_id,
        consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path,
    )
    report["consent"] = {
        "authorized": bool(consent.get("authorized")),
        "owner_verified": bool(consent.get("owner_verified")),
        "state": consent.get("state"),
        "failures": list(consent.get("failures") or []),
    }
    if not consent.get("authorized"):
        failures.extend(consent.get("failures") or ["owner_consent_not_authorized"])
        report["state"] = "BLOCKED_CONSENT"
        return report

    report["signed_channel_id"] = consent["channel_id"]
    report["authorization_id"] = consent.get("authorization_id")
    report["max_uploads"] = consent.get("max_uploads")
    report["consent_not_before_utc"] = consent.get("not_before_utc")
    report["consent_expires_at_utc"] = consent.get("expires_at_utc")
    try:
        session = load_oauth_session(vault or default_private_vault(), root)
    except ValueError as exc:
        failures.append(str(exc))
        report["state"] = "BLOCKED_OAUTH_VAULT"
        return report
    report["oauth_vault_verified"] = True
    report["oauth_scopes_ok"] = True
    report["oauth_client_id_present"] = True
    report["oauth_secret_material_exposed"] = False
    del session

    plan = build_legal_ch1_upload_plan(
        root,
        slot_id=slot_id,
        privacy="private",
        expected_channel_id=consent["channel_id"],
    )
    report["plan_schema"] = plan.get("schema")
    report["privacy"] = plan["youtube_api_v3_payload"]["status"]["privacyStatus"]

    if asset_path is not None or thumbnail_path is not None:
        if asset_path is None or thumbnail_path is None:
            failures.append("asset_and_thumbnail_must_be_supplied_together")
        else:
            for label, item in (("asset", asset_path), ("thumbnail", thumbnail_path)):
                if item.is_symlink() or not item.is_file():
                    failures.append(f"{label}_file_missing_or_unsafe")
                    continue
                # Use the exact signed digest that the consent gate matched to
                # the schedule, not a second, possibly changed schedule read.
                expected = consent.get(f"signed_slot_{label}_sha256")
                actual = hashlib.sha256(item.read_bytes()).hexdigest()
                if actual != expected:
                    failures.append(f"{label}_hash_mismatch")
                else:
                    report[f"{label}_hash_verified"] = True
                    report[f"{label}_sha256"] = actual

    if failures:
        report["state"] = "BLOCKED_ASSETS"
        return report

    report["upload_authorized"] = True
    report["state"] = "READY_FOR_OWNER_LAPTOP_EXECUTION"
    report["truth"] = (
        "Offline preflight passed: CH1 slot consent and declared vault scopes checked; "
        "local file hashes checked when supplied. Provider account/scopes and host are not "
        "verified here. No network call, upload, deletion or wipe was performed."
    )
    return report


# ---------------------------------------------------------------------------
# CH1 UPLOAD ENGINE — the only code in this repository that may reach YouTube.
#
# Design rules, all of which fail closed:
#   * It never runs by itself. It runs only when the Owner types the command on
#     the Owner laptop, in a real terminal, with a real TTY.
#   * It refuses under CI. A runner must never be able to publish anything.
#   * It re-runs the whole offline gate first; a closed gate means no request.
#   * Credentials come only from the Owner private vault, never from argv, never
#     from the environment, never from the repository.
#   * The execution path accepts only private uploads, each with a durable
#     same-vault slot claim shared by the direct and scheduled entrypoints.
#   * There is no delete, no wipe and no automatic re-upload path.
#   * Secrets are never printed, never logged and never echoed back.
# ---------------------------------------------------------------------------
YOUTUBE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_CHANNEL_READBACK_URL = (
    "https://www.googleapis.com/youtube/v3/channels"
    "?part=id&mine=true&maxResults=2&fields=items%28id%29%2CnextPageToken"
)
YOUTUBE_UPLOAD_URL = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=snippet,status,contentDetails"
)
YOUTUBE_THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
MAX_UPLOAD_BYTES = 128 * 1024 * 1024 * 1024
HTTP_TIMEOUT_SECONDS = 120
MAX_RESPONSE_BODY = 1024 * 1024


class UploadRefused(RuntimeError):
    """The engine refused to start. Carries no secret material."""


class UploadReconciliationRequired(UploadRefused):
    """There is a claim, but no verified completion; do not retry it."""

    def __init__(self) -> None:
        super().__init__("AWAITING_PROVIDER_RECONCILIATION")


# ---------------------------------------------------------------------------
# STAY-AWAKE — keep the Owner laptop awake and online for one upload run.
#
# The Owner plugs the laptop in, closes the lid and walks away. The laptop must
# not sleep, hibernate, or drop its network while an upload is in flight, or a
# 500 MB master over a home connection dies halfway.
#
# PREVIEW BY DEFAULT. Nothing changes on the Owner machine unless the Owner
# passes --apply. The preview path runs everywhere, including CI, so its command
# construction is fully tested without touching a real power plan.
#
# This never weakens security. It does not disable the screen lock, the vault
# guard, the consent gate or any firewall. It only stops idle sleep/timeout.
# ---------------------------------------------------------------------------
STAY_AWAKE_TAG = "khattri-ch1-upload"


def build_stay_awake_plan(*, plugged_in_required: bool = True) -> list[dict[str, Any]]:
    """Describe every command that would keep the laptop awake. Changes nothing.

    Deliberately uses ``powercfg`` GUID spellings rather than AC/DC alias names:
    the aliases are localised on non-English Windows builds and silently fail,
    while the GUIDs are stable on every build.
    """
    return [
        {
            "purpose": "Refuse to hold the laptop awake on battery power",
            "command": ["powercfg", "/setdcvalueindex", "SCHEME_CURRENT",
                        "SUB_NONE", "F15576E8-98B7-4186-B944-EAFA664402D9", "0"],
            "required": plugged_in_required,
        },
        {
            "purpose": "Keep the display on while charging (prevents idle sleep chain)",
            "command": ["powercfg", "/change", "monitor-timeout-ac", "0"],
            "required": True,
        },
        {
            "purpose": "Never sleep the machine while charging",
            "command": ["powercfg", "/change", "standby-timeout-ac", "0"],
            "required": True,
        },
        {
            "purpose": "Never hibernate while charging",
            "command": ["powercfg", "/change", "hibernate-timeout-ac", "0"],
            "required": True,
        },
        {
            "purpose": "Closing the lid does nothing while charging",
            "command": ["powercfg", "/setacvalueindex", "SCHEME_CURRENT",
                        "4f971e89-eebd-4455-a8de-9e59040e7347",
                        "5ca83367-6e45-459f-a27b-476b1d01c936", "0"],
            "required": True,
        },
        {
            "purpose": "Do not power off the disk while charging",
            "command": ["powercfg", "/setacvalueindex", "SCHEME_CURRENT",
                        "0012ee47-9041-4b5d-9b77-535fba8b1442",
                        "6738e2c4-e8a5-4a42-b16a-e040e769756e", "0"],
            "required": True,
        },
        {
            "purpose": "Activate the modified plan",
            "command": ["powercfg", "/setactive", "SCHEME_CURRENT"],
            "required": True,
        },
    ]


def apply_stay_awake(*, apply: bool = False, runner=None) -> dict[str, Any]:
    """Apply the stay-awake plan, or only report it.

    ``apply=False`` (the default) never executes anything. That is what CI and
    every test see, so the report can be trusted even on a machine that must not
    be modified.
    """
    plan = build_stay_awake_plan()
    report: dict[str, Any] = {
        "schema": "khattri-stay-awake-plan-v1",
        "tag": STAY_AWAKE_TAG,
        "applied": False,
        "commands_executed": 0,
        "steps": [{"purpose": step["purpose"], "command": " ".join(step["command"])}
                  for step in plan],
        "screen_lock_disabled": False,
        "vault_guard_weakened": False,
        "consent_gate_weakened": False,
        "truth": (
            "Only idle sleep, display timeout, disk sleep and lid-close action are "
            "changed, and only while charging. The screen lock, the vault guard and "
            "the consent gate are never touched."
        ),
    }
    if not apply:
        report["state"] = "PREVIEW_ONLY_NOTHING_CHANGED"
        return report
    if os.environ.get("GITHUB_ACTIONS") == "true":
        report["state"] = "REFUSED_ON_CI_RUNNER"
        return report
    if runner is None:
        runner = subprocess.run
    executed = 0
    failures: list[str] = []
    for step in plan:
        if step["required"] and not apply:
            continue
        try:
            result = runner(step["command"], capture_output=True, text=True, timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            failures.append(step["purpose"])
            continue
        executed += 1
        if getattr(result, "returncode", 1) != 0:
            failures.append(step["purpose"])
    report["commands_executed"] = executed
    report["failures"] = failures
    report["applied"] = executed > 0 and not failures
    report["state"] = "APPLIED" if report["applied"] else "PARTIAL_OR_FAILED"
    return report


def _engine_guard() -> None:
    """Refuse unless a real Owner is driving a real terminal.

    There is deliberately no override. A CI runner and a non-interactive shell
    can never satisfy this, so a leaked key or a hijacked job still cannot
    publish. Tests drive the functions below, not this guard.
    """
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise UploadRefused("engine_refuses_ci_runners")
    if not sys.stdin.isatty():
        raise UploadRefused("engine_requires_an_interactive_owner_terminal")
    if os.environ.get("KHATTRI_ENGINE_ALLOW") != "YES_I_AM_THE_OWNER":
        raise UploadRefused("engine_requires_explicit_owner_confirmation_env")


class _BlockYouTubeRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward OAuth payloads or Authorization headers.


def _youtube_open(request: Request, *, timeout: int):
    """Fixed HTTPS egress; do not use injected proxies or follow redirects."""
    _engine_guard()
    if request.type != "https" or request.host not in {"oauth2.googleapis.com", "www.googleapis.com"}:
        raise UploadRefused("youtube_request_endpoint_not_allowed")
    return build_opener(ProxyHandler({}), _BlockYouTubeRedirects()).open(request, timeout=timeout)


def _resumable_location_allowed(location: object) -> bool:
    if not isinstance(location, str) or not location.isascii() or any(c.isspace() for c in location):
        return False
    try:
        url = urlsplit(location)
    except ValueError:
        return False
    return (url.scheme == "https" and url.netloc == "www.googleapis.com"
            and url.path == "/upload/youtube/v3/videos" and bool(url.query) and not url.fragment)


def _formencode(value: str) -> str:
    return quote_plus(value, safe="")


def exchange_refresh_token(session: dict[str, Any]) -> dict[str, Any]:
    """Trade the vault refresh token for a short-lived access token.

    Returns only non-secret facts. The access token itself is returned for the
    immediate upload call and is never written to disk or printed.
    """
    _engine_guard()
    payload = (
        "client_id=" + _formencode(session["client_id"])
        + "&client_secret=" + _formencode(session["client_secret"])
        + "&refresh_token=" + _formencode(session["refresh_token"])
        + "&grant_type=refresh_token"
    ).encode("utf-8")
    request = Request(
        YOUTUBE_TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with _youtube_open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            body = response.read(MAX_RESPONSE_BODY)
    except HTTPError as exc:
        raise UploadRefused(f"oauth_token_exchange_failed_http_{exc.code}") from None
    except (URLError, OSError):
        raise UploadRefused("oauth_token_exchange_unreachable") from None
    try:
        document = json.loads(body)
    except ValueError:
        raise UploadRefused("oauth_token_exchange_malformed") from None
    token = document.get("access_token") if isinstance(document, dict) else None
    if not isinstance(token, str) or not token:
        raise UploadRefused("oauth_token_exchange_no_access_token")
    granted = document.get("scope")
    scopes = granted.split() if isinstance(granted, str) else []
    audit = audit_youtube_oauth_scopes(scopes)
    if not audit["ok"]:
        raise UploadRefused("oauth_granted_scope_firewall_blocked")
    if set(scopes) != YT_ALLOWED_SCOPES:
        raise UploadRefused("oauth_granted_upload_and_readonly_scopes_required")
    return {
        "access_token": token,
        "expires_in": document.get("expires_in"),
        "scopes_ok": True,
        "scope_count": len(scopes),
    }


def _verify_oauth_channel(access_token: str, expected_channel_id: object) -> None:
    """Bind the token used for upload to the signed CH1 target before any write."""
    from scripts import ch1_launch_schedule_gate as verifier

    _engine_guard()
    if verifier.ch1_consent_channel_failure(expected_channel_id):
        raise UploadRefused("ch1_verified_channel_scope_unavailable")
    request = Request(YOUTUBE_CHANNEL_READBACK_URL, method="GET",
                      headers={"Authorization": "Bearer " + access_token})
    try:
        with _youtube_open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise UploadRefused("oauth_channel_readback_status_not_ok")
            body = response.read(verifier.CH1_CHANNEL_READBACK_MAX_BYTES + 1)
    except HTTPError as exc:
        raise UploadRefused(f"oauth_channel_readback_failed_http_{exc.code}") from None
    except (OSError, HTTPException, ValueError):
        raise UploadRefused("oauth_channel_readback_unavailable") from None
    if failure := verifier.ch1_account_readback_failure(expected_channel_id, body):
        raise UploadRefused(failure)


def _start_resumable_session(access_token: str, plan: dict[str, Any], byte_count: int) -> str:
    _engine_guard()
    metadata = plan["youtube_api_v3_payload"]
    body = json.dumps({
        "snippet": metadata["snippet"],
        "status": metadata["status"],
    }).encode("utf-8")
    request = Request(
        YOUTUBE_UPLOAD_URL,
        data=body,
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(byte_count),
            "X-Upload-Content-Type": "video/*",
        },
        method="POST",
    )
    try:
        with _youtube_open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            location = response.headers.get("Location")
    except HTTPError as exc:
        raise UploadRefused(f"upload_session_failed_http_{exc.code}") from None
    except (URLError, OSError):
        raise UploadRefused("upload_session_unreachable") from None
    if not _resumable_location_allowed(location):
        raise UploadRefused("upload_session_location_not_allowed")
    return location


def _stream_video(location: str, asset_path: Path, access_token: str) -> dict[str, Any]:
    _engine_guard()
    if not _resumable_location_allowed(location):
        raise UploadRefused("upload_session_location_not_allowed")
    size = asset_path.stat().st_size
    request = Request(
        location,
        data=b"",
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "video/*",
            "Content-Length": str(size),
        },
        method="PUT",
    )
    try:
        # Stream the file handle rather than slurping it into memory: a real CH1
        # master is hundreds of megabytes and must never be fully resident.
        with asset_path.open("rb") as handle:
            request.data = handle
            with _youtube_open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
                body = response.read(MAX_RESPONSE_BODY)
    except HTTPError as exc:
        raise UploadRefused(f"video_upload_failed_http_{exc.code}") from None
    except (URLError, OSError):
        raise UploadRefused("video_upload_unreachable") from None
    try:
        document = json.loads(body)
    except ValueError:
        raise UploadRefused("video_upload_malformed_response") from None
    video_id = document.get("id") if isinstance(document, dict) else None
    if not isinstance(video_id, str) or not video_id:
        raise UploadRefused("video_upload_no_video_id")
    return {"video_id": video_id, "status": document.get("status")}


def _set_thumbnail(video_id: str, thumbnail_path: Path, access_token: str) -> bool:
    _engine_guard()
    request = Request(
        YOUTUBE_THUMBNAIL_URL + "?videoId=" + _formencode(video_id),
        data=thumbnail_path.read_bytes(),
        headers={"Authorization": "Bearer " + access_token, "Content-Type": "image/png"},
        method="POST",
    )
    try:
        with _youtube_open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            response.read(MAX_RESPONSE_BODY)
    except (HTTPError, URLError, OSError):
        return False
    return True


def execute_ch1_upload(
    root: Path = ROOT,
    *,
    slot_id: str,
    asset_path: Path,
    thumbnail_path: Path,
    vault: Path | None = None,
    consent_path: Path,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path,
    privacy: str = "private",
) -> dict[str, Any]:
    """Owner-terminal entrypoint for the shared, journaled CH1 uploader."""
    _engine_guard()
    return run_ch1_upload(
        root,
        slot_id=slot_id,
        asset_path=asset_path,
        thumbnail_path=thumbnail_path,
        vault=vault,
        consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path,
        privacy=privacy,
    )


def run_ch1_upload(
    root: Path = ROOT,
    *,
    slot_id: str,
    asset_path: Path,
    thumbnail_path: Path,
    vault: Path | None = None,
    consent_path: Path,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path,
    privacy: str = "private",
    _expected_schedule: dict[str, Any] | None = None,
    _expected_route: tuple[Path, os.stat_result] | None = None,
    _clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Common write path: both entrypoints must claim the same slot before a POST.

    The daemon's optional snapshots can only add refusals. It cannot supply a
    different journal or a callback in place of the claim. The bound kit lock
    coordinates two local histories, not alternate machines or publisher copies.
    """
    from scripts.ch1_launch_schedule_gate import CrossDispatchBinding, CrossDispatchHold

    if privacy not in YT_ALLOWED_PRIVACY:
        raise UploadRefused("direct_public_publish_blocked")
    if privacy != "private":
        raise UploadRefused("ch1_execution_requires_private")
    _engine_guard()
    clock = _dispatch_now if _clock is None else _clock
    vault_dir = vault or default_private_vault()
    schedule = _read_daemon_schedule(root) if _expected_schedule is None else _expected_schedule

    def require_window(instant: datetime) -> str:
        if instant is None:
            raise UploadRefused("pre_write_refused:R-TIME:slot_clock_requires_explicit_offset")
        checks = audit_daemon_run(root, vault=vault_dir, slot_id=slot_id, now=instant,
                                  _expected_schedule=schedule)
        if checks:
            rule, detail = checks[0]["rule"], checks[0]["detail"]
            raise UploadRefused(f"pre_write_refused:{rule}" + (f":{detail}" if rule == "R-TIME" else ""))
        return _dispatch_utc_stamp(instant)

    observed = require_window(clock())
    slot = next(row for row in schedule["slots"] if isinstance(row, dict) and row.get("slot_id") == slot_id)
    try:
        journal = _Ch1DispatchJournal.open(root, vault_dir, slot)
        if _expected_route is not None:
            journal.require_route(*_expected_route)
        prior = journal.status(observed)
    except (OSError, ValueError):
        raise UploadRefused("UPLOAD_HISTORY_UNVERIFIED") from None
    _refuse_recorded_dispatch(prior)

    report = build_upload_execution_gate(
        root,
        slot_id=slot_id,
        vault=vault_dir,
        consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path,
        asset_path=asset_path,
        thumbnail_path=thumbnail_path,
    )
    if report.get("upload_authorized") is not True:
        raise UploadRefused("offline_gate_closed:" + ",".join(report.get("failures") or []))

    expected_channel_id = journal.identity["channel_id"]
    if report.get("signed_channel_id") != expected_channel_id:
        raise UploadRefused("ch1_verified_channel_scope_unavailable")
    if any(report.get(key) != journal.identity[key] for key in ("slot_id", "asset_sha256", "thumbnail_sha256")):
        raise UploadRefused("dispatch_scope_changed")

    def require_current(claim_digest: str | None = None) -> str:
        if claim_digest is not None:
            journal.verify_claim(claim_digest)
            binding.require_unpaused()
        require_window(clock())
        if claim_digest is not None:
            journal.verify_route()
        # Audit and claim readback can take time. Sample again after disk I/O.
        instant = clock()
        if failure := _daemon_slot_time_failure(schedule, slot, instant):
            raise UploadRefused(f"pre_write_refused:R-TIME:{failure}")
        current = _dispatch_utc_stamp(instant)
        expires, starts = report.get("consent_expires_at_utc"), report.get("consent_not_before_utc")
        if not _daemon_utc_stamp(expires) or current >= expires:
            raise UploadRefused("pre_write_refused:R-CONSENT:consent_deadline_unverified_or_expired")
        if not _daemon_utc_stamp(starts) or current < starts:
            raise UploadRefused("pre_write_refused:R-CONSENT:consent_start_unverified_or_not_effective")
        return current

    plan = build_legal_ch1_upload_plan(root, slot_id=slot_id, privacy=privacy, expected_channel_id=expected_channel_id)
    byte_count = asset_path.stat().st_size
    if not 0 < byte_count <= MAX_UPLOAD_BYTES:
        raise UploadRefused("asset_size_out_of_bounds")

    def require_available(at: str) -> None:
        binding.require_available("root", slot_id, datetime.fromisoformat(at.replace("Z", "+00:00")),
                                  report.get("authorization_id"), report.get("max_uploads"))

    current = require_current()
    try:
        journal.verify_route()
    except (OSError, ValueError):
        raise UploadRefused("UPLOAD_HISTORY_UNVERIFIED") from None
    try:
        binding = CrossDispatchBinding(journal.directory)
        require_available(current)
    except CrossDispatchHold as exc:
        raise UploadRefused(str(exc)) from None
    session = load_oauth_session(vault_dir, root)
    try:
        token = exchange_refresh_token(session)
    finally:
        del session
    access_token = token["access_token"]
    _verify_oauth_channel(access_token, expected_channel_id)

    try:
        with binding.lock() as (verify_lock, append_witness):
            require_available(require_current())
            claimed_at = require_current()
            verify_lock()
            claim_digest = journal.reserve(claimed_at)
            try:
                # Storage may cross a cutoff or STOP. A flushed claim is
                # retained even when the final readback prevents transport.
                verify_lock()
                if require_current(claim_digest) < claimed_at:
                    raise UploadRefused("pre_write_refused:R-TIME:clock_rewound_after_claim")
                append_witness("root", slot_id, claim_digest)
            except (UploadRefused, OSError, ValueError):
                raise UploadReconciliationRequired() from None
    except CrossDispatchHold as exc:
        raise UploadRefused(str(exc)) from None
    try:
        # Recheck the witnessed claim after releasing the lock. A halt or
        # cutoff may have arrived during release, before the first provider write.
        binding.require_witness("root", slot_id, claim_digest)
        if require_current(claim_digest) < claimed_at:
            raise UploadRefused("pre_write_refused:R-TIME:clock_rewound_after_claim")
        location = _start_resumable_session(access_token, plan, byte_count)
        # A response is not permission to stream through a new hold or lost claim.
        binding.require_witness("root", slot_id, claim_digest)
        if require_current(claim_digest) < claimed_at:
            raise UploadRefused("pre_write_refused:R-TIME:clock_rewound_after_claim")
        uploaded = _stream_video(location, asset_path, access_token)
    except (UploadRefused, HTTPException, OSError, ValueError, TypeError):
        raise UploadReconciliationRequired() from None
    if not isinstance(uploaded, dict):
        raise UploadReconciliationRequired()
    video_id, provider_status = uploaded.get("video_id"), uploaded.get("status")
    if not _dispatch_video_id(video_id) or not isinstance(provider_status, dict):
        raise UploadReconciliationRequired()
    reported_privacy = provider_status.get("privacyStatus")
    # Match the existing kit executor: a private request is not evidence of a
    # private outcome. Preserve the claim without completion or automatic retry
    # when the provider omits, changes or cannot confirm the resulting privacy.
    if reported_privacy != "private":
        raise UploadReconciliationRequired()

    receipt_verified = False
    try:
        journal.record_completion(claim_digest, video_id, claimed_at, _dispatch_utc_stamp(clock()))
        receipt_verified = True
    except (OSError, ValueError):
        pass  # The upload was confirmed; do not retry or replace its claim.
    thumb_ok = False
    if receipt_verified:
        try:
            binding.require_witness("root", slot_id, claim_digest)
            require_current(claim_digest)
            thumb_ok = _set_thumbnail(video_id, thumbnail_path, access_token)
        except (UploadRefused, HTTPException, OSError, ValueError):
            pass  # Optional thumbnail work does not undo the completion.

    return {
        "schema": "khattri-ch1-upload-result-v1",
        "ok": True,
        "state": "UPLOADED" if receipt_verified else "UPLOAD_CONFIRMED_RECEIPT_UNVERIFIED",
        "upload_executed": True,
        "dispatch_receipt_verified": receipt_verified,
        "provider_account_binding_verified": True,
        "slot_id": slot_id,
        "video_id": video_id,
        "privacy": privacy,
        "privacy_status_reported": reported_privacy,
        "thumbnail_set": thumb_ok,
        "delete_executed": False,
        "wipe_executed": False,
        "secrets_written_to_disk": False,
        "secrets_printed": False,
        "video_url": "https://youtu.be/" + video_id,
        "truth": "YouTube returned a video ID for the private upload request. The receipt and thumbnail have separate statuses.",
    }


# ---------------------------------------------------------------------------
# STOCK DAEMON — "stock full ready": the laptop, left closed and charging,
# keeps working through the CH1 slot list on its own.
#
# Honest limits, stated in the code and in the report:
#   * It never uploads on a timer. Every single video still needs an unexpired
#     Owner-signed consent for that exact slot. The daemon never signs anything.
#   * It never deletes, wipes, or touches CH2 / Instagram / Facebook / Trading.
#   * It refuses to run on a CI runner and refuses without the Owner guard.
#   * It writes a receipt per attempt so the Owner can see, from a phone, what
#     happened while the lid was shut.
# ---------------------------------------------------------------------------
STOCK_STATE_FILENAME = "ch1-stock-receipts.jsonl"
STOCK_MAX_ATTEMPTS_PER_RUN = 3


def inspect_stock_readiness(
    root: Path = ROOT,
    *,
    vault: Path | None = None,
    consent_path: Path | None = None,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path | None = None,
    slots: list[str] | None = None,
) -> dict[str, Any]:
    """Report, per slot, whether the daemon could upload right now. No network."""
    schedule_path = root / CH1_LAUNCH_SCHEDULE_REL
    schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    wanted = slots or [s.get("slot_id") for s in schedule.get("slots", []) if isinstance(s, dict)]
    rows: list[dict[str, Any]] = []
    for slot_id in wanted:
        row: dict[str, Any] = {"slot_id": slot_id, "ready": False, "blocked_by": []}
        try:
            report = build_upload_execution_gate(
                root,
                slot_id=slot_id,
                vault=vault,
                consent_path=consent_path or Path(os.devnull),
                owner_pubkey_path=owner_pubkey_path,
                consent_signature_path=consent_signature_path or Path(os.devnull),
            )
            row["ready"] = bool(report.get("upload_authorized"))
            row["blocked_by"] = list(report.get("failures") or [])
        except (ValueError, OSError, TypeError):
            row["blocked_by"] = ["readiness_probe_failed_fail_closed"]
        rows.append(row)
    return {
        "schema": "khattri-stock-readiness-v1",
        "slots": rows,
        "ready_count": sum(1 for r in rows if r["ready"]),
        "total": len(rows),
        "network_call_executed": False,
        "truth": "Readiness only. A ready slot still needs its exact master file to upload.",
    }


def run_stock_daemon(
    root: Path = ROOT,
    *,
    vault: Path | None = None,
    slots: list[str] | None = None,
    consent_dir: Path | None = None,
    owner_pubkey_path: Path | None = None,
    max_attempts: int = STOCK_MAX_ATTEMPTS_PER_RUN,
    sleep_until_consent_seconds: int = 0,
    clock=None,
    sleeper=None,
) -> dict[str, Any]:
    """Work through eligible slots once. Never signs, never deletes.

    ``consent_dir`` is where the Owner drops signed consent files, one per slot,
    named ``<slot_id>.consent.json`` with ``<slot_id>.consent.sig`` beside it.
    Anything missing or expired is simply skipped and recorded as a receipt.
    """
    _engine_guard()
    if max_attempts < 1 or max_attempts > STOCK_MAX_ATTEMPTS_PER_RUN:
        raise UploadRefused("stock_max_attempts_out_of_bounds")
    clock = clock or (lambda: datetime.now(timezone.utc))
    sleeper = sleeper or __import__("time").sleep

    schedule = json.loads((root / CH1_LAUNCH_SCHEDULE_REL).read_text(encoding="utf-8"))
    wanted = slots or [s.get("slot_id") for s in schedule.get("slots", []) if isinstance(s, dict)]
    receipt_dir = (vault or default_private_vault()) / "receipts"
    receipts: list[dict[str, Any]] = []
    attempted = 0

    for slot_id in wanted:
        if attempted >= max_attempts:
            receipts.append({"slot_id": slot_id, "state": "DEFERRED_ATTEMPT_BUDGET"})
            continue
        consent = (consent_dir / f"{slot_id}.consent.json") if consent_dir else None
        signature = (consent_dir / f"{slot_id}.consent.sig") if consent_dir else None
        if consent is None or not consent.is_file() or not signature.is_file():
            receipts.append({"slot_id": slot_id, "state": "SKIPPED_NO_CONSENT"})
            continue
        try:
            report = build_upload_execution_gate(
                root, slot_id=slot_id, vault=vault,
                consent_path=consent, owner_pubkey_path=owner_pubkey_path,
                consent_signature_path=signature,
            )
        except (ValueError, OSError, TypeError):
            receipts.append({"slot_id": slot_id, "state": "SKIPPED_PROBE_FAILED"})
            continue
        if not report.get("upload_authorized"):
            receipts.append({
                "slot_id": slot_id,
                "state": "SKIPPED_GATE_CLOSED",
                "blocked_by": list(report.get("failures") or []),
            })
            continue
        # Gate is open, but the master file is not addressable from the repo, so
        # the daemon records the slot as ready and leaves the actual transfer to
        # the Owner command that supplies the real file paths. It never guesses.
        attempted += 1
        receipts.append({
            "slot_id": slot_id,
            "state": "CONSENT_VERIFIED_AWAITING_MASTER_FILE",
            "recorded_at_utc": clock().strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        if sleep_until_consent_seconds > 0:
            sleeper(0)

    try:
        receipt_dir.mkdir(parents=True, exist_ok=True)
        with (receipt_dir / STOCK_STATE_FILENAME).open("a", encoding="utf-8") as handle:
            for entry in receipts:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        receipts_written = True
    except OSError:
        receipts_written = False

    return {
        "schema": "khattri-stock-daemon-run-v1",
        "slots_considered": len(wanted),
        "attempts": attempted,
        "receipts": receipts,
        "receipts_written": receipts_written,
        "delete_executed": False,
        "wipe_executed": False,
        "signed_anything": False,
        "truth": (
            "The daemon only works through slots that already hold an unexpired Owner "
            "signature. It never signs, never deletes and never publishes publicly."
        ),
    }


# ---------------------------------------------------------------------------
# STRICT DAEMON RULES — modelled on blind_inspector.py, governed by FILE 04.
#
# Every rule below names the FILE 04 RULE it enforces, so a future reader can
# trace a refusal back to the Owner's own words instead of guessing.
#
# Fail-closed contract: a rule either passes silently or records a refusal with
# its rule id. Nothing here writes, signs, uploads or deletes on its own.
# ---------------------------------------------------------------------------
class DaemonRuleViolation(RuntimeError):
    """A strict rule refused the run. Carries the rule id, no secret material."""


DAEMON_RULES: dict[str, str] = {
    "R-PAUSE": "RULE 21: 1-tap PAUSE.flag kill-switch honoured before any other work",
    "R-AIRGAP": "RULE 15: CH1 only; no CH2/IG/FB/Trading/Root, zero cross-pillar asset",
    "R-ENGLISH": "RULE 11: CH1 is 100% pure English; dubbing and non-en-US slots refused",
    "R-PRIVACY": "RULE 16 + schedule: private/unlisted only; public publish impossible",
    "R-CONSENT": "RULE 33: real Owner signature per slot; the daemon never signs",
    "R-VAULT": "RULE 10: credentials only from the local private vault, never Drive",
    "R-HASH": "RULE 20: exact SHA-256 counter-proof binding for video and thumbnail",
    "R-TIME": "RULE 16 / V1 Master §3: only the pinned slot instant through its same-day cutoff",
    "R-BUDGET": "RULE 24: bounded attempts per run so a loop can never storm",
    "R-NODELETE": "RULE 33: no delete or wipe; the strict daemon holds completed or uncertain attempts",
    "R-OWNER": "RULE 24: Owner laptop, real TTY, explicit acknowledgement only",
    "R-CI": "RULE 9: a CI runner may verify but must never publish",
}
PAUSE_FLAG_FILENAME = "PAUSE.flag"
STOCK_LEDGER_FILENAME = "ch1-stock-ledger.json"
STOCK_LEDGER_SCHEMA = "khattri-ch1-stock-ledger-v1"
DISPATCH_INTENT_SCHEMA = "khattri-ch1-dispatch-intent-v1"
DISPATCH_RESULT_SCHEMA = "khattri-ch1-dispatch-result-v1"
DAEMON_STATE_LIMIT = 256 * 1024
DAEMON_MAX_ATTEMPTS_HARD_CAP = 5

# RULE 15 (100% Air-Gapped Zero-Mix Law). Every pillar is declared here with the
# exact boundary it may never cross. This table is the single machine-readable
# answer to "is this pillar allowed to publish, and what may it touch?".
# Anything not listed is treated as an unknown pillar and is refused, never
# guessed. A pillar listed with publish_allowed=False has no publish path at all.
PILLAR_ISOLATION: dict[str, dict[str, Any]] = {
    "CH1": {
        "name": "Unfortunately Human",
        "rule": "RULE 11 + RULE 14 + RULE 15",
        "language": "en",
        "publish_allowed": False,
        "publish_blocker": "awaiting_owner_receipt_and_owner_go",
        "may_reference": ("CH1",),
        "asset_roots": ("channel1-dark-v3",),
        "delete_allowed": False,
    },
    "CH2": {
        "name": "TOONBAAZI",
        "rule": "RULE 13 + RULE 14 + RULE 15",
        "language": "hi",
        "publish_allowed": False,
        "publish_blocker": "production_evidence_pending",
        "may_reference": ("CH2",),
        "asset_roots": ("toonbaazi",),
        "delete_allowed": False,
    },
    "INSTAGRAM": {
        "name": "Instagram (CH3 standby)",
        "rule": "RULE 18 + RULE 15",
        "language": "en",
        "publish_allowed": False,
        "publish_blocker": "pre_staged_not_authorized",
        "may_reference": ("INSTAGRAM",),
        "asset_roots": (),
        "delete_allowed": False,
    },
    "FACEBOOK": {
        "name": "Facebook",
        "rule": "RULE 19 + RULE 15",
        "language": "en",
        "publish_allowed": False,
        "publish_blocker": "pre_staged_not_authorized",
        "may_reference": ("FACEBOOK",),
        "asset_roots": (),
        "delete_allowed": False,
    },
    "TRADING": {
        "name": "Trading (owner personal account, permanently locked)",
        "rule": "RULE 15 + RULE 22 + RULE 34",
        "language": "en",
        "publish_allowed": False,
        "publish_blocker": "permanently_locked_no_agent_access",
        "may_reference": (),
        "asset_roots": (),
        "delete_allowed": False,
        "agent_access": False,
    },
}

# Pillars that may never be referenced from any code path that acts on another
# pillar. Trading is here because FILE 04 I4 locks it for every agent.
SEALED_PILLARS = frozenset({"TRADING"})


def _daemon_rule_failure(rule_id: str, detail: str) -> dict[str, str]:
    return {"rule": rule_id, "detail": detail, "rule_text": DAEMON_RULES.get(rule_id, "")}


def resolve_pillar(raw: Any) -> dict[str, Any]:
    """Resolve a pillar name to its declared boundary, or refuse it.

    This is the only sanctioned way to learn what a pillar may do. An unknown or
    unlisted pillar is refused outright; it is never defaulted to CH1.
    """
    if not isinstance(raw, str):
        return {"ok": False, "rule": "R-AIRGAP", "detail": f"pillar_not_a_string:{type(raw).__name__}"}
    key = raw.strip().upper()
    if not key:
        return {"ok": False, "rule": "R-AIRGAP", "detail": "pillar_empty"}
    declared = PILLAR_ISOLATION.get(key)
    if declared is None:
        return {"ok": False, "rule": "R-AIRGAP", "detail": f"unknown_pillar:{key}"}
    return {"ok": True, "pillar": key, **declared}


def pillar_cross_reference_allowed(actor: str, target: str) -> dict[str, Any]:
    """R-AIRGAP: may `actor` reference assets/state belonging to `target`?"""
    actor_doc = resolve_pillar(actor)
    target_doc = resolve_pillar(target)
    if not actor_doc["ok"]:
        return actor_doc
    if not target_doc["ok"]:
        return target_doc
    actor_key = actor_doc["pillar"]
    target_key = target_doc["pillar"]
    if target_key in SEALED_PILLARS:
        return {
            "ok": False,
            "rule": "R-AIRGAP",
            "detail": f"sealed_pillar_reference:{actor_key}->{target_key}",
        }
    if actor_key == target_key:
        return {"ok": True, "detail": "same_pillar"}
    allowed = actor_doc["may_reference"]
    if target_key in allowed:
        return {"ok": True, "detail": "declared_reference"}
    return {
        "ok": False,
        "rule": "R-AIRGAP",
        "detail": f"cross_pillar_reference:{actor_key}->{target_key}",
    }


def audit_pillar_isolation() -> dict[str, Any]:
    """R-AIRGAP + R-NODELETE: report the permanent boundary for every pillar.

    Read-only. This function never uploads, never deletes, never mutates a config.
    It exists so one command can prove the air-gap is intact across all pillars.
    """
    findings: list[dict[str, Any]] = []
    pillars: dict[str, Any] = {}

    for key, doc in PILLAR_ISOLATION.items():
        entry: dict[str, Any] = {
            "name": doc["name"],
            "rule": doc["rule"],
            "language": doc["language"],
            "publish_allowed": doc["publish_allowed"],
            "publish_blocker": doc["publish_blocker"],
            "delete_allowed": doc["delete_allowed"],
            "agent_access": doc.get("agent_access", True),
        }
        pillars[key] = entry

        # R-NODELETE: no pillar may delete. A declared True is a hard finding.
        if doc["delete_allowed"] is not False:
            findings.append({"rule": "R-NODELETE", "detail": f"delete_not_sealed:{key}"})

        # R-AIRGAP: a pillar may never reference itself through another pillar.
        for other in PILLAR_ISOLATION:
            if other == key:
                continue
            verdict = pillar_cross_reference_allowed(key, other)
            if verdict["ok"] and other not in doc["may_reference"]:
                findings.append(
                    {"rule": "R-AIRGAP", "detail": f"undeclared_cross_reference:{key}->{other}"}
                )

        # R-AIRGAP: a sealed pillar must be closed to every agent.
        if key in SEALED_PILLARS and doc.get("agent_access", True) is not False:
            findings.append({"rule": "R-AIRGAP", "detail": f"sealed_pillar_open:{key}"})

        # R-AIRGAP: a pillar that is allowed to publish must not be silently
        # flipping on; publishing requires an explicit owner receipt, so any
        # publish_allowed True without a blocker is a finding.
        if doc["publish_allowed"] is True and not doc["publish_blocker"]:
            findings.append({"rule": "R-AIRGAP", "detail": f"publish_without_blocker:{key}"})

    return {
        "version": 1,
        "rule_text": DAEMON_RULES.get("R-AIRGAP", ""),
        "six_pillar_boundary": "no_pillar_may_reach_another",
        "pillar_count": len(PILLAR_ISOLATION),
        "pillars": pillars,
        "sealed_pillars": sorted(SEALED_PILLARS),
        "findings": findings,
        "ok": not findings,
        "publish_authorized": False,
        "upload_performed": False,
        "network_used": False,
        "deletion_performed": False,
    }


# ---------------------------------------------------------------------------
# RULE 15 strict rules, applied to EVERY pillar — not just CH1.
# ---------------------------------------------------------------------------
# The 12 daemon rules were written for CH1. RULE 15 makes them binding on CH2,
# Instagram, Facebook and Trading too, so each pillar gets the same 12 checks
# with its own language, its own schedule and its own sealed boundary. Nothing
# here uploads, deletes or reads credentials; it only judges.

PILLAR_RULE_SOURCES: dict[str, dict[str, str]] = {
    "CH1": {
        "schedule": "config/ch1-youtube-launch-schedule.json",
        "language_ok": "en",
        "slots_key": "slots",
    },
    "CH2": {
        "schedule": "config/ch1-youtube-launch-schedule.json",
        "language_ok": "hi",
        "slots_key": "cross_platform_staging",
    },
    "INSTAGRAM": {
        "schedule": "config/ch1-youtube-launch-schedule.json",
        "language_ok": "en",
        "slots_key": "cross_platform_staging",
    },
    "FACEBOOK": {
        "schedule": "config/ch1-youtube-launch-schedule.json",
        "language_ok": "en",
        "slots_key": "cross_platform_staging",
    },
    "TRADING": {
        "schedule": None,
        "language_ok": None,
        "slots_key": None,
    },
}


def _pillar_staging_doc(pillar: str) -> dict[str, Any] | None:
    """Return the declared staging block for a non-CH1 pillar, or None."""
    source = PILLAR_RULE_SOURCES.get(pillar)
    if not source or not source.get("schedule"):
        return None
    try:
        schedule = json.loads((ROOT / source["schedule"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if pillar == "CH1":
        return None
    return ((schedule.get(source["slots_key"]) or {}).get("platforms") or {}).get(pillar.capitalize()) or \
        ((schedule.get(source["slots_key"]) or {}).get("platforms") or {}).get(pillar)


def _pillar_declares_locked_hash(pillar: str, schedule: dict[str, Any]) -> bool:
    """True only when `pillar` itself declares a real sha256 asset hash.

    This is the R-HASH evidence test. It never falls back to another pillar's
    hashes: CH1 is proven by its own slot hashes, every other pillar only by a
    `sha256`/`locked_sha256` field inside its own staging declaration. Anything
    missing, non-ASCII-hex or wrong-length is not proof, so the caller reports a
    refusal instead of assuming a pass.
    """
    if not isinstance(schedule, dict):
        return False
    if pillar == "CH1":
        slots = schedule.get("slots")
        if not isinstance(slots, list):
            return False
        return any(_is_sha256(slot.get("sha256"))
                   for slot in slots if isinstance(slot, dict))
    staging = _pillar_staging_doc(pillar)
    if not isinstance(staging, dict):
        return False
    return any(_is_sha256(staging.get(field))
               for field in ("sha256", "locked_sha256"))


def _is_sha256(value: Any) -> bool:
    """True only for a 64-character lowercase hexadecimal digest."""
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


# PEM headers that mean real private key material. A public key or a
# certificate legitimately lives in the repository; a private key never does.
_PRIVATE_PEM_MARKERS = (
    b"-----BEGIN PRIVATE KEY-----",
    b"-----BEGIN RSA PRIVATE KEY-----",
    b"-----BEGIN EC PRIVATE KEY-----",
    b"-----BEGIN OPENSSH PRIVATE KEY-----",
    b"-----BEGIN ENCRYPTED PRIVATE KEY-----",
    b"-----BEGIN ED25519 PRIVATE KEY-----",
)


def _carries_private_key(path: Path) -> bool:
    """True only when `path` actually contains a private-key PEM header.

    Unreadable files fail closed (treated as carrying key material), because a
    file we cannot inspect is not evidence of safety.
    """
    try:
        with path.open("rb") as handle:
            head = handle.read(4096)
    except OSError:
        return True
    return any(marker in head for marker in _PRIVATE_PEM_MARKERS)


def apply_strict_rules_to_pillar(pillar: str) -> list[dict[str, str]]:
    """Run all 12 strict rules against one pillar. Returns refusals.

    Every rule that cannot be proven from evidence on disk is reported as a
    refusal, never assumed to pass. This mirrors the CH1 daemon exactly: the
    same rule ids, the same fail-closed shape.
    """
    resolved = resolve_pillar(pillar)
    if not resolved["ok"]:
        return [resolved]  # type: ignore[list-item]
    key = resolved["pillar"]
    declared = PILLAR_ISOLATION[key]
    refusals: list[dict[str, str]] = []

    # R-PAUSE: the Owner's one-tap kill switch outranks every pillar.
    try:
        if (ROOT / PAUSE_FLAG_FILENAME).exists():
            refusals.append(_daemon_rule_failure("R-PAUSE", "pause_flag_present:repository"))
    except OSError:
        refusals.append(_daemon_rule_failure("R-PAUSE", "pause_flag_unreadable"))

    # R-AIRGAP: no pillar may reach another, and a sealed pillar is closed.
    if key in SEALED_PILLARS and declared.get("agent_access", True) is not False:
        refusals.append(_daemon_rule_failure("R-AIRGAP", f"sealed_pillar_open:{key}"))
    for other in PILLAR_ISOLATION:
        if other == key:
            continue
        verdict = pillar_cross_reference_allowed(key, other)
        if verdict["ok"] and other not in declared["may_reference"]:
            refusals.append(_daemon_rule_failure(
                "R-AIRGAP", f"undeclared_cross_reference:{key}->{other}"))

    # R-ENGLISH: a pillar's declared language must match its own contract.
    if key == "CH1" and declared["language"] != "en":
        refusals.append(_daemon_rule_failure("R-ENGLISH", f"ch1_language_not_en:{declared['language']}"))
    if key == "CH2" and declared["language"] != "hi":
        refusals.append(_daemon_rule_failure("R-ENGLISH", f"ch2_language_not_hi:{declared['language']}"))

    # R-PRIVACY: every pillar is private/unlisted until an Owner GO exists.
    if declared["publish_allowed"] is not False:
        refusals.append(_daemon_rule_failure("R-PRIVACY", f"publish_allowed_not_false:{key}"))

    # R-CONSENT: no pillar may be authorized without an Owner signature.
    if not declared["publish_blocker"]:
        refusals.append(_daemon_rule_failure("R-CONSENT", f"no_publish_blocker_declared:{key}"))

    # R-VAULT: the repository must never hold a PRIVATE key for any pillar.
    # The test is the file's own PEM header, not its extension: a public key or
    # certificate named *.pem is not key material and must not be reported, and
    # a private key saved under any other extension must still be caught.
    try:
        for candidate in list(ROOT.rglob("*.pem")) + list(ROOT.rglob("*.key")):
            if _carries_private_key(candidate):
                refusals.append(_daemon_rule_failure(
                    "R-VAULT", f"private_key_in_repository:{candidate.name}"))
                break
    except OSError:
        pass

    # R-HASH: a pillar with no locked asset hash cannot be proven. The test is
    # the same evidence test for every pillar that owns asset roots: a declared
    # hash that is a real lowercase sha256. Reading CH1's slot hashes for CH2,
    # Instagram or Facebook would have marked them proven on another channel's
    # evidence, so each pillar is judged on its own declared hash only. A pillar
    # with no asset roots (a sealed one) is never asked, so it yields no false
    # finding.
    if declared["asset_roots"]:
        has_locked = False
        try:
            schedule = json.loads((ROOT / CH1_LAUNCH_SCHEDULE_REL).read_text(encoding="utf-8"))
            has_locked = _pillar_declares_locked_hash(key, schedule)
        except (OSError, ValueError):
            has_locked = False
        if not has_locked:
            refusals.append(_daemon_rule_failure("R-HASH", f"no_locked_asset_hash:{key}"))

    # R-TIME: every publishable pillar must declare its own time slot. A sealed
    # pillar never publishes, so asking it for a slot would be a false finding.
    if key not in SEALED_PILLARS:
        staging = _pillar_staging_doc(key)
        if key != "CH1":
            if staging is None:
                refusals.append(_daemon_rule_failure("R-TIME", f"no_staging_declaration:{key}"))
            elif not isinstance(staging.get("time_slot"), dict):
                refusals.append(_daemon_rule_failure("R-TIME", f"no_time_slot:{key}"))

    # R-BUDGET: attempts are bounded for every pillar.
    if DAEMON_MAX_ATTEMPTS_HARD_CAP < 1:
        refusals.append(_daemon_rule_failure("R-BUDGET", "attempt_cap_below_one"))

    # R-NODELETE: no pillar may delete.
    if declared["delete_allowed"] is not False:
        refusals.append(_daemon_rule_failure("R-NODELETE", f"delete_not_sealed:{key}"))

    # R-OWNER: a sealed pillar is closed to every agent, always.
    if key in SEALED_PILLARS and declared.get("agent_access", True) is not False:
        refusals.append(_daemon_rule_failure("R-OWNER", f"sealed_pillar_owner_access:{key}"))

    # R-CI: a runner may judge a pillar but must never act for it.
    if os.environ.get("GITHUB_ACTIONS") == "true" and declared["publish_allowed"] is not False:
        refusals.append(_daemon_rule_failure("R-CI", f"ci_runner_with_publish_open:{key}"))

    return refusals


def audit_all_pillars_strict() -> dict[str, Any]:
    """Run the 12 strict rules across every pillar, read-only."""
    report: dict[str, Any] = {
        "version": 1,
        "schema": "khattri-all-pillar-strict-audit-v1",
        "rules_applied": DAEMON_RULES,
        "rule_count": len(DAEMON_RULES),
        "pillars": {},
        "upload_performed": False,
        "network_used": False,
        "deletion_performed": False,
        "publish_authorized": False,
    }
    total = 0
    for pillar in PILLAR_ISOLATION:
        refusals = apply_strict_rules_to_pillar(pillar)
        total += len(refusals)
        report["pillars"][pillar] = {
            "refusals": refusals,
            "rule_failures": sorted({r.get("rule", "?") for r in refusals}),
        }
    report["total_refusals"] = total
    report["clean_pillars"] = [k for k, v in report["pillars"].items() if not v["refusals"]]
    return report


def run_all_pillar_strict_audit(as_json: bool = False) -> int:
    """CLI entry: apply the 12 strict rules to every pillar. Exit 1 on refusals."""
    report = audit_all_pillars_strict()
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("ALL-PILLAR STRICT AUDIT — 12 rules, every pillar")
        for pillar, doc in report["pillars"].items():
            state = "CLEAN" if not doc["refusals"] else f"{len(doc['refusals'])} refusal(s)"
            print(f"  {pillar:10} {state}")
            for refusal in doc["refusals"]:
                print(f"      {refusal['rule']}: {refusal['detail']}")
        print(f"  rules per pillar: {report['rule_count']}")
        print(f"  RESULT: {'ALL_CLEAN' if not report['total_refusals'] else 'REFUSALS_PRESENT'}")
    return 0 if not report["total_refusals"] else 1


def run_pillar_isolation_lock(as_json: bool = False) -> int:
    """CLI entry: prove the air-gap across every pillar. Exit 1 on any finding."""
    report = audit_pillar_isolation()
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("PILLAR ISOLATION — RULE 15 ZERO-MIX LAW")
        for key, doc in report["pillars"].items():
            gate = "OPEN" if doc["publish_allowed"] else "LOCKED"
            print(f"  {key:10} {gate:7} lang={doc['language']:3} delete={doc['delete_allowed']}")
        print(f"  sealed: {', '.join(report['sealed_pillars']) or 'none'}")
        print(f"  findings: {len(report['findings'])}")
        for finding in report["findings"]:
            print(f"    {finding['rule']}: {finding['detail']}")
        print(f"  RESULT: {'OK' if report['ok'] else 'REFUSED'}")
    return 0 if report["ok"] else 1


def _decode_daemon_json(raw: bytes) -> Any:
    """Never let a later duplicate field override a reviewed value or receipt."""
    def unique_fields(pairs):
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("duplicate daemon JSON field")
            fields[key] = value
        return fields

    def reject_constant(_value):
        raise ValueError("non-JSON daemon constant")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields, parse_constant=reject_constant)
    except RecursionError:
        raise ValueError("invalid daemon JSON") from None


def _read_daemon_schedule(root: Path) -> dict[str, Any]:
    schedule = _decode_daemon_json((root / CH1_LAUNCH_SCHEDULE_REL).read_bytes())
    if not isinstance(schedule, dict) or not isinstance(schedule.get("slots"), list):
        raise ValueError("invalid daemon schedule")
    return schedule


def _slot_publish_window(schedule: dict[str, Any], slot: dict[str, Any]) -> tuple[datetime, datetime] | None:
    """Resolve one absolute CH1 slot; neither today's date nor a preview queue can move it."""
    from scripts.ch1_launch_schedule_gate import CH1_QUEUE_WINDOW_IST, CLOCK_RE, IST_OFFSET_MINUTES, IST_ZONE

    anchor, policy = schedule.get("schedule_anchor"), schedule.get("schedule_policy")
    offset, clock_utc = slot.get("day_offset"), slot.get("publish_time_utc")
    if (not isinstance(anchor, dict) or anchor.get("owner_approval_required_for_change") is not True
            or not isinstance(policy, dict) or policy.get("timezone_display") != IST_ZONE
            or type(offset) is not int or offset < 1
            or not isinstance(clock_utc, str) or not CLOCK_RE.fullmatch(clock_utc)):
        return None
    try:
        anchor_text, date_text = anchor.get("anchor_utc_date"), slot.get("publish_date_utc")
        anchor_day, day = date.fromisoformat(anchor_text), date.fromisoformat(date_text)
        if (anchor_day.isoformat() != anchor_text or day.isoformat() != date_text
                or anchor_day + timedelta(days=offset - 1) != day):
            return None
        # This modern CH1 schedule pins Asia/Kolkata's +05:30 offset. No host
        # timezone or optional Windows zoneinfo database is used.
        ist = timezone(timedelta(minutes=IST_OFFSET_MINUTES), IST_ZONE)
        start_ist, end_ist = CH1_QUEUE_WINDOW_IST
        start = datetime.combine(day, time.fromisoformat(start_ist), ist)
        end = datetime.combine(day, time.fromisoformat(end_ist), ist)
        moment = datetime.combine(day, time.fromisoformat(clock_utc), timezone.utc)
        local = moment.astimezone(ist)
        start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        if (policy.get("prime_time_ist") != f"{start_ist}-{end_ist}"
                or policy.get("prime_time_utc") != f"{start_utc:%H:%M}-{end_utc:%H:%M}"
                or local.date() != day or local.strftime("%H:%M") != slot.get("publish_time_ist")
                or not start <= local < end):
            return None
        return moment, end_utc
    except (TypeError, ValueError, OverflowError):
        return None


def _daemon_slot_time_failure(schedule: dict[str, Any], slot: dict[str, Any], current: datetime) -> str | None:
    try:
        if not isinstance(current, datetime) or current.utcoffset() is None:
            return "slot_clock_requires_explicit_offset"
        instant = current.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return "slot_clock_requires_explicit_offset"
    window = _slot_publish_window(schedule, slot)
    if window is None:
        return "slot_publish_moment_unresolvable"
    opens, closes = window
    if instant < opens:
        return f"slot_window_not_open:{opens:%Y-%m-%dT%H:%M:%SZ}"
    if instant >= closes:
        return f"slot_window_closed:{closes:%Y-%m-%dT%H:%M:%SZ}"
    return None


def audit_daemon_run(
    root: Path = ROOT,
    *,
    vault: Path | None = None,
    slot_id: str,
    now: datetime | None = None,
    max_attempts: int = 1,
    master: tuple[Path, Path] | None = None,
    consent_dir: Path | None = None,
    owner_pubkey_path: Path | None = None,
    _expected_schedule: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Run every applicable strict rule for one slot. Returns refusals.

    An empty list means the slot passed every rule that can be judged offline.
    This never touches the network and never reads credential contents.

    When ``master`` and ``consent_dir`` are supplied, the audit judges the real
    files instead of only the labels: R-HASH compares the actual SHA-256 of the
    video and thumbnail, and R-CONSENT verifies the Owner signature for this
    exact slot. Supplying them changes nothing about authorization -- an audit
    still never uploads and an unsigned slot is still refused.
    """
    refusals: list[dict[str, str]] = []
    current = datetime.now(timezone.utc) if now is None else now

    # R-OWNER / R-CI first: never do real work in the wrong place.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        refusals.append(_daemon_rule_failure("R-CI", "github_actions_runner_detected"))
        return refusals
    if os.environ.get("KHATTRI_ENGINE_ALLOW") != "YES_I_AM_THE_OWNER":
        refusals.append(_daemon_rule_failure("R-OWNER", "owner_acknowledgement_absent"))
        return refusals

    # R-PAUSE: global STOP plus the exact CH1 stop/recovery markers. Scope
    # this to dispatch; a release evidence wait is not a stop marker.
    from autopilot.safety import stop_requested
    from scripts.ch1_launch_schedule_gate import CH1_DISPATCH_HALT_MARKERS

    stopped, _ = stop_requested(root)
    if stopped:
        return [_daemon_rule_failure("R-PAUSE", "control_plane_stop_active")]
    for scope, candidate in (("repository", root), ("vault", vault or default_private_vault())):
        for name in CH1_DISPATCH_HALT_MARKERS:
            try:
                (candidate / name).lstat()
            except FileNotFoundError:
                continue
            except OSError:
                return [_daemon_rule_failure("R-PAUSE", "pause_flag_unreadable_fail_closed")]
            return [_daemon_rule_failure("R-PAUSE", f"pause_flag_present:{scope}")]

    # R-BUDGET
    if type(max_attempts) is not int or not 1 <= max_attempts <= DAEMON_MAX_ATTEMPTS_HARD_CAP:
        refusals.append(_daemon_rule_failure("R-BUDGET", "attempt_budget_out_of_bounds"))
        return refusals

    try:
        schedule = _read_daemon_schedule(root)
    except (OSError, ValueError):
        refusals.append(_daemon_rule_failure("R-CONSENT", "launch_schedule_unreadable"))
        return refusals
    if _expected_schedule is not None and schedule != _expected_schedule:
        return [_daemon_rule_failure("R-TIME", "schedule_changed_during_daemon_run")]

    matches = [s for s in schedule["slots"] if isinstance(s, dict) and s.get("slot_id") == slot_id]
    if not matches:
        refusals.append(_daemon_rule_failure("R-AIRGAP", f"slot_not_in_ch1_schedule:{slot_id}"))
        return refusals
    if len(matches) != 1:
        refusals.append(_daemon_rule_failure("R-TIME", "slot_schedule_ambiguous"))
        return refusals
    slot = matches[0]

    # R-AIRGAP: the slot must be a CH1 slot and must not reference another pillar.
    pillar = str(slot.get("pillar", "CH1")).upper()
    if pillar != "CH1":
        refusals.append(_daemon_rule_failure("R-AIRGAP", f"non_ch1_pillar:{pillar}"))
    asset_key = str(slot.get("asset_key") or "")
    for foreign in ("ch2", "toonbaazi", "instagram", "facebook", "trading", "root"):
        if foreign in asset_key.casefold() or foreign in str(slot.get("filename") or "").casefold():
            refusals.append(_daemon_rule_failure("R-AIRGAP", f"cross_pillar_asset_reference:{foreign}"))

    # R-ENGLISH
    if slot.get("language") != "en-US" or slot.get("dubbing") is not False:
        refusals.append(_daemon_rule_failure("R-ENGLISH", "slot_is_not_pure_english"))

    # R-PRIVACY: guardrails must still lock public publishing off.
    guard = schedule.get("lifetime_guardrails") or {}
    if guard.get("delete_existing_videos_allowed") is not False:
        refusals.append(_daemon_rule_failure("R-NODELETE", "delete_guardrail_not_locked"))
    if guard.get("unlist_only_policy") is not True:
        refusals.append(_daemon_rule_failure("R-PRIVACY", "unlist_only_policy_absent"))

    # R-VAULT
    try:
        assert_vault_is_private(vault or default_private_vault(), root)
    except ValueError as exc:
        refusals.append(_daemon_rule_failure("R-VAULT", str(exc)))

    # R-TIME: a restart is not a new window for the same slot.
    failure = _daemon_slot_time_failure(schedule, slot, current)
    if failure is not None:
        refusals.append(_daemon_rule_failure("R-TIME", failure))

    # R-HASH: when the real files are named, prove them. Without this an audit
    # could report "clean" for a slot whose master is missing entirely, which is
    # exactly the fake-green the rules forbid.
    if master is not None:
        video_path, thumb_path = master
        refusals.extend(_audit_asset_hashes(root, slot_id, video_path, thumb_path))

    # R-CONSENT: when the Owner's proof is named, verify it for this exact slot.
    # An absent signature is reported as awaiting, never as authorized.
    if consent_dir is not None:
        consent_path = Path(consent_dir) / f"{slot_id}.consent.json"
        signature_path = Path(consent_dir) / f"{slot_id}.consent.sig"
        if not consent_path.is_file() or not signature_path.is_file():
            refusals.append(_daemon_rule_failure(
                "R-CONSENT", f"owner_consent_not_supplied:{slot_id}"))
        else:
            try:
                verdict = verify_owner_consent_for_slot(
                    root,
                    slot_id=slot_id,
                    consent_path=consent_path,
                    owner_pubkey_path=owner_pubkey_path,
                    consent_signature_path=signature_path,
                )
            except (OSError, ValueError) as exc:
                refusals.append(_daemon_rule_failure("R-CONSENT", f"consent_check_failed:{exc}"))
            else:
                if not verdict.get("authorized"):
                    detail = ",".join(verdict.get("failures") or ["consent_not_authorized"])
                    refusals.append(_daemon_rule_failure("R-CONSENT", detail))

    return refusals


def _plain_daemon_state(info: os.stat_result, kind: Callable[[int], bool]) -> bool:
    return (kind(info.st_mode) and not
            (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)))


def _dispatch_vault(vault: Path, root: Path) -> tuple[Path, os.stat_result]:
    try:
        directory = assert_vault_is_private(vault, root)
    except RuntimeError:
        raise ValueError("dispatch_vault_route_unsafe") from None
    if (vault.expanduser().absolute() != directory
            or (os.name == "nt" and str(directory).startswith("\\\\"))):
        raise ValueError("dispatch_vault_route_unsafe")
    info = directory.lstat()
    if (not _plain_daemon_state(info, stat.S_ISDIR)
            or (hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or info.st_mode & 0o022))):
        raise ValueError("dispatch_vault_route_unsafe")
    return directory, info


def _read_daemon_record(path: Path) -> tuple[Any, str] | None:
    """A genuinely absent file is distinct from an unsafe or interrupted record."""
    def stamp(info):
        if not _plain_daemon_state(info, stat.S_ISREG) or info.st_nlink != 1:
            raise ValueError("unsafe dispatch state file")
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    try:
        before = stamp(path.lstat())
    except FileNotFoundError:
        return None
    if not 0 < before[2] <= DAEMON_STATE_LIMIT:
        raise ValueError("invalid dispatch state size")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if stamp(os.fstat(stream.fileno())) != before:
            raise ValueError("dispatch state changed during open")
        raw = stream.read(DAEMON_STATE_LIMIT + 1)
        if len(raw) != before[2] or stamp(os.fstat(stream.fileno())) != before or stamp(path.lstat()) != before:
            raise ValueError("dispatch state changed during read")
    return _decode_daemon_json(raw), hashlib.sha256(raw).hexdigest()


def _write_dispatch_record(path: Path, document: dict[str, Any]) -> str:
    """Create once and flush before handoff. Never overwrite or remove a partial record."""
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"
    if len(raw) > DAEMON_STATE_LIMIT:
        raise ValueError("invalid dispatch state size")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name != "nt":
        parent_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path.parent, parent_flags)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return hashlib.sha256(raw).hexdigest()


def _daemon_utc_stamp(value: object) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    return True


def _dispatch_video_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", value) is not None


def read_daemon_ledger(vault: Path | None = None) -> dict[str, Any]:
    """Observe the legacy ledger without creating, repairing or rewriting it."""
    from scripts.ch1_launch_schedule_gate import SLOT_ID_RE

    empty = {"schema": STOCK_LEDGER_SCHEMA, "uploads": {}}
    try:
        snapshot = _read_daemon_record((vault or default_private_vault()) / STOCK_LEDGER_FILENAME)
        if snapshot is None:
            return empty
        document, _ = snapshot
        if (not isinstance(document, dict) or set(document) != {"schema", "uploads"}
                or document["schema"] != STOCK_LEDGER_SCHEMA or not isinstance(document["uploads"], dict)):
            raise ValueError("legacy ledger shape invalid")
        for slot_id, row in document["uploads"].items():
            if (not SLOT_ID_RE.fullmatch(slot_id) or not isinstance(row, dict)
                    or set(row) != {"video_id", "recorded_at_utc"} or not _dispatch_video_id(row["video_id"])
                    or not _daemon_utc_stamp(row["recorded_at_utc"])):
                raise ValueError("legacy upload row invalid")
        return document
    except (OSError, ValueError):
        return {**empty, "unreadable": True}


def _dispatch_identity(slot: dict[str, Any]) -> dict[str, Any]:
    from scripts.ch1_launch_schedule_gate import CH1_CONSENT_CHANNEL_ID, SLOT_ID_RE

    slot_id, asset = slot.get("slot_id"), slot.get("sha256")
    thumbnail = slot.get("v3_thumbnail")
    thumb = thumbnail.get("sha256") if isinstance(thumbnail, dict) else None
    if (not isinstance(slot_id, str) or not SLOT_ID_RE.fullmatch(slot_id)
            or not all(isinstance(sha, str) and _SHA256_RE.fullmatch(sha) for sha in (asset, thumb))):
        raise ValueError("dispatch_scope_unverified")
    return {"schema": DISPATCH_INTENT_SCHEMA, "platform": "youtube", "action": "private_upload",
            "channel_id": CH1_CONSENT_CHANNEL_ID, "slot_id": slot_id,
            "asset_sha256": asset, "thumbnail_sha256": thumb}


def _dispatch_status(vault: Path, identity: dict[str, Any], intent: Path, result: Path,
                     observed_at_utc: str) -> dict[str, Any] | None:
    slot_id = identity["slot_id"]
    previous = read_daemon_ledger(vault)
    legacy = previous["uploads"].get(slot_id)
    if previous.get("unreadable") is True or (legacy is not None and legacy["recorded_at_utc"] > observed_at_utc):
        return {"slot_id": slot_id, "state": "UPLOAD_HISTORY_UNVERIFIED"}
    hold = {"slot_id": slot_id, "state": "AWAITING_PROVIDER_RECONCILIATION"}
    try:
        claim, completion = _read_daemon_record(intent), _read_daemon_record(result)
    except (OSError, ValueError):
        return hold
    if claim is None and completion is None:
        if legacy is not None:
            return {"slot_id": slot_id, "state": "ALREADY_UPLOADED", "video_id": legacy["video_id"]}
        return None
    if claim is None or completion is None:
        return hold
    submitted, digest = claim
    done, _ = completion
    if (not isinstance(submitted, dict) or set(submitted) != set(identity) | {"claimed_at_utc"}
            or any(submitted[key] != value for key, value in identity.items())
            or not _daemon_utc_stamp(submitted["claimed_at_utc"])
            or not isinstance(done, dict) or set(done) != {"schema", "video_id", "intent_sha256", "recorded_at_utc"}
            or done["schema"] != DISPATCH_RESULT_SCHEMA or done["intent_sha256"] != digest
            or not _dispatch_video_id(done["video_id"]) or not _daemon_utc_stamp(done["recorded_at_utc"])
            or not submitted["claimed_at_utc"] <= done["recorded_at_utc"] <= observed_at_utc
            or (legacy is not None and done["video_id"] != legacy["video_id"])):
        return hold
    return {"slot_id": slot_id, "state": "ALREADY_UPLOADED", "video_id": done["video_id"]}


def _dispatch_now() -> datetime:
    return datetime.now(timezone.utc)


def _dispatch_utc_stamp(instant: datetime) -> str:
    if not isinstance(instant, datetime) or instant.utcoffset() is None:
        raise ValueError("dispatch_clock_unavailable")
    return instant.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _refuse_recorded_dispatch(prior: dict[str, Any] | None) -> None:
    if prior is not None:
        if prior["state"] == "AWAITING_PROVIDER_RECONCILIATION":
            raise UploadReconciliationRequired()
        raise UploadRefused(prior["state"])


@dataclass(frozen=True)
class _Ch1DispatchJournal:
    """One exact CH1 slot in the existing local, canonical private vault."""

    root: Path
    vault: Path
    directory: Path
    directory_info: os.stat_result
    identity: dict[str, Any]

    @classmethod
    def open(cls, root: Path, vault: Path, slot: dict[str, Any]) -> _Ch1DispatchJournal:
        directory, info = _dispatch_vault(vault, root)
        return cls(root, vault, directory, info, _dispatch_identity(slot))

    @property
    def intent(self) -> Path:
        return self.directory / f"ch1-dispatch-{self.identity['slot_id']}.intent.json"

    @property
    def result(self) -> Path:
        return self.directory / f"ch1-dispatch-{self.identity['slot_id']}.result.json"

    def require_route(self, directory: Path, info: os.stat_result) -> None:
        if directory != self.directory or not os.path.samestat(info, self.directory_info):
            raise ValueError("dispatch_vault_changed")

    def verify_route(self) -> None:
        self.require_route(*_dispatch_vault(self.vault, self.root))

    def status(self, observed_at: str) -> dict[str, Any] | None:
        self.verify_route()
        prior = _dispatch_status(self.directory, self.identity, self.intent, self.result, observed_at)
        self.verify_route()
        return prior

    def reserve(self, claimed_at: str) -> str:
        try:
            _refuse_recorded_dispatch(self.status(claimed_at))
            # Exclusive creation arbitrates even when two callers saw no history.
            return _write_dispatch_record(self.intent, {**self.identity, "claimed_at_utc": claimed_at})
        except (OSError, ValueError):
            raise UploadRefused("dispatch_claim_not_verified") from None

    def verify_claim(self, digest: str) -> None:
        self.verify_route()
        claim = _read_daemon_record(self.intent)
        if claim is None or claim[1] != digest:
            raise ValueError("dispatch_claim_changed")
        self.verify_route()

    def record_completion(self, digest: str, video_id: str, claimed_at: str, recorded_at: str) -> None:
        self.verify_claim(digest)
        if recorded_at < claimed_at:
            raise ValueError("dispatch_result_binding_unverified")
        result_digest = _write_dispatch_record(self.result, {
            "schema": DISPATCH_RESULT_SCHEMA, "video_id": video_id,
            "intent_sha256": digest, "recorded_at_utc": recorded_at,
        })
        self.verify_route()
        saved = _read_daemon_record(self.result)
        if saved is None or saved[1] != result_digest:
            raise ValueError("dispatch_result_readback_unverified")
        self.verify_route()


def _audit_asset_hashes(root: Path, slot_id: str, video: Path, thumb: Path) -> list[dict[str, str]]:
    """R-HASH: prove the exact files match the locked schedule before any attempt."""
    try:
        schedule = _read_daemon_schedule(root)
    except (OSError, ValueError):
        return [_daemon_rule_failure("R-HASH", "launch_schedule_unreadable")]
    matches = [s for s in schedule["slots"] if isinstance(s, dict) and s.get("slot_id") == slot_id]
    if len(matches) != 1:
        return [_daemon_rule_failure("R-HASH", "slot_schedule_ambiguous" if matches else "slot_not_found")]
    slot = matches[0]
    refusals: list[dict[str, str]] = []
    expected_video = slot.get("sha256")
    expected_thumb = (slot.get("v3_thumbnail") or {}).get("sha256")
    for label, path, expected in (("video", video, expected_video), ("thumbnail", thumb, expected_thumb)):
        if path.is_symlink() or not path.is_file():
            refusals.append(_daemon_rule_failure("R-HASH", f"{label}_missing_or_unsafe"))
            continue
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            refusals.append(_daemon_rule_failure("R-HASH", f"{label}_unreadable"))
            continue
        if not isinstance(expected, str) or actual != expected:
            refusals.append(_daemon_rule_failure("R-HASH", f"{label}_hash_mismatch"))
    return refusals


def run_strict_daemon(
    root: Path = ROOT,
    *,
    vault: Path | None = None,
    slots: list[str] | None = None,
    masters: dict[str, tuple[Path, Path]] | None = None,
    consent_dir: Path | None = None,
    owner_pubkey_path: Path | None = None,
    max_attempts: int = 1,
    clock=None,
) -> dict[str, Any]:
    """The strict, schedule-driven CH1 daemon.

    ``masters`` maps a slot id to its (video, thumbnail) paths. That is the only
    way a file enters the daemon: it never guesses, never imports and never
    pulls from another pillar. A slot with no master is reported, not uploaded.
    """
    _engine_guard()
    clock = _dispatch_now if clock is None else clock
    masters = masters or {}
    vault_dir = vault or default_private_vault()
    schedule = _read_daemon_schedule(root)
    planned = [row for row in schedule["slots"] if isinstance(row, dict)]
    wanted = slots or [row.get("slot_id") for row in planned]

    receipts: list[dict[str, Any]] = []
    uploaded = 0
    attempted = 0
    run_stop_rules = {"R-CI", "R-OWNER", "R-PAUSE", "R-BUDGET"}

    def current_refusals(slot_id: str, instant: datetime) -> list[dict[str, str]]:
        if instant is None:
            return [_daemon_rule_failure("R-TIME", "slot_clock_requires_explicit_offset")]
        return audit_daemon_run(root, vault=vault_dir, slot_id=slot_id, now=instant,
                                max_attempts=max_attempts, _expected_schedule=schedule)

    for slot_id in wanted:
        instant = clock()
        refusals = current_refusals(slot_id, instant)
        if refusals:
            receipts.append({"slot_id": slot_id, "state": "REFUSED", "refusals": refusals})
            if any(item["rule"] in run_stop_rules for item in refusals):
                break
            continue
        slot = next(row for row in planned if row.get("slot_id") == slot_id)
        try:
            journal = _Ch1DispatchJournal.open(root, vault_dir, slot)
            prior = journal.status(_dispatch_utc_stamp(instant))
        except (OSError, ValueError):
            receipts.append({"slot_id": slot_id, "state": "UPLOAD_HISTORY_UNVERIFIED"})
            continue
        if prior is not None:
            receipts.append(prior)
            continue
        if attempted >= max_attempts:
            receipts.append({"slot_id": slot_id, "state": "DEFERRED_ATTEMPT_BUDGET"})
            continue
        if slot_id not in masters:
            receipts.append({"slot_id": slot_id, "state": "AWAITING_MASTER_FILE"})
            continue
        video, thumb = masters[slot_id]
        consent = (consent_dir / f"{slot_id}.consent.json") if consent_dir else None
        signature = (consent_dir / f"{slot_id}.consent.sig") if consent_dir else None
        if consent is None or not consent.is_file() or not signature.is_file():
            receipts.append({"slot_id": slot_id, "state": "AWAITING_OWNER_CONSENT"})
            continue
        # R-HASH: named explicitly so a receipt says which rule stopped it,
        # rather than a generic upload refusal later. The gate re-checks too.
        hash_refusals = _audit_asset_hashes(root, slot_id, video, thumb)
        if hash_refusals:
            receipts.append({"slot_id": slot_id, "state": "REFUSED", "refusals": hash_refusals})
            continue
        # Hashing real masters can straddle the cutoff or a PAUSE. Recheck
        # before the handoff; this does not authorize or interrupt a transfer.
        refusals = current_refusals(slot_id, clock())
        if refusals:
            receipts.append({"slot_id": slot_id, "state": "REFUSED", "refusals": refusals})
            if any(item["rule"] in run_stop_rules for item in refusals):
                break
            continue

        attempted += 1
        try:
            result = run_ch1_upload(
                root, slot_id=slot_id, asset_path=video, thumbnail_path=thumb,
                vault=vault_dir, consent_path=consent,
                owner_pubkey_path=owner_pubkey_path,
                consent_signature_path=signature,
                _expected_schedule=schedule,
                _expected_route=(journal.directory, journal.directory_info),
                _clock=clock,
            )
        except UploadReconciliationRequired:
            receipts.append({"slot_id": slot_id, "state": "AWAITING_PROVIDER_RECONCILIATION"})
            continue
        except UploadRefused as exc:
            receipts.append({"slot_id": slot_id, "state": "UPLOAD_REFUSED", "reason": str(exc)})
            continue
        uploaded += 1
        receipts.append({key: result[key] for key in ("slot_id", "state", "video_id", "privacy", "thumbnail_set")})

    return {
        "schema": "khattri-strict-daemon-run-v1",
        "rules_applied": DAEMON_RULES,
        "slots_considered": len(wanted),
        "attempts": attempted,
        "uploaded": uploaded,
        "receipts": receipts,
        "delete_executed": False,
        "wipe_executed": False,
        "signed_anything": False,
        "truth": (
            "Owner-terminal CH1 path only. A local claim is recorded before a private upload "
            "can start under the existing gates. Uncertain or conflicting results hold instead "
            "of retrying. This does not reconcile other uploaders, vaults or provider outcomes. "
            "It never signs, deletes, wipes or publishes publicly."
        ),
    }


def build_legal_ch1_upload_plan(
    root: Path = ROOT,
    *,
    slot_id: str,
    privacy: str = "private",
    publish_at: str | None = None,
    expected_channel_id: str | None = None,
    oauth_scopes: list[str] | None = None,
) -> dict[str, Any]:
    """Build a fail-closed, least-privilege, dry-run YouTube Data API v3 upload plan for CH1.

    Never executes network calls, never reads or prints OAuth tokens/secrets,
    blocks direct immediate 'public' publishing, and never supports video deletion.
    """
    if privacy not in YT_ALLOWED_PRIVACY:
        raise ValueError("direct_public_publish_blocked: privacy must be 'private' or 'unlisted' only")
    validated_publish_at: str | None = None
    if publish_at is not None:
        if privacy != "private":
            raise ValueError("youtube_schedule_requires_private: scheduled publish_at requires privacy='private'")
        validated_publish_at = _validate_rfc3339_timestamp(publish_at)
    if expected_channel_id is not None and not CHANNEL_ID_PATTERN.fullmatch(expected_channel_id):
        raise ValueError("expected_channel_id must match YouTube channel ID format UC...")

    scope_audit = audit_youtube_oauth_scopes(
        list(oauth_scopes)
        if oauth_scopes is not None
        else [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ]
    )
    if not scope_audit["ok"]:
        raise ValueError("oauth_scope_firewall_blocked:" + ",".join(scope_audit["failures"]))

    schedule_path = root / CH1_LAUNCH_SCHEDULE_REL
    if schedule_path.is_symlink() or not schedule_path.is_file():
        raise ValueError("ch1_launch_schedule_missing")
    schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    guard = schedule.get("lifetime_guardrails") or {}
    if guard.get("delete_existing_videos_allowed") is not False:
        raise ValueError("ch1_delete_guardrail_breached")
    # Owner order 2026-11-24: private/scheduled uploads may be automated after
    # gate pass; PUBLIC go-live always needs a separate manual Owner action.
    if guard.get("public_go_live_manual") is not True:
        raise ValueError("ch1_public_go_live_guardrail_breached")
    channel = schedule.get("channel") or {}
    if channel.get("dubbing_allowed") is not False:
        raise ValueError("ch1_english_only_guardrail_breached")

    slots = schedule.get("slots") or []
    matched = next((s for s in slots if isinstance(s, dict) and s.get("slot_id") == slot_id), None)
    if matched is None:
        raise ValueError(f"unknown_ch1_slot:{slot_id}")
    if matched.get("language") != "en-US" or matched.get("dubbing") is not False:
        raise ValueError("slot_english_only_mismatch")
    thumb = matched.get("v3_thumbnail") or {}
    if thumb.get("width") != 1280 or thumb.get("height") != 720 or thumb.get("metadata_scrubbed") is not True:
        raise ValueError("slot_v3_thumbnail_unverified")

    status_block: dict[str, Any] = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
        "embeddable": True,
        "publicStatsViewable": True,
    }
    if validated_publish_at is not None:
        status_block["publishAt"] = validated_publish_at

    return {
        "schema": "khattri-yt-legal-upload-plan-v1",
        "dry_run_only": True,
        "network_call_executed": False,
        "direct_public_allowed": False,
        "delete_video_supported": False,
        "channel_handle": channel.get("handle", "@unfortunatelyhuman_"),
        "expected_channel_id_pinned": bool(expected_channel_id),
        "slot_id": slot_id,
        "format": matched.get("format"),
        "asset_filename": matched.get("filename"),
        "expected_video_sha256_prefix": str(matched.get("sha256", ""))[:12],
        "thumbnail_filename": thumb.get("filename"),
        "expected_thumbnail_sha256_prefix": str(thumb.get("sha256", ""))[:12],
        "oauth_scope_audit": scope_audit,
        "youtube_api_v3_payload": {
            "endpoint": "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
            "snippet": {
                "title": matched.get("primary_title"),
                "description": matched.get("description"),
                "defaultLanguage": "en-US",
                "defaultAudioLanguage": "en-US",
                "categoryId": "27",
            },
            "status": status_block,
        },
        "truth": (
            "Legal least-privilege YouTube Data API v3 draft/schedule plan only. "
            "Blocks direct immediate public push, blocks video deletion, blocks Gmail/Drive scopes, "
            "and makes zero network calls in dry-run mode."
        ),
    }


# ---------------------------------------------------------------------------
# CH1 GO PACK — everything the Owner must sign, prepared but never signed here.
# ---------------------------------------------------------------------------
# FILE 04 Section E4 is explicit: a real CH1 GO needs the flag flip, the gate
# rewrite, matching worker/test expectations, and real OAuth. This builder does
# NONE of those. It only assembles the one document the Owner signs, plus the
# exact commands to sign and verify it. Building a pack performs no upload, no
# network call, and writes nothing into the Git tree.

GO_PACK_CONSENT_KEYS = (
    "authorization_id", "owner_id", "channel_id", "slot_ids",
    "not_before_utc", "expires_at_utc", "max_uploads",
    "per_slot_sha256", "per_slot_thumbnail_sha256",
    "trading_finance_access", "delete_authorized", "wipe_authorized",
    "cross_pillar_assets",
)


def build_ch1_go_pack(
    out_dir: Path,
    *,
    slots: list[str] | None = None,
    owner_id: str = "KHATTRI",
    channel_id: str | None = None,
    max_uploads: int = 1,
    validity_hours: int = 72,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Assemble the unsigned CH1 consent document plus the Owner sign/verify steps.

    Nothing is signed here. Signing needs the Owner's private key, which by
    RULE 10 stays on the Owner's laptop and never enters this process. The output
    directory must be OUTSIDE the repository so consent material can never be
    committed. An existing approval document is never replaced.
    """
    from scripts.ch1_launch_schedule_gate import CH1_CONSENT_CHANNEL_ID, ch1_consent_channel_failure

    channel_id = CH1_CONSENT_CHANNEL_ID if channel_id is None else channel_id
    if channel_issue := ch1_consent_channel_failure(channel_id):
        return {"ok": False, "reason": channel_issue}
    try:
        schedule = json.loads((ROOT / CH1_LAUNCH_SCHEDULE_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "reason": f"schedule_unreadable:{exc}"}

    slot_docs = {s.get("slot_id"): s for s in schedule.get("slots", []) if isinstance(s, dict)}
    wanted = slots or ["S01_A"]
    unknown = [s for s in wanted if s not in slot_docs]
    if unknown:
        return {"ok": False, "reason": f"unknown_slot:{','.join(unknown)}"}

    target = Path(out_dir).expanduser().resolve()
    try:
        target.relative_to(ROOT)
        return {"ok": False, "reason": "out_dir_inside_repository_forbidden"}
    except ValueError:
        pass

    now = (created_at or datetime.now(timezone.utc)).replace(microsecond=0)
    expires = now + timedelta(hours=max(1, min(int(validity_hours), 24 * 30)))

    per_slot: dict[str, str] = {}
    per_thumb: dict[str, str] = {}
    preview: list[dict[str, Any]] = []
    for slot_id in wanted:
        doc = slot_docs[slot_id]
        thumb = doc.get("v3_thumbnail") or {}
        per_slot[slot_id] = doc.get("sha256")
        per_thumb[slot_id] = thumb.get("sha256")
        preview.append({
            "slot_id": slot_id,
            "filename": doc.get("filename"),
            "sha256": doc.get("sha256"),
            "thumbnail_filename": thumb.get("filename"),
            "thumbnail_sha256": thumb.get("sha256"),
            "publish_time_utc": doc.get("publish_time_utc"),
            "primary_title": doc.get("primary_title"),
            "asset_status": doc.get("asset_status"),
        })

    consent = {
        "authorization_id": f"CH1-GO-{now.strftime('%Y%m%dT%H%M%SZ')}",
        "owner_id": owner_id,
        "channel_id": channel_id,
        "slot_ids": wanted,
        "not_before_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at_utc": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_uploads": max(1, min(int(max_uploads), 100)),
        "per_slot_sha256": per_slot,
        "per_slot_thumbnail_sha256": per_thumb,
        "trading_finance_access": False,
        "delete_authorized": False,
        "wipe_authorized": False,
        "cross_pillar_assets": False,
    }
    assert tuple(sorted(consent)) == tuple(sorted(GO_PACK_CONSENT_KEYS))

    consent_file = target / "ch1-go-consent.json"
    try:
        target.mkdir(parents=True, exist_ok=True)
        with consent_file.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(consent, indent=2, sort_keys=True) + "\n")
    except FileExistsError:
        return {"ok": False, "reason": "existing_consent_document_preserved"}
    except OSError:
        return {"ok": False, "reason": "consent_document_write_failed"}

    return {
        "version": 1,
        "ok": True,
        "rule_text": "FILE 04 Section E4 + RULE 33: the Owner signs; the daemon never signs",
        "consent_file": str(consent_file),
        "consent": consent,
        "slots": preview,
        "owner_steps": [
            "1. Private key laptop pe ho — Drive/Dropbox pe NEVER (RULE 10)",
            "2. Approved public key verifier mein hai; alag key ya fingerprint supply nahi chahiye.",
            f"3. Sign: openssl pkeyutl -sign -inkey OWNER-PRIVATE-KEY.pem -rawin -in {consent_file} -out {consent_file}.sig",
            f"4. Verify offline: python -B scripts/ch1_launch_schedule_gate.py --consent-check --consent-file {consent_file} --consent-signature {consent_file}.sig --slot {wanted[0]} --summary-only",
            "5. For a separately approved audit, use the existing <SLOT>.consent.json and <SLOT>.consent.sig names outside the repository. Do not change the signed bytes or run an uploader based on this pack alone.",
        ],
        "upload_executed": False,
        "network_call_executed": False,
        "signed_here": False,
        "private_key_read": False,
    }


def run_ch1_go_pack(out_dir: str, as_json: bool = False, slots: list[str] | None = None) -> int:
    """CLI entry for the GO pack builder. Exit 1 if the pack could not be built."""
    report = build_ch1_go_pack(Path(out_dir), slots=slots)
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    elif report["ok"]:
        print("CH1 GO PACK — ready for OWNER SIGNATURE (nothing signed here)")
        for item in report["slots"]:
            print(f"  {item['slot_id']:8} {item['publish_time_utc']} UTC  {item['filename']}")
        print(f"  consent file: {report['consent_file']}")
        window = report["consent"]
        print(f"  valid: {window['not_before_utc']} -> {window['expires_at_utc']}")
        print("  OWNER STEPS")
        for step in report["owner_steps"]:
            print(f"    {step}")
        print("  RESULT: READY_FOR_SIGNATURE")
    else:
        print(f"CH1 GO PACK REFUSED: {report['reason']}")
    return 0 if report["ok"] else 1


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secure creator control plane")
    sub = parser.add_subparsers(dest="command")
    pre = sub.add_parser("preflight", help="validate an input without external activity")
    pre.add_argument("--slug", required=True); pre.add_argument("--dry-run", action="store_true")
    ytp = sub.add_parser("yt-plan", help="build a least-privilege private/unlisted CH1 YouTube API v3 dry-run plan")
    ytp.add_argument("--slot", required=True, help="CH1 slot ID (e.g. S04_NEW, S05_NEW, L01_NEW)")
    ytp.add_argument("--privacy", default="private", help="private or unlisted ONLY (direct public blocked)")
    ytp.add_argument("--publish-at", default=None, help="Optional RFC-3339 schedule time (requires privacy=private)")
    ytp.add_argument("--expected-channel-id", default=None, help="Optional pinned UC... channel ID")
    ytp.add_argument("--scope", action="append", default=None, help="OAuth scope(s) to audit against least-privilege firewall")
    ytp.add_argument("--dry-run", action="store_true", help="Required: offline dry-run plan only")
    prep = sub.add_parser(
        "ch1-upload-gate",
        help="prove every offline precondition for a real CH1 upload (no network, no upload)",
    )
    prep.add_argument("--slot", required=True, help="CH1 slot ID (e.g. S04_NEW)")
    prep.add_argument("--vault", default=None, help="Owner private vault dir (default: %%LOCALAPPDATA%%\\KhattriSovereignCore\\private-vault)")
    prep.add_argument("--consent-file", required=True, help="Owner signed consent JSON (outside the repo)")
    prep.add_argument("--consent-signature", required=True, help="Ed25519 detached signature of the consent file")
    prep.add_argument("--owner-pubkey", default=None, help="Optional legacy public-key copy (never selects the trusted key)")
    prep.add_argument("--asset", default=None, help="Optional local video file to hash-bind")
    prep.add_argument("--thumbnail", default=None, help="Optional local thumbnail file to hash-bind")
    execs = sub.add_parser(
        "ch1-upload",
        help="actually upload one CH1 video (Owner laptop only; refuses CI and non-TTY)",
    )
    execs.add_argument("--slot", required=True, help="CH1 slot ID (e.g. S04_NEW)")
    execs.add_argument("--asset", required=True, help="Local video file, hash-bound to the locked schedule")
    execs.add_argument("--thumbnail", required=True, help="Local thumbnail file, hash-bound to the locked schedule")
    execs.add_argument("--vault", default=None, help="Owner private vault dir")
    execs.add_argument("--consent-file", required=True, help="Owner signed consent JSON (outside the repo)")
    execs.add_argument("--consent-signature", required=True, help="Ed25519 detached signature")
    execs.add_argument("--owner-pubkey", default=None, help="Optional legacy public-key copy (never selects the trusted key)")
    awake = sub.add_parser(
        "stay-awake",
        help="keep the Owner laptop awake and online for an upload run (preview unless --apply)",
    )
    awake.add_argument("--apply", action="store_true", help="Actually change the Windows power plan")
    stock = sub.add_parser(
        "stock",
        help="work through CH1 slots that already hold Owner consent (Owner laptop only)",
    )
    stock.add_argument("--vault", default=None, help="Owner private vault dir")
    stock.add_argument("--consent-dir", required=True, help="Folder of <SLOT>.consent.json + .sig files")
    stock.add_argument("--owner-pubkey", default=None, help="Optional legacy public-key copy (never selects the trusted key)")
    stock.add_argument("--slot", action="append", default=None, help="Limit to these slot IDs (repeatable)")
    stock.add_argument("--max-attempts", type=int, default=STOCK_MAX_ATTEMPTS_PER_RUN)
    stock.add_argument("--check", action="store_true", help="Readiness report only; upload nothing")
    strict = sub.add_parser(
        "ch1-daemon",
        help="strict schedule-driven CH1 daemon (FILE 04 rules; Owner laptop only)",
    )
    strict.add_argument("--vault", default=None, help="Owner private vault dir")
    strict.add_argument("--consent-dir", default=None, help="Folder of <SLOT>.consent.json + .sig")
    strict.add_argument("--owner-pubkey", default=None, help="Optional legacy public-key copy (never selects the trusted key)")
    strict.add_argument("--master", action="append", default=None,
                        metavar="SLOT=VIDEO=THUMB", help="Bind a slot to its master file and thumbnail")
    strict.add_argument("--slot", action="append", default=None, help="Limit to these slot IDs")
    strict.add_argument("--max-attempts", type=int, default=1)
    strict.add_argument("--audit-only", action="store_true", help="Report refusals; upload nothing")
    airgap = sub.add_parser(
        "pillar-lock",
        help="prove the RULE 15 zero-mix boundary for every pillar (read-only, no upload)",
    )
    airgap.add_argument("--json", action="store_true", help="Machine-readable report")
    strictall = sub.add_parser(
        "pillar-strict",
        help="apply the 12 CH1 strict rules to every pillar (read-only, no upload)",
    )
    strictall.add_argument("--json", action="store_true", help="Machine-readable report")
    gopack = sub.add_parser(
        "ch1-go-pack",
        help="prepare the unsigned CH1 GO consent doc + Owner sign steps (never signs)",
    )
    gopack.add_argument("--out-dir", required=True, help="Folder OUTSIDE the repo for the consent doc")
    gopack.add_argument("--slot", action="append", default=None, help="Slot IDs (default S01_A)")
    gopack.add_argument("--json", action="store_true")
    oneroof = sub.add_parser(
        "one-roof",
        help="run the read-only One Roof 6-pillar and 24/7 worker readiness check",
    )
    oneroof.add_argument("--json", action="store_true", help="Machine-readable report")
    sub.add_parser("run", help="run all safe agents and production planning once")
    sub.add_parser("autopilot", help="one command: tests, repair, plan, audit and report")
    watch = sub.add_parser("watch", help="continuously run safe agents"); watch.add_argument("--once", action="store_true")
    dash = sub.add_parser("dashboard", help="serve local live dashboard")
    dash.add_argument("--host"); dash.add_argument("--port", type=int)
    # Backwards-compatible preflight interface.
    parser.add_argument("--slug"); parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    command = args.command or ("preflight" if args.slug else None)
    if command == "preflight":
        if not args.dry_run: parser.error("Dry-run only; pass --dry-run. Upload is not implemented here.")
        try: slug = validate_slug(args.slug)
        except ValueError as exc: parser.error(str(exc))
        print("SAFE PREFLIGHT — DRY RUN ONLY"); print(f"Candidate slug: {slug}")
        print("No API request, credential access, or upload was made."); return 0
    if command == "yt-plan":
        if not args.dry_run:
            parser.error("Dry-run only in repository CLI; pass --dry-run.")
        try:
            plan = build_legal_ch1_upload_plan(
                ROOT,
                slot_id=args.slot,
                privacy=args.privacy,
                publish_at=args.publish_at,
                expected_channel_id=args.expected_channel_id,
                oauth_scopes=args.scope,
            )
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0
    if command == "ch1-upload-gate":
        try:
            report = build_upload_execution_gate(
                ROOT,
                slot_id=args.slot,
                vault=Path(args.vault) if args.vault else None,
                consent_path=Path(args.consent_file),
                owner_pubkey_path=Path(args.owner_pubkey) if args.owner_pubkey else None,
                consent_signature_path=Path(args.consent_signature),
                asset_path=Path(args.asset) if args.asset else None,
                thumbnail_path=Path(args.thumbnail) if args.thumbnail else None,
            )
        except (ValueError, OSError, TypeError) as exc:
            print(json.dumps({"schema": "khattri-ch1-upload-execution-gate-v1",
                              "upload_authorized": False,
                              "network_call_executed": False,
                              "upload_executed": False,
                              "failures": [f"gate_error:{type(exc).__name__}"],
                              "state": "BLOCKED_ERROR"}, indent=2))
            return 2
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    if command == "pillar-lock":
        return run_pillar_isolation_lock(as_json=bool(getattr(args, "json", False)))
    if command == "pillar-strict":
        return run_all_pillar_strict_audit(as_json=bool(getattr(args, "json", False)))
    if command == "ch1-go-pack":
        return run_ch1_go_pack(
            args.out_dir,
            as_json=bool(getattr(args, "json", False)),
            slots=args.slot,
        )
    if command == "one-roof":
        from deployment.ch1_ch2_worker import worker as readiness_worker
        from scripts import one_roof_lane_status

        probe = readiness_worker.probe_one_roof(ROOT)
        lanes_report = one_roof_lane_status.build_status()
        worker_report = readiness_worker.evaluate_once(ROOT, cycle=1)
        payload = {
            "schema": "KHATTRI_ONE_ROOF_CLI_V1",
            "ok": bool(probe.get("ok")) and bool(worker_report.get("ok")),
            "contracts_valid": bool(probe.get("contracts_valid")),
            "worker_ok": bool(worker_report.get("ok")),
            "worker_state": worker_report.get("state"),
            "one_roof": probe,
            "lane_status": lanes_report,
            "publish_authorized": False,
            "trading_unlocked": False,
            "external_network_calls": 0,
        }
        if bool(getattr(args, "json", False)):
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            cloud_pct = (probe.get("no_laptop_24x7") or {}).get("percent")
            print(
                f"ONE_ROOF_CLI ok={payload['ok']} contracts_valid={payload['contracts_valid']} "
                f"worker_state={payload['worker_state']} no_laptop_24x7_pct={cloud_pct} "
                f"publish_authorized=false trading_unlocked=false"
            )
        return 0 if payload["contracts_valid"] else 1
    if command == "ch1-daemon":
        masters: dict[str, tuple[Path, Path]] = {}
        for item in (args.master or []):
            parts = item.split("=")
            if len(parts) != 3 or not all(parts):
                print(json.dumps({"schema": "khattri-strict-daemon-run-v1", "ok": False,
                                  "refused": "master_argument_must_be_SLOT=VIDEO=THUMB"}, indent=2))
                return 3
            masters[parts[0]] = (Path(parts[1]), Path(parts[2]))
        try:
            if args.audit_only:
                schedule = _read_daemon_schedule(ROOT)
                wanted = args.slot or [s.get("slot_id") for s in schedule["slots"] if isinstance(s, dict)]
                report = {
                    "schema": "khattri-strict-daemon-audit-v1",
                    "rules_applied": DAEMON_RULES,
                    "slots": [{"slot_id": slot,
                               "refusals": audit_daemon_run(ROOT,
                                                            vault=Path(args.vault) if args.vault else None,
                                                            slot_id=slot,
                                                            max_attempts=args.max_attempts,
                                                            master=masters.get(slot),
                                                            consent_dir=Path(args.consent_dir) if args.consent_dir else None,
                                                            owner_pubkey_path=Path(args.owner_pubkey) if args.owner_pubkey else None)}
                              for slot in wanted],
                    "upload_executed": False,
                }
            else:
                report = run_strict_daemon(
                    ROOT,
                    vault=Path(args.vault) if args.vault else None,
                    slots=args.slot,
                    masters=masters,
                    consent_dir=Path(args.consent_dir) if args.consent_dir else None,
                    owner_pubkey_path=Path(args.owner_pubkey) if args.owner_pubkey else None,
                    max_attempts=args.max_attempts,
                )
        except UploadRefused as exc:
            print(json.dumps({"schema": "khattri-strict-daemon-run-v1", "ok": False,
                              "refused": str(exc), "upload_executed": False}, indent=2))
            return 3
        except (ValueError, OSError, TypeError):
            print(json.dumps({"schema": "khattri-strict-daemon-run-v1", "ok": False,
                              "refused": "daemon_error_fail_closed"}, indent=2))
            return 3
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report.get("upload_authorized") else 1
    if command == "ch1-upload":
        try:
            result = execute_ch1_upload(
                ROOT,
                slot_id=args.slot,
                asset_path=Path(args.asset),
                thumbnail_path=Path(args.thumbnail),
                vault=Path(args.vault) if args.vault else None,
                consent_path=Path(args.consent_file),
                owner_pubkey_path=Path(args.owner_pubkey) if args.owner_pubkey else None,
                consent_signature_path=Path(args.consent_signature),
            )
        except UploadReconciliationRequired as exc:
            print(json.dumps({"schema": "khattri-ch1-upload-result-v1", "ok": False,
                              "state": str(exc), "upload_executed": None,
                              "delete_executed": False, "wipe_executed": False},
                             indent=2, ensure_ascii=False))
            return 4
        except UploadRefused as exc:
            print(json.dumps({"schema": "khattri-ch1-upload-result-v1", "ok": False,
                              "refused": str(exc), "upload_executed": False,
                              "delete_executed": False, "wipe_executed": False},
                             indent=2, ensure_ascii=False))
            return 3
        except (ValueError, OSError, TypeError):
            print(json.dumps({"schema": "khattri-ch1-upload-result-v1", "ok": False,
                              "refused": "engine_error_fail_closed", "upload_executed": False},
                             indent=2, ensure_ascii=False))
            return 3
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["dispatch_receipt_verified"] else 4
    if command == "stay-awake":
        report = apply_stay_awake(apply=bool(args.apply))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report.get("state") in ("APPLIED", "PREVIEW_ONLY_NOTHING_CHANGED") else 1
    if command == "stock":
        try:
            if args.check:
                report = inspect_stock_readiness(
                    ROOT,
                    vault=Path(args.vault) if args.vault else None,
                    consent_path=None,
                    owner_pubkey_path=Path(args.owner_pubkey) if args.owner_pubkey else None,
                    slots=args.slot,
                )
            else:
                report = run_stock_daemon(
                    ROOT,
                    vault=Path(args.vault) if args.vault else None,
                    slots=args.slot,
                    consent_dir=Path(args.consent_dir),
                    owner_pubkey_path=Path(args.owner_pubkey) if args.owner_pubkey else None,
                    max_attempts=args.max_attempts,
                )
        except UploadRefused as exc:
            print(json.dumps({"schema": "khattri-stock-daemon-run-v1", "ok": False,
                              "refused": str(exc), "upload_executed": False}, indent=2))
            return 3
        except (ValueError, OSError, TypeError):
            print(json.dumps({"schema": "khattri-stock-daemon-run-v1", "ok": False,
                              "refused": "stock_error_fail_closed"}, indent=2))
            return 3
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    if command in ("run", "autopilot", "watch"):
        from autopilot.controller import Controller
        from autopilot.operations import run_tests
        from autopilot.safety import CycleBlocked, stop_requested
        stopped,reason=stop_requested(ROOT)
        if stopped:
            print(json.dumps({"status":"stopped","reason":reason,"actions_started":False},indent=2));return 2
        test_result = run_tests(ROOT) if command == "autopilot" else None
        if test_result is not None and not test_result["ok"]:
            print(json.dumps({"status": "blocked", "tests": test_result, "actions_started": False}, indent=2)); return 2
        try:
            controller = Controller(ROOT)
        except (OSError, ValueError, TypeError, AttributeError):
            print(json.dumps({"status": "blocked", "reason": "configuration is unavailable or unsafe",
                              "actions_started": False}, indent=2))
            return 2
        if command in ("run", "autopilot") or args.once:
            try:
                report = controller.run_once()
            except CycleBlocked as exc:
                print(json.dumps({"status": "blocked", "reason": str(exc),
                                  "actions_started": exc.actions_started}, indent=2))
                return 2
            if test_result is not None: report["tests"] = test_result
            print(json.dumps(report, indent=2))
            return 0 if report.get("status") == "ok" else 1
        watch_status = controller.run_forever()
        print(json.dumps({"status": watch_status}, indent=2))
        return 0 if watch_status == "stopped" else 2
    if command == "dashboard":
        from autopilot.config import load_config
        from autopilot.server import Dashboard
        try:
            cfg = load_config(ROOT)["security"]
            dashboard = Dashboard(ROOT)
            host, port = args.host or cfg["bind"], args.port or int(cfg["port"])
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            print(json.dumps({"status": "blocked", "reason": "configuration is unavailable or unsafe",
                              "actions_started": False}, indent=2))
            return 2
        dashboard.serve(host, port); return 0
    parser.print_help(); return 2

def main(argv: list[str] | None = None) -> int: return cli(argv)
if __name__ == "__main__": raise SystemExit(main())
