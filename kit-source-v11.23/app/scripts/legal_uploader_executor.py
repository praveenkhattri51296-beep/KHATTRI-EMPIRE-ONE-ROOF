"""Khattri YouTube legal-uploader executor — FILE 04 Section E4(d), Phase 2.

Owner-terminal CH1 private upload only. The offline signed-scope, vault, asset,
English-only and private-plan checks still precede token exchange. The issued
token must read back the exact signed channel before any provider write.

Before creating an upload session, require the bound local root/kit histories
and use their same OS lock for the history checks and flushed write-once intent.
Pending attempts count against quota and hold the slot even after restart.
Missing or conflicting results are not permission to retry. Both legacy ledgers
are read-only.

Record the provider's video ID before optional thumbnail and status reporting.
This guard does not cover unbound machines, rollbacks or older uploader copies.
No provider reconciliation or unattended grant is inferred.

NETWORK USE IS DECLARED: oauth2.googleapis.com (token) and www.googleapis.com
(YouTube channel readback, video upload and thumbnail) ONLY. Redirects and
environment proxies are not used, and no endpoint override is exposed.

No scheduled or headless execution, public/unlisted publish, delete, wipe,
or credential logging. The sealed vault is read-only to this executor.

Exit codes: 0 recorded video and status summary, 3 refused before a provider
write, 4 unresolved dispatch/receipt (do not retry), 1 usage or status I/O.

Usage (Owner laptop, real terminal ONLY, proof OUTSIDE this kit):
    set KHATTRI_ENGINE_ALLOW=YES_I_AM_THE_OWNER
    python -I -B app/scripts/legal_uploader_executor.py --slot S01_A ^
        --vault <vault-dir> --consent <consent.json> ^
        --consent-signature <consent.sig> ^
        --asset <video.mp4> --thumbnail <thumb.jpg>
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

SCHEMA = "KHATTRI_LEGAL_UPLOADER_RESULT_V1"
RESULT_NAME = "legal-uploader-result.json"
UPLOADS_LEDGER_NAME = "legal-uploads-ledger.jsonl"
INTENT_SCHEMA = "khattri-kit-ch1-intent-v1"
RESULT_SCHEMA = "khattri-kit-ch1-result-v1"
MAX_STATE_BYTES = 256 * 1024
MAX_DISPATCH_RECORDS = 256
_SLOT_ID = re.compile(r"[A-Z0-9][A-Z0-9_]{0,63}")
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_SHA256 = re.compile(r"[a-f0-9]{64}")

# Declared network surface. Constants only — no override exists by design.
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
HTTP_TIMEOUT_SECONDS = 120
MAX_RESPONSE_BODY = 1024 * 1024
MAX_UPLOAD_BYTES = 128 * 1024 * 1024 * 1024

ENGINE_ALLOW_ENV = "KHATTRI_ENGINE_ALLOW"
ENGINE_ALLOW_VALUE = "YES_I_AM_THE_OWNER"

# The entry guard runs before loading the verifier or reading any assets.
# Keep these names aligned with its CH1_DISPATCH_HALT_MARKERS.
HALT_NAMES = ("SECURITY-HALT", "SECURITY-HALT.flag", "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag",
              "UPDATE-HEALTH-REQUIRED.json", "RESTART-FOR-UPDATE.flag")
PAUSE_NAMES = ("STOP", "PAUSE", "PAUSE.flag")


class UploadRefused(RuntimeError):
    """Refusal without secret material in the message."""


class DispatchUnverified(UploadRefused):
    """Provider outcome or its durable local receipt needs reconciliation."""


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


class _BlockYouTubeRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward OAuth payloads or Authorization headers.


def _youtube_open(request: Request, *, timeout: int):
    """Fixed HTTPS egress; do not use injected proxies or follow redirects."""
    engine_guard()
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


def _load_hook(kit_root: Path):  # noqa: ANN001, ANN202 - sibling module loader
    """Import the Phase-1 hook from inside this kit. Nothing outside the kit."""
    hook_py = kit_root / "app" / "scripts" / "legal_uploader_hook.py"
    if hook_py.is_symlink() or not hook_py.is_file():
        raise UploadRefused("phase1_hook_absent_in_kit")
    spec = importlib.util.spec_from_file_location("_kit_legal_hook", hook_py)
    if spec is None or spec.loader is None:
        raise UploadRefused("phase1_hook_unloadable")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def engine_guard() -> None:
    """Refuse unless a real Owner drives a real terminal. No override."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise UploadRefused("engine_refuses_ci_runners")
    if not sys.stdin.isatty():
        raise UploadRefused("engine_requires_an_interactive_owner_terminal")
    if os.environ.get(ENGINE_ALLOW_ENV) != ENGINE_ALLOW_VALUE:
        raise UploadRefused("engine_requires_explicit_owner_confirmation_env")


def check_owner_halts(kit_root: Path, runtime: Path) -> None:
    """An existing, linked or unreadable halt marker is not permission to act."""
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        raise UploadRefused("owner_pause_active")
    for folder in (kit_root, kit_root / "app", runtime):
        for name in (*PAUSE_NAMES, *HALT_NAMES):
            try:
                (folder / name).lstat()
            except FileNotFoundError:
                continue
            except OSError:
                raise UploadRefused("owner_halt_state_unverified") from None
            raise UploadRefused("owner_pause_active" if name in PAUSE_NAMES else "owner_security_halt_active")


def _plain(info: os.stat_result, kind) -> bool:
    return (kind(info.st_mode) and not
            (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)))


def _dispatch_runtime(kit_root: Path, runtime: Path) -> os.stat_result:
    """Do not silently replace the kit's history with a caller's empty folder."""
    try:
        expected = kit_root.expanduser().absolute() / "runtime"
        info = expected.lstat()
        if (runtime.expanduser().absolute() != expected or expected.resolve(strict=True) != expected
                or (os.name == "nt" and str(expected).startswith("\\\\")) or not _plain(info, stat.S_ISDIR)
                or (hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or info.st_mode & 0o022))):
            raise ValueError("not canonical private kit runtime")
        return info
    except (OSError, ValueError, RuntimeError):
        raise UploadRefused("dispatch_runtime_unverified") from None


def _file_stamp(info: os.stat_result) -> tuple[int, int, int, int]:
    if not _plain(info, stat.S_ISREG) or info.st_nlink != 1:
        raise ValueError("not a plain, single-link file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _read_state(path: Path) -> bytes | None:
    try:
        before = _file_stamp(path.lstat())
    except FileNotFoundError:
        return None
    if not 0 < before[2] <= MAX_STATE_BYTES:
        raise ValueError("invalid state length")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as file:
        if _file_stamp(os.fstat(file.fileno())) != before:
            raise ValueError("state replaced during open")
        raw = file.read(MAX_STATE_BYTES + 1)
        if len(raw) != before[2] or _file_stamp(os.fstat(file.fileno())) != before or _file_stamp(path.lstat()) != before:
            raise ValueError("state changed during read")
    return raw


def _state_object(raw: bytes) -> dict:
    def unique(pairs):
        fields = {}
        for name, value in pairs:
            if name in fields:
                raise ValueError("duplicate state field")
            fields[name] = value
        return fields

    def refuse_constant(_value):
        raise ValueError("non-JSON state constant")

    row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=refuse_constant)
    if not isinstance(row, dict):
        raise ValueError("invalid state object")
    return row


def _read_legacy_history(path: Path, now: datetime) -> list[dict]:
    """Read past receipts only. A corrupt tail is not an empty allowance."""
    try:
        raw = _read_state(path)
        if raw is None:
            return []
        if not raw.endswith(b"\n"):
            raise ValueError("incomplete receipt")
        rows = [_state_object(line) for line in raw.splitlines()]
        seen_slots, seen_videos = set(), set()
        for row in rows:
            if (set(row) != {"authorization_id", "slot_id", "video_id", "privacy", "uploaded_utc"}
                    or not _valid_id(_SLOT_ID, row["slot_id"]) or not _valid_id(_VIDEO_ID, row["video_id"])
                    or not isinstance(row["authorization_id"], str) or not row["authorization_id"].strip()
                    or row["privacy"] != "private" or not _known_utc(row["uploaded_utc"], now)
                    or row["slot_id"] in seen_slots or row["video_id"] in seen_videos):
                raise ValueError("ambiguous legacy history")
            seen_slots.add(row["slot_id"])
            seen_videos.add(row["video_id"])
        return rows
    except (OSError, ValueError, RecursionError):
        raise UploadRefused("uploads_ledger_unverified") from None


def _valid_id(pattern: re.Pattern, value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _known_utc(value: object, now: datetime) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|\+00:00)", value):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) <= now
    except ValueError:
        return False


def _stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check_dispatch_history(runtime: Path, scope: dict, authorization_id: str, max_uploads: int) -> None:
    now = _now()
    legacy = _read_legacy_history(runtime / UPLOADS_LEDGER_NAME, now)
    slot = scope["slot_id"]
    older = next((row for row in legacy if row["slot_id"] == slot), None)
    pending, result_paths = {}, {}
    prefix = "legal-upload-"
    try:
        for path in runtime.iterdir():
            name, folded = path.name, path.name.casefold()
            if not folded.startswith(prefix):
                continue
            if folded.endswith(".result.json"):
                key = name[len(prefix):-len(".result.json")]
                if name != f"{prefix}{key}.result.json" or not _valid_id(_SLOT_ID, key):
                    raise ValueError("ambiguous result name")
                result_paths[key] = path
            elif folded.endswith(".intent.json"):
                key = name[len(prefix):-len(".intent.json")]
                if name != f"{prefix}{key}.intent.json" or not _valid_id(_SLOT_ID, key):
                    raise ValueError("ambiguous intent name")
                raw = _read_state(path)
                if raw is None:
                    raise ValueError("intent disappeared")
                row = _state_object(raw)
                if (set(row) != set(scope) | {"claimed_at_utc"} or row["schema"] != INTENT_SCHEMA
                        or row["slot_id"] != key or row["platform"] != "youtube" or row["action"] != "private_upload"
                        or row["channel_id"] != scope["channel_id"] or not _known_utc(row["claimed_at_utc"], now)
                        or not row["claimed_at_utc"].endswith("Z")
                        or not all(_valid_id(_SHA256, row[name]) for name in
                                   ("grant_sha256", "asset_sha256", "thumbnail_sha256"))):
                    raise ValueError("invalid intent")
                pending[key] = row, hashlib.sha256(raw).hexdigest()
            if len(pending) + len(result_paths) > MAX_DISPATCH_RECORDS:
                raise ValueError("history too large")
        if result_paths.keys() - pending.keys():
            raise ValueError("result without intent")
        if slot in pending:
            claim, digest = pending[slot]
            # Re-signing the same slot does not create a new upload opportunity.
            if any(claim[key] != value for key, value in scope.items() if key != "grant_sha256") or slot not in result_paths:
                raise ValueError("attempt needs reconciliation")
            raw = _read_state(result_paths[slot])
            done = _state_object(raw) if raw is not None else {}
            if (set(done) != {"schema", "intent_sha256", "video_id", "uploaded_utc"}
                    or done["schema"] != RESULT_SCHEMA or done["intent_sha256"] != digest
                    or not _valid_id(_VIDEO_ID, done["video_id"]) or not _known_utc(done["uploaded_utc"], now)
                    or not done["uploaded_utc"].endswith("Z") or done["uploaded_utc"] < claim["claimed_at_utc"]
                    or (older is not None and older["video_id"] != done["video_id"])):
                raise ValueError("result does not prove completion")
            raise UploadRefused("dispatch_slot_already_uploaded")
    except (OSError, ValueError, RecursionError):
        raise DispatchUnverified("dispatch_history_requires_reconciliation") from None
    if older is not None:
        raise UploadRefused("dispatch_slot_already_uploaded")
    used = sum(row["authorization_id"] == authorization_id for row in legacy)
    used += sum(row["grant_sha256"] == scope["grant_sha256"] for row, _ in pending.values())
    if used >= max_uploads:
        raise UploadRefused(f"consent_quota_exhausted:{used}_of_{max_uploads}")


def _write_record(path: Path, record: dict) -> str:
    """Create once, flush, and re-read. Never erase or repair a partial record."""
    raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as file:
        if file.write(raw) != len(raw):
            raise OSError("short dispatch write")
        file.flush()
        os.fsync(file.fileno())
    if os.name != "nt":
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    if _read_state(path) != raw:
        raise ValueError("dispatch record readback mismatch")
    return hashlib.sha256(raw).hexdigest()


def build_legal_plan(schedule: dict, slot_id: str) -> dict:
    """Rebuild the legal plan from the locked schedule. Mirrors the repo plan
    builder's guardrails; privacy is FORCED private (no flag exists)."""
    guard = schedule.get("lifetime_guardrails") or {}
    if not isinstance(guard, dict) or guard.get("delete_existing_videos_allowed") is not False:
        raise UploadRefused("ch1_delete_guardrail_breached")
    channel = schedule.get("channel") or {}
    if not isinstance(channel, dict) or channel.get("dubbing_allowed") is not False:
        raise UploadRefused("ch1_english_only_guardrail_breached")
    matches = [row for row in schedule["slots"] if isinstance(row, dict) and row.get("slot_id") == slot_id]
    if len(matches) != 1:
        raise UploadRefused("ch1_slot_missing_or_ambiguous")
    matched = matches[0]
    if matched.get("language") != "en-US" or matched.get("dubbing") is not False:
        raise UploadRefused("slot_english_only_mismatch")
    thumb = matched.get("v3_thumbnail") or {}
    if not isinstance(thumb, dict) or thumb.get("width") != 1280 or thumb.get("height") != 720 \
            or thumb.get("metadata_scrubbed") is not True:
        raise UploadRefused("slot_v3_thumbnail_unverified")
    return {
        "schema": "khattri-yt-legal-upload-plan-v1",
        "slot_id": slot_id,
        "privacy_forced": "private",
        "snippet": {
            "title": matched.get("primary_title"),
            "description": matched.get("description"),
            "defaultLanguage": "en-US",
            "defaultAudioLanguage": "en-US",
            "categoryId": "27",
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
            "publicStatsViewable": True,
        },
    }


def load_vault_session(vault_path: Path, hook) -> dict:  # noqa: ANN001, ANN202
    """Load the OAuth session from the private vault file. Secret values stay
    in this dict only; callers must delete it immediately after the exchange.

    The offline gate just verified this same vault, so this re-reads that file
    and re-checks the three secret keys — it can only see what the gate saw.
    """
    resolved = vault_path.expanduser().resolve()
    token_path = resolved / hook.OAUTH_TOKEN_FILENAME
    if token_path.is_symlink() or not token_path.is_file():
        raise UploadRefused("oauth_session_missing_in_private_vault")
    try:
        session = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UploadRefused("oauth_session_unreadable_or_invalid_json") from None
    if not isinstance(session, dict):
        raise UploadRefused("oauth_session_not_object")
    for key in ("client_id", "client_secret", "refresh_token"):
        value = session.get(key)
        if not isinstance(value, str) or not value.strip():
            raise UploadRefused(f"oauth_session_missing_{key}")
    return session


def exchange_refresh_token(session: dict, hook) -> str:  # noqa: ANN001
    """Trade the vault refresh token for a short-lived access token. Returns
    the token for the immediate upload call; never writes or prints it."""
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
    scopes_ok, _failures = hook._audit_scopes(scopes)
    del document
    if not scopes_ok:
        raise UploadRefused("oauth_granted_scope_firewall_blocked")
    if set(scopes) != hook.YT_ALLOWED_SCOPES:
        raise UploadRefused("oauth_granted_upload_and_readonly_scopes_required")
    return token


def _verify_oauth_channel(access_token: str, expected_channel_id: object, verifier) -> None:
    """Bind the token used for upload to the signed CH1 target before any write."""
    engine_guard()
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


def start_resumable_session(access_token: str, plan: dict) -> str:
    body = json.dumps({
        "snippet": plan["snippet"],
        "status": plan["status"],
    }).encode("utf-8")
    request = Request(
        YOUTUBE_UPLOAD_URL,
        data=body,
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(plan["byte_count"]),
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


def stream_video(location: str, asset_path: Path, access_token: str) -> dict:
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
        # Stream the file handle, never slurp: a real CH1 master is hundreds
        # of megabytes and must never be fully resident in memory.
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


def set_thumbnail(video_id: str, thumbnail_path: Path, access_token: str) -> bool:
    try:
        data = thumbnail_path.read_bytes()
    except OSError:
        return False
    request = Request(
        YOUTUBE_THUMBNAIL_URL + "?videoId=" + _formencode(video_id),
        data=data,
        headers={"Authorization": "Bearer " + access_token, "Content-Type": "image/png"},
        method="POST",
    )
    try:
        with _youtube_open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            response.read(MAX_RESPONSE_BODY)
    except (HTTPError, URLError, OSError):
        return False
    return True


def execute_upload(
    kit_root: Path,
    runtime: Path,
    *,
    slot_id: str,
    consent_path: Path,
    owner_pubkey_path: Path | None = None,
    consent_signature_path: Path,
    asset_path: Path,
    thumbnail_path: Path,
    schedule_path: Path,
    vault_path: Path,
) -> dict:
    """Reserve before dispatch; never use a replay as reconciliation."""
    check_owner_halts(kit_root, runtime)
    engine_guard()
    runtime_info = _dispatch_runtime(kit_root, runtime)
    hook = _load_hook(kit_root)
    if not _valid_id(_SLOT_ID, slot_id):
        raise UploadRefused("ch1_slot_id_invalid")
    assets = (asset_path, thumbnail_path)
    try:
        initial_assets = tuple(_file_stamp(path.lstat()) for path in assets)
    except (OSError, ValueError):
        raise UploadRefused("dispatch_assets_unverified") from None

    gate = hook.build_hook_report(
        kit_root,
        slot_id=slot_id,
        consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path,
        asset_path=asset_path,
        thumbnail_path=thumbnail_path,
        schedule_path=schedule_path,
        vault_path=vault_path,
    )
    if gate.get("upload_authorized") is not True:
        raise UploadRefused("offline_gate_closed:" + ",".join(gate.get("failures") or []))

    # Use the verified snapshot; do not derive grants from reread consent files.
    verifier = hook._load_signed_consent_gate()
    authorization_id, max_uploads = gate.get("authorization_id"), gate.get("max_uploads")
    consent_expires_at = gate.get("expires_at_utc")
    effective = hook._parse_utc(gate.get("not_before_utc"))
    deadline = hook._parse_utc(consent_expires_at)
    expected_channel_id = gate.get("signed_channel_id")
    if verifier.ch1_consent_channel_failure(expected_channel_id):
        raise UploadRefused("ch1_verified_channel_scope_unavailable")
    if (not isinstance(authorization_id, str) or not authorization_id.strip()
            or type(max_uploads) is not int or not 1 <= max_uploads <= 100):
        raise UploadRefused("verified_consent_scope_unavailable")
    try:
        grant_sha = hashlib.sha256(authorization_id.encode("utf-8")).hexdigest()
    except UnicodeError:
        raise UploadRefused("verified_consent_scope_unavailable") from None

    def read_schedule():
        try:
            return hook._read_launch_schedule(schedule_path, verifier)
        except (OSError, ValueError, RecursionError):
            raise UploadRefused("ch1_launch_schedule_unreadable") from None

    schedule, schedule_sha = read_schedule()
    if gate.get("slot_id") != slot_id or schedule_sha != gate.get("schedule_sha256"):
        raise UploadRefused("dispatch_schedule_changed")
    plan = build_legal_plan(schedule, slot_id)
    slot_doc = next(row for row in schedule["slots"] if isinstance(row, dict) and row.get("slot_id") == slot_id)
    asset_sha, thumb_sha = gate.get("asset_sha256"), gate.get("thumbnail_sha256")
    if (not _valid_id(_SHA256, asset_sha) or not _valid_id(_SHA256, thumb_sha)
            or asset_sha != slot_doc.get("sha256") or thumb_sha != slot_doc["v3_thumbnail"].get("sha256")):
        raise UploadRefused("dispatch_asset_scope_unverified")
    identity = {"schema": INTENT_SCHEMA, "platform": "youtube", "action": "private_upload",
                "channel_id": expected_channel_id, "slot_id": slot_id, "grant_sha256": grant_sha,
                "asset_sha256": asset_sha, "thumbnail_sha256": thumb_sha}
    intent = runtime / f"legal-upload-{slot_id}.intent.json"
    completion = runtime / f"legal-upload-{slot_id}.result.json"
    byte_count = initial_assets[0][2]
    if not 0 < byte_count <= MAX_UPLOAD_BYTES or initial_assets[1][2] <= 0:
        raise UploadRefused("asset_size_out_of_bounds")
    plan["byte_count"] = byte_count

    def verify_runtime():
        if not os.path.samestat(runtime_info, _dispatch_runtime(kit_root, runtime)):
            raise UploadRefused("dispatch_runtime_changed")

    def check_current() -> datetime:
        verify_runtime()
        if read_schedule()[1] != schedule_sha:
            raise UploadRefused("dispatch_schedule_changed")
        try:
            if tuple(_file_stamp(path.lstat()) for path in assets) != initial_assets:
                raise ValueError("asset changed")
        except (OSError, ValueError):
            raise UploadRefused("dispatch_assets_changed") from None
        check_owner_halts(kit_root, runtime)
        engine_guard()
        now = _now()
        if deadline is None or effective is None or now >= deadline:
            raise UploadRefused("dispatch_consent_expired_or_unverified")
        if now < effective:
            raise UploadRefused("dispatch_consent_not_yet_effective")
        return now

    observed = check_current()
    _check_dispatch_history(runtime, identity, authorization_id, max_uploads)
    try:
        binding = verifier.CrossDispatchBinding(vault_path, runtime)
        binding.require_available("kit", slot_id, observed, authorization_id, max_uploads)
    except verifier.CrossDispatchHold as exc:
        raise UploadRefused(str(exc)) from None
    session = load_vault_session(vault_path, hook)
    try:
        access_token = exchange_refresh_token(session, hook)
    finally:
        del session
    try:
        _verify_oauth_channel(access_token, expected_channel_id, verifier)
        # Nothing on disk is reserved for account/readback, expired consent, or PAUSE refusals.
        check_current()
        with binding.lock() as (verify_lock, append_witness):
            binding.require_available("kit", slot_id, check_current(), authorization_id, max_uploads)
            _check_dispatch_history(runtime, identity, authorization_id, max_uploads)
            claimed_at = check_current()
            verify_lock()
            try:
                intent_sha = _write_record(intent, {**identity, "claimed_at_utc": _stamp(claimed_at)})
            except (OSError, ValueError):
                raise UploadRefused("dispatch_reservation_unverified_or_busy") from None
            # Flushing may have crossed a stop or expiry. Leave the intent in place.
            check_current()
            binding.require_unpaused()
            verify_lock()
            if check_current() < claimed_at:
                raise UploadRefused("dispatch_clock_rewound_after_claim")
            append_witness("kit", slot_id, intent_sha)
        try:
            # A stop may arrive while the shared lock is released. Keep the
            # intent and witness, but don't start a provider session then.
            binding.require_witness("kit", slot_id, intent_sha)
            binding.require_unpaused()
            if check_current() < claimed_at:
                raise UploadRefused("dispatch_clock_rewound_after_claim")
            location = start_resumable_session(access_token, plan)
            binding.require_witness("kit", slot_id, intent_sha)
            binding.require_unpaused()
            if check_current() < claimed_at:
                raise UploadRefused("dispatch_clock_rewound_after_claim")
            uploaded = stream_video(location, asset_path, access_token)
        except (UploadRefused, HTTPException, OSError, ValueError):
            raise DispatchUnverified("dispatch_provider_reconciliation_required") from None
        video_id = uploaded.get("video_id") if isinstance(uploaded, dict) else None
        status = uploaded.get("status") if isinstance(uploaded, dict) else None
        if not _valid_id(_VIDEO_ID, video_id) or not isinstance(status, dict) or status.get("privacyStatus") != "private":
            raise DispatchUnverified("dispatch_provider_response_unverified")

        uploaded_at = _now()
        try:
            verify_runtime()
            saved_intent = _read_state(intent)
            if (saved_intent is None or hashlib.sha256(saved_intent).hexdigest() != intent_sha
                    or uploaded_at < claimed_at):
                raise ValueError("intent binding unavailable")
            _write_record(completion, {"schema": RESULT_SCHEMA, "video_id": video_id,
                                       "intent_sha256": intent_sha, "uploaded_utc": _stamp(uploaded_at)})
            verify_runtime()
        except (UploadRefused, OSError, ValueError):
            raise DispatchUnverified("dispatch_result_unverified") from None

        # Video completion is already recorded; a thumbnail failure cannot make a new upload safe.
        try:
            binding.require_witness("kit", slot_id, intent_sha)
            binding.require_unpaused()
            check_current()
            thumb_ok = set_thumbnail(video_id, thumbnail_path, access_token)
        except (UploadRefused, HTTPException, OSError, ValueError):
            thumb_ok = False
    except verifier.CrossDispatchHold as exc:
        raise UploadRefused(str(exc)) from None
    finally:
        del access_token

    return {
        "schema": SCHEMA,
        "ok": True,
        "provider_account_binding_verified": True,
        "slot_id": slot_id,
        "authorization_id": authorization_id,
        "consent_expires_at_utc": consent_expires_at,
        "video_id": video_id,
        "video_url": "https://youtu.be/" + video_id,
        "privacy": "private",
        "privacy_status_reported": "private",
        "thumbnail_set": bool(thumb_ok),
        "uploaded_utc": uploaded_at.replace(microsecond=0).isoformat(),
        "expected_video_sha256_prefix": asset_sha[:12],
        "expected_thumbnail_sha256_prefix": thumb_sha[:12],
        "delete_executed": False,
        "wipe_executed": False,
        "secrets_written_to_disk": False,
        "secrets_printed": False,
        "truth": "Provider reported one private video; its ID was recorded. Thumbnail status is separate.",
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="E4(d) Phase-2 legal uploader (Owner terminal only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Existing kit runtime (no alternate history folder)")
    ap.add_argument("--slot", required=True, help="CH1 slot id (e.g. S01_A)")
    ap.add_argument("--consent", required=True, help="Owner consent JSON (outside the kit)")
    ap.add_argument("--owner-pubkey", default=None, help="Optional legacy public-key copy; cannot select the trusted key")
    ap.add_argument("--consent-signature", required=True, help="Detached signature over the consent bytes")
    ap.add_argument("--asset", required=True, help="Video file to upload (hash-bound)")
    ap.add_argument("--thumbnail", required=True, help="Thumbnail file (hash-bound)")
    ap.add_argument("--schedule", default=None, help="Launch schedule JSON (default: kit app config)")
    ap.add_argument("--vault", required=True, help="Private vault directory (outside the kit)")
    ap.add_argument("--out", default=None, help="Status path; must equal <runtime>/legal-uploader-result.json")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / RESULT_NAME)
    schedule_path = (
        Path(clean_path_arg(args.schedule)).expanduser() if args.schedule
        else kit_root / "app" / "config" / "ch1-youtube-launch-schedule.json"
    )

    def _req(raw: object) -> Path:
        return Path(clean_path_arg(raw)).expanduser()

    try:
        runtime_info = _dispatch_runtime(kit_root, runtime)
        if out.absolute() != (runtime / RESULT_NAME).absolute():
            raise UploadRefused("dispatch_summary_path_unverified")
        try:
            _file_stamp(out.lstat())
        except FileNotFoundError:
            pass
        result = execute_upload(
            kit_root, runtime,
            slot_id=str(args.slot),
            consent_path=_req(args.consent),
            owner_pubkey_path=_req(args.owner_pubkey) if args.owner_pubkey is not None else None,
            consent_signature_path=_req(args.consent_signature),
            asset_path=_req(args.asset),
            thumbnail_path=_req(args.thumbnail),
            schedule_path=schedule_path,
            vault_path=_req(args.vault),
        )
    except DispatchUnverified as exc:
        print(f"LEGAL_UPLOAD_RECONCILIATION_REQUIRED reason={exc} outcome=unverified", flush=True)
        return 4
    except UploadRefused as exc:
        print(f"LEGAL_UPLOAD_REFUSED reason={exc} executed=False", flush=True)
        return 3
    except (OSError, ValueError) as exc:
        print(f"LEGAL_UPLOAD_IO_ERROR err={type(exc).__name__}", flush=True)
        return 1

    try:
        if not os.path.samestat(runtime_info, _dispatch_runtime(kit_root, runtime)):
            raise UploadRefused("dispatch_runtime_changed")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=runtime,
                                         prefix=".legal-uploader-result.", suffix=".tmp", delete=False) as summary:
            json.dump(result, summary, indent=2, sort_keys=True)
            summary.write("\n")
        if not os.path.samestat(runtime_info, _dispatch_runtime(kit_root, runtime)):
            raise UploadRefused("dispatch_runtime_changed")
        os.replace(summary.name, out)
    except (UploadRefused, OSError, ValueError) as exc:
        # The write-once receipt already exists; this mutable summary is not permission to retry.
        print(f"LEGAL_UPLOAD_SUMMARY_WRITE_FAILED video_id={result['video_id']} "
              f"err={type(exc).__name__} dispatch_result=recorded", flush=True)
        return 1

    print(f"LEGAL_UPLOAD_OK video_id={result['video_id']} slot={args.slot} privacy=private "
          f"thumbnail_set={result['thumbnail_set']} path={_diag_path(out)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
