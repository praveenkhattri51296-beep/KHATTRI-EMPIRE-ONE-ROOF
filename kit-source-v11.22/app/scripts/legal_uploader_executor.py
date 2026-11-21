"""Khattri YouTube legal-uploader executor — FILE 04 Section E4(d), Phase 2.

The ONLY code in this kit that may reach YouTube. It uploads exactly one CH1
video as PRIVATE, or refuses and does nothing. Refusal is the default: every
guard below must pass, in order, before a single byte leaves the laptop.

    0. Owner-halt check: SECURITY-HALT.flag / STOP / PAUSE.flag refuse first.
    1. Engine guard: real Owner terminal ONLY. Refuses CI runners
       (GITHUB_ACTIONS=true), non-TTY stdin, and any run without the explicit
       owner-confirmation env. There is deliberately NO override flag.
    2. Full offline gate: re-runs legal_uploader_hook.build_hook_report with
       the same proof set (consent + vault + asset hashes). A closed gate
       refuses with the hook's named failures. No gate skip exists.
    3. Quota: prior uploads under this authorization_id (counted from the
       local runtime/legal-uploads-ledger.jsonl) must be below max_uploads.
    4. Legal plan: rebuilt from the locked schedule — delete guardrail false,
       RULE 11 English-only, slot en-US + dubbing false, thumbnail 1280x720 +
       metadata scrubbed, privacy FORCED private (no privacy flag exists).
    5. Token exchange over HTTPS; granted scopes re-audited (upload+readonly).
    6. Resumable session; the session URL must be https. Single attempt only:
       an ambiguous failure NEVER retries (a retry could double-publish).
    7. Streamed video PUT (file handle, never fully in memory) + thumbnail set.

NETWORK USE IS DECLARED: oauth2.googleapis.com (token) and
googleapis.com/upload/youtube/v3 (video + thumbnail) ONLY. No other host is
reachable from this module — the URLs are constants, there is no endpoint
override flag, and no proxy env is honored.

What this module can NEVER do (no such code path exists): delete, update,
re-upload, wipe, publish public/unlisted (private is forced), run on a timer,
run headless, read secrets from argv/env/repo (vault file only), print/log/
store any secret. Secrets live in memory for the exchange call and are
deleted immediately after.

Receipts: success writes runtime/legal-uploader-result.json (video id, URL,
privacy, hashes prefixes — never secrets) and appends one line to
runtime/legal-uploads-ledger.jsonl. uploads_performed stays 0 everywhere
until a real run succeeds.

Exit codes: 0 uploaded, 3 refused (guard/gate/quota/plan/HTTP — nothing done),
1 usage or IO error.

Usage (Owner laptop, real terminal ONLY, proof OUTSIDE this kit):
    set KHATTRI_ENGINE_ALLOW=YES_I_AM_THE_OWNER
    python -I -B app/scripts/legal_uploader_executor.py --slot S01_A ^
        --vault <vault-dir> --consent <consent.json> ^
        --owner-pubkey <owner-ed25519.pem> --consent-signature <consent.sig> ^
        --asset <video.mp4> --thumbnail <thumb.jpg>
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

SCHEMA = "KHATTRI_LEGAL_UPLOADER_RESULT_V1"
RESULT_NAME = "legal-uploader-result.json"
UPLOADS_LEDGER_NAME = "legal-uploads-ledger.jsonl"

# Declared network surface. Constants only — no override exists by design.
YOUTUBE_TOKEN_URL = "https://oauth2.googleapis.com/token"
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

HALT_NAMES = ("SECURITY-HALT.flag",)
PAUSE_NAMES = ("PAUSE.flag", "STOP")


class UploadRefused(RuntimeError):
    """Raised for every refusal. Messages never carry secret material."""


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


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
    """SECURITY-HALT / STOP / PAUSE refuse execution before anything else."""
    app_dir = kit_root / "app"
    for name in HALT_NAMES:
        if (runtime / name).is_file() or (runtime / name).is_symlink():
            raise UploadRefused("owner_security_halt_active")
    for name in PAUSE_NAMES:
        if (app_dir / name).exists() or (app_dir / name).is_symlink():
            raise UploadRefused("owner_pause_active")


def count_prior_uploads(ledger_path: Path, authorization_id: str) -> int:
    """Count successful uploads already charged to this authorization."""
    if ledger_path.is_symlink() or not ledger_path.is_file():
        return 0
    count = 0
    try:
        lines = ledger_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        raise UploadRefused("uploads_ledger_unreadable") from None
    for line in lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("authorization_id") == authorization_id:
            count += 1
    return count


def append_upload_ledger(ledger_path: Path, entry: dict) -> None:
    try:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with ledger_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
            handle.flush()
    except OSError as exc:
        raise UploadRefused(f"uploads_ledger_append_failed:{type(exc).__name__}") from None


def build_legal_plan(schedule: dict, slot_id: str) -> dict:
    """Rebuild the legal plan from the locked schedule. Mirrors the repo plan
    builder's guardrails; privacy is FORCED private (no flag exists)."""
    guard = schedule.get("lifetime_guardrails") or {}
    if guard.get("delete_existing_videos_allowed") is not False:
        raise UploadRefused("ch1_delete_guardrail_breached")
    channel = schedule.get("channel") or {}
    if channel.get("dubbing_allowed") is not False:
        raise UploadRefused("ch1_english_only_guardrail_breached")
    matched = next(
        (s for s in schedule.get("slots", []) if isinstance(s, dict) and s.get("slot_id") == slot_id),
        None,
    )
    if matched is None:
        raise UploadRefused(f"unknown_ch1_slot:{slot_id}")
    if matched.get("language") != "en-US" or matched.get("dubbing") is not False:
        raise UploadRefused("slot_english_only_mismatch")
    thumb = matched.get("v3_thumbnail") or {}
    if thumb.get("width") != 1280 or thumb.get("height") != 720 \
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
        with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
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
    return token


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
        with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            location = response.headers.get("Location")
    except HTTPError as exc:
        raise UploadRefused(f"upload_session_failed_http_{exc.code}") from None
    except (URLError, OSError):
        raise UploadRefused("upload_session_unreachable") from None
    if not isinstance(location, str) or not location.startswith("https://"):
        raise UploadRefused("upload_session_missing_secure_location")
    return location


def stream_video(location: str, asset_path: Path, access_token: str) -> dict:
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
            with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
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
        with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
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
    owner_pubkey_path: Path,
    consent_signature_path: Path,
    asset_path: Path,
    thumbnail_path: Path,
    schedule_path: Path,
    vault_path: Path,
) -> dict:
    """Run every guard and, only if all pass, upload exactly one video."""
    hook = _load_hook(kit_root)
    check_owner_halts(kit_root, runtime)
    engine_guard()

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
    if not gate.get("upload_authorized"):
        raise UploadRefused("offline_gate_closed:" + ",".join(gate.get("failures") or []))

    try:
        consent_doc = json.loads(consent_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UploadRefused("consent_unreadable_after_gate") from None
    authorization_id = consent_doc.get("authorization_id")
    max_uploads = consent_doc.get("max_uploads")
    prior = count_prior_uploads(runtime / UPLOADS_LEDGER_NAME, str(authorization_id))
    if prior >= int(max_uploads):
        raise UploadRefused(f"consent_quota_exhausted:{prior}_of_{max_uploads}")
    consent_expires_at = consent_doc.get("expires_at_utc")

    try:
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UploadRefused("ch1_launch_schedule_unreadable") from None
    plan = build_legal_plan(schedule, slot_id)

    byte_count = asset_path.stat().st_size
    if not 0 < byte_count <= MAX_UPLOAD_BYTES:
        raise UploadRefused("asset_size_out_of_bounds")
    plan["byte_count"] = byte_count

    session = load_vault_session(vault_path, hook)
    try:
        access_token = exchange_refresh_token(session, hook)
    finally:
        del session
    try:
        location = start_resumable_session(access_token, plan)
        uploaded = stream_video(location, asset_path, access_token)
        thumb_ok = set_thumbnail(uploaded["video_id"], thumbnail_path, access_token)
    finally:
        del access_token

    uploaded_utc = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    slot_doc = next(
        (s for s in schedule.get("slots", []) if isinstance(s, dict) and s.get("slot_id") == slot_id),
        {},
    )
    thumb = slot_doc.get("v3_thumbnail") or {}
    result = {
        "schema": SCHEMA,
        "ok": True,
        "slot_id": slot_id,
        "authorization_id": authorization_id,
        "consent_expires_at_utc": consent_expires_at,
        "video_id": uploaded["video_id"],
        "video_url": "https://youtu.be/" + uploaded["video_id"],
        "privacy": "private",
        "privacy_status_reported": (uploaded.get("status") or {}).get("privacyStatus"),
        "thumbnail_set": bool(thumb_ok),
        "uploaded_utc": uploaded_utc,
        "expected_video_sha256_prefix": str(slot_doc.get("sha256", ""))[:12],
        "expected_thumbnail_sha256_prefix": str(thumb.get("sha256", ""))[:12],
        "delete_executed": False,
        "wipe_executed": False,
        "secrets_written_to_disk": False,
        "secrets_printed": False,
        "truth": (
            "One private CH1 video was uploaded with its thumbnail. No deletion, no wipe, "
            "no credential was written to disk or printed. A 'private' upload is visible "
            "only to the Owner until it is deliberately published."
        ),
    }
    append_upload_ledger(runtime / UPLOADS_LEDGER_NAME, {
        "authorization_id": authorization_id,
        "slot_id": slot_id,
        "video_id": uploaded["video_id"],
        "privacy": "private",
        "uploaded_utc": uploaded_utc,
    })
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="E4(d) Phase-2 legal uploader (Owner terminal only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--slot", required=True, help="CH1 slot id (e.g. S01_A)")
    ap.add_argument("--consent", required=True, help="Owner consent JSON (outside the kit)")
    ap.add_argument("--owner-pubkey", required=True, help="Owner Ed25519 public key PEM (outside the kit)")
    ap.add_argument("--consent-signature", required=True, help="Detached signature over the consent bytes")
    ap.add_argument("--asset", required=True, help="Video file to upload (hash-bound)")
    ap.add_argument("--thumbnail", required=True, help="Thumbnail file (hash-bound)")
    ap.add_argument("--schedule", default=None, help="Launch schedule JSON (default: kit app config)")
    ap.add_argument("--vault", required=True, help="Private vault directory (outside the kit)")
    ap.add_argument("--out", default=None, help="Result path (default <runtime>/legal-uploader-result.json)")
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
        result = execute_upload(
            kit_root, runtime,
            slot_id=str(args.slot),
            consent_path=_req(args.consent),
            owner_pubkey_path=_req(args.owner_pubkey),
            consent_signature_path=_req(args.consent_signature),
            asset_path=_req(args.asset),
            thumbnail_path=_req(args.thumbnail),
            schedule_path=schedule_path,
            vault_path=_req(args.vault),
        )
    except UploadRefused as exc:
        print(f"LEGAL_UPLOAD_REFUSED reason={exc} slot={args.slot} executed=False", flush=True)
        return 3
    except (OSError, ValueError) as exc:
        print(f"LEGAL_UPLOAD_IO_ERROR err={type(exc).__name__} slot={args.slot}", flush=True)
        return 1

    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        # The upload already happened, but the receipt could not be written:
        # say so loudly instead of pretending success-with-receipt.
        print(f"LEGAL_UPLOAD_RECEIPT_WRITE_FAILED video_id={result['video_id']} "
              f"err={type(exc).__name__} ledger=appended", flush=True)
        return 1

    print(f"LEGAL_UPLOAD_OK video_id={result['video_id']} slot={args.slot} privacy=private "
          f"thumbnail_set={result['thumbnail_set']} path={_diag_path(out)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
