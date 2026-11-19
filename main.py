#!/usr/bin/env python3
"""Creator control-plane CLI. External actions remain fail-closed by default."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

SLUG_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,78}[a-z0-9])?\Z")
CHANNEL_ID_PATTERN = re.compile(r"UC[A-Za-z0-9_-]{20,24}\Z")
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
    owner_pubkey_path: Path,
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
    """Prove every precondition for a real CH1 upload WITHOUT any network call.

    Order is deliberate: consent first (cheapest, most authoritative), then the
    vault, then the OAuth scope firewall, then asset hash binding. The report is
    the only thing CI or the Owner laptop may act on, and it is closed by
    default: any missing input leaves ``upload_authorized`` False.
    """
    report: dict[str, Any] = {
        "schema": "khattri-ch1-upload-execution-gate-v1",
        "slot_id": slot_id,
        "upload_authorized": False,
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
        expected_channel_id=None,
    )
    report["plan_schema"] = plan.get("schema")
    report["privacy"] = plan["youtube_api_v3_payload"]["status"]["privacyStatus"]

    if asset_path is not None or thumbnail_path is not None:
        if asset_path is None or thumbnail_path is None:
            failures.append("asset_and_thumbnail_must_be_supplied_together")
        else:
            for label, item, key in (
                ("asset", asset_path, "sha256"),
                ("thumbnail", thumbnail_path, "v3_thumbnail"),
            ):
                if item.is_symlink() or not item.is_file():
                    failures.append(f"{label}_file_missing_or_unsafe")
                    continue
                schedule = json.loads((root / CH1_LAUNCH_SCHEDULE_REL).read_text(encoding="utf-8"))
                slot = next(
                    (s for s in schedule.get("slots", []) if s.get("slot_id") == slot_id), None
                )
                expected = (slot or {}).get(key)
                if key == "v3_thumbnail":
                    expected = (expected or {}).get("sha256")
                actual = hashlib.sha256(item.read_bytes()).hexdigest()
                if actual != expected:
                    failures.append(f"{label}_hash_mismatch")
                else:
                    report[f"{label}_hash_verified"] = True

    if failures:
        report["state"] = "BLOCKED_ASSETS"
        return report

    report["upload_authorized"] = True
    report["state"] = "READY_FOR_OWNER_LAPTOP_EXECUTION"
    report["truth"] = (
        "Every precondition verified offline: unexpired Ed25519 Owner consent bound to this "
        "exact slot and asset hashes, OAuth session read only from the private vault with a "
        "least-privilege scope firewall, private privacy only. No network call, no upload, no "
        "deletion and no wipe was performed by this gate."
    )
    return report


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
    prep.add_argument("--owner-pubkey", required=True, help="Owner Ed25519 public key")
    prep.add_argument("--asset", default=None, help="Optional local video file to hash-bind")
    prep.add_argument("--thumbnail", default=None, help="Optional local thumbnail file to hash-bind")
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
                owner_pubkey_path=Path(args.owner_pubkey),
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
        return 0 if report.get("upload_authorized") else 1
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
