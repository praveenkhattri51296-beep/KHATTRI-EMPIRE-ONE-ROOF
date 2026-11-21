"""Khattri YouTube legal-uploader hook — FILE 04 Section E4(d), Phase 1.

Local, offline, consent-first pre-flight for exactly one CH1 slot. It proves
every precondition for a real ``videos.insert`` WITHOUT any network call, in
the same order as the repo authority (``main.py::build_upload_execution_gate``
+ ``scripts/ch1_launch_schedule_gate.py::verify_publish_consent``):

    1. Owner consent proof (3 paths, outside this kit, size-bounded)
    2. Ed25519 signature over the consent bytes (OpenSSL ``pkeyutl -verify``)
    3. Consent claims (exact key set, prohibitions, window, slot scope,
       channel binding, per-slot hashes vs the locked schedule)
    4. Private-vault OAuth session (presence-only probe; secret values are
       never stored, printed, or returned)
    5. Least-privilege OAuth scope firewall (upload + readonly ONLY)
    6. Asset + thumbnail hash binding (when files are supplied)
    7. Legal plan invariants (privacy forced private, no delete/wipe/update)

Phase 1 is DRY-RUN ONLY: ``--execute`` exists so callers learn the refusal
shape, but it always refuses with ``phase_1_dry_run_only``. This hook NEVER
executes — the only execution path is the separate Phase-2 module
``legal_uploader_executor.py`` (Owner terminal only, still unproven until a
real run succeeds; ``uploads_performed`` stays 0).

All pinned values (key set, regexes, size limits, scopes) are copied from GitHub
main ``116e582``; the hook re-states them instead of importing the repo, because
this kit never imports outside itself. A drift between these pins and main is a
bug: re-pin on every kit build.

Exit codes: 0 READY (nothing executed), 3 BLOCKED_* (nothing executed),
1 usage or IO error. ``--execute`` always exits 3.

Usage (Owner laptop, consent + vault live OUTSIDE this kit folder):
    python -I -B app/scripts/legal_uploader_hook.py --slot S01_A --vault <vault-dir> ^
        --consent <consent.json> --owner-pubkey <owner-ed25519.pem> ^
        --consent-signature <consent.sig> --asset <video.mp4> --thumbnail <thumb.jpg>
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_LEGAL_UPLOADER_HOOK_V1"
PHASE = "PHASE_1_DRY_RUN_ONLY"
ALGORITHM = "ED25519"

# Pinned from main 116e582 (scripts/ch1_launch_schedule_gate.py). Re-pin on build.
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
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
MAX_CONSENT_BYTES = 64 * 1024
MAX_OWNER_PUBKEY_BYTES = 8 * 1024
MAX_OWNER_SIGNATURE_BYTES = 1 * 1024
MAX_VAULT_SESSION_BYTES = 64 * 1024
MAX_SCHEDULE_BYTES = 512 * 1024
MAX_UPLOAD_BYTES = 128 * 1024 * 1024 * 1024

# Pinned from main 116e582 (main.py). Least privilege: upload + readonly ONLY.
YT_ALLOWED_SCOPES = frozenset({
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
})
YT_FORBIDDEN_EXACT_SCOPES = frozenset({
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtubepartner",
})
YT_FORBIDDEN_SCOPE_SUBSTRINGS = (
    "gmail", "mail.google.com", "drive", "cloud-platform", "userinfo",
    "contacts", "photos", "calendar", "force-ssl", "youtubepartner",
)
OAUTH_TOKEN_FILENAME = "ch1-youtube-oauth.json"
VAULT_SYNCED_MARKERS = (
    "google drive", "googledrive", "dropbox", "onedrive",
    "icloud", "box sync",
)

REPORT_NAME = "legal-uploader-hook.json"


def clean_path_arg(raw: object) -> str:
    text = str(raw or "").strip().strip("\"'")
    return text


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _outside_kit(path: Path, kit_root: Path) -> bool:
    try:
        path.resolve().relative_to(kit_root.resolve())
        return False
    except (OSError, ValueError):
        return True


def _openssl_ed25519_verify(pubkey: Path, message: Path, signature: Path) -> tuple[bool, str]:
    binary = shutil.which("openssl")
    if not binary:
        return False, "openssl_binary_not_found"
    try:
        proc = subprocess.run(
            [binary, "pkeyutl", "-verify", "-pubin", "-inkey", str(pubkey),
             "-rawin", "-in", str(message), "-sigfile", str(signature)],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, "openssl_execution_failed"
    if proc.returncode != 0:
        return False, "ed25519_signature_mismatch"
    return True, ""


def _parse_utc(value: object) -> datetime | None:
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


def _audit_scopes(scopes: object) -> tuple[bool, list[str]]:
    if not isinstance(scopes, (list, tuple)) or not scopes:
        return False, ["oauth_scopes_empty"]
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
    if not cleaned:
        failures.append("oauth_scopes_empty")
    return (not failures), failures


def verify_consent(
    kit_root: Path,
    *,
    slot_id: str,
    consent_path: Path | None,
    owner_pubkey_path: Path | None,
    consent_signature_path: Path | None,
    schedule: dict,
    now: datetime | None = None,
) -> dict:
    """Mirror of the repo consent authority. Closed by default; authorized only
    when every condition below holds. Never touches the network."""
    report: dict = {
        "authorized": False,
        "state": "CONSENT_NOT_CONFIGURED",
        "owner_verified": False,
        "algorithm": ALGORITHM,
        "failures": [],
    }
    failures: list[str] = report["failures"]

    if consent_path is None and owner_pubkey_path is None and consent_signature_path is None:
        failures.append("owner_consent_not_supplied")
        return report
    if not all(p is not None for p in (consent_path, owner_pubkey_path, consent_signature_path)):
        report["state"] = "CONSENT_PROOF_INCOMPLETE"
        failures.append("all_three_owner_proof_paths_required")
        return report
    assert consent_path is not None and owner_pubkey_path is not None
    assert consent_signature_path is not None

    # Proof material must be real files OUTSIDE this kit (Owner vault).
    for label, item, limit in (
        ("consent", consent_path, MAX_CONSENT_BYTES),
        ("pubkey", owner_pubkey_path, MAX_OWNER_PUBKEY_BYTES),
        ("signature", consent_signature_path, MAX_OWNER_SIGNATURE_BYTES),
    ):
        if not _outside_kit(item, kit_root):
            failures.append(f"owner_proof_{label}_inside_kit")
        elif item.is_symlink() or not item.is_file():
            failures.append(f"missing_or_unsafe_{label}")
        elif not 0 < item.stat().st_size <= limit:
            failures.append(f"invalid_size_{label}")
    if failures:
        report["state"] = "CONSENT_PROOF_PATH_REJECTED"
        return report

    ok, reason = _openssl_ed25519_verify(owner_pubkey_path, consent_path, consent_signature_path)
    if not ok:
        report["state"] = "CONSENT_SIGNATURE_INVALID"
        failures.append(reason)
        return report
    report["owner_verified"] = True

    try:
        document = json.loads(consent_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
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

    slot_ids = document.get("slot_ids")
    if not isinstance(slot_ids, list) or not slot_ids or not all(isinstance(s, str) for s in slot_ids):
        failures.append("consent_slot_scope_invalid")
        slot_ids = []
    if slot_id not in slot_ids:
        failures.append("consent_slot_not_authorized")

    max_uploads = document.get("max_uploads")
    if type(max_uploads) is not int or not 1 <= max_uploads <= 100:
        failures.append("consent_max_uploads_invalid")

    channel_id = document.get("channel_id")
    if not isinstance(channel_id, str) or not CONSENT_CHANNEL_ID_RE.fullmatch(channel_id):
        failures.append("consent_channel_id_missing_or_malformed")

    slots = {s.get("slot_id"): s for s in schedule.get("slots", []) if isinstance(s, dict)}
    slot_doc = slots.get(slot_id)
    if slot_doc is None:
        failures.append("consent_slot_unknown")

    per_slot = document.get("per_slot_sha256")
    per_thumb = document.get("per_slot_thumbnail_sha256")
    if not isinstance(per_slot, dict) or not isinstance(per_thumb, dict):
        failures.append("consent_hash_map_invalid")
    else:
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

    if failures:
        report["state"] = "CONSENT_BLOCKED"
        return report

    report["authorized"] = True
    report["state"] = "CONSENT_VERIFIED_DRY_RUN"
    report["authorization_id"] = document.get("authorization_id")
    report["expires_at_utc"] = document.get("expires_at_utc")
    report["channel_id"] = document.get("channel_id")
    return report


def probe_vault(vault_path: Path | None, kit_root: Path) -> dict:
    """Presence-only OAuth session probe. Reports booleans; secret values are
    checked in memory and never stored, printed, or returned."""
    probe: dict = {
        "verified": False,
        "state": "VAULT_NOT_SUPPLIED",
        "session_present": False,
        "client_id_present": False,
        "refresh_token_present": False,
        "scopes_ok": False,
        "secret_material_exposed": False,
        "failures": [],
    }
    failures: list[str] = probe["failures"]
    if vault_path is None:
        failures.append("vault_path_not_supplied")
        return probe
    try:
        resolved = vault_path.expanduser().resolve()
    except OSError:
        probe["state"] = "VAULT_UNRESOLVABLE"
        failures.append("vault_path_unresolvable")
        return probe
    if vault_path.is_symlink():
        probe["state"] = "VAULT_REJECTED"
        failures.append("vault_must_not_be_symlink")
        return probe
    if not _outside_kit(vault_path, kit_root):
        probe["state"] = "VAULT_REJECTED"
        failures.append("vault_inside_kit_rejected")
        return probe
    folded = str(resolved).casefold()
    for marker in VAULT_SYNCED_MARKERS:
        if marker in folded:
            probe["state"] = "VAULT_REJECTED"
            failures.append(f"vault_inside_synced_folder_rejected:{marker}")
            return probe
    token_path = resolved / OAUTH_TOKEN_FILENAME
    if token_path.is_symlink() or not token_path.is_file():
        probe["state"] = "BLOCKED_OAUTH_VAULT"
        failures.append("oauth_session_missing_in_private_vault")
        return probe
    try:
        size = token_path.stat().st_size
    except OSError:
        probe["state"] = "BLOCKED_OAUTH_VAULT"
        failures.append("oauth_session_unreadable_or_invalid_json")
        return probe
    if not 0 < size <= MAX_VAULT_SESSION_BYTES:
        probe["state"] = "BLOCKED_OAUTH_VAULT"
        failures.append("oauth_session_size_invalid")
        return probe
    try:
        session = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        probe["state"] = "BLOCKED_OAUTH_VAULT"
        failures.append("oauth_session_unreadable_or_invalid_json")
        return probe
    if not isinstance(session, dict):
        probe["state"] = "BLOCKED_OAUTH_VAULT"
        failures.append("oauth_session_not_object")
        return probe
    probe["session_present"] = True
    for key, flag in (("client_id", "client_id_present"),
                      ("client_secret", None),
                      ("refresh_token", "refresh_token_present")):
        value = session.get(key)
        present = isinstance(value, str) and bool(value.strip())
        if flag is not None:
            probe[flag] = present
        if not present:
            failures.append(f"oauth_session_missing_{key}")
    scope = session.get("scope")
    scopes = scope.split() if isinstance(scope, str) else list(scope or [])
    scopes_ok, scope_failures = _audit_scopes(scopes)
    probe["scopes_ok"] = scopes_ok
    failures.extend(scope_failures)
    del session
    if failures:
        probe["state"] = "BLOCKED_OAUTH_VAULT"
        return probe
    probe["verified"] = True
    probe["state"] = "VAULT_VERIFIED"
    return probe


def build_hook_report(
    kit_root: Path,
    *,
    slot_id: str,
    consent_path: Path | None,
    owner_pubkey_path: Path | None,
    consent_signature_path: Path | None,
    asset_path: Path | None,
    thumbnail_path: Path | None,
    schedule_path: Path,
    vault_path: Path | None,
) -> dict:
    """Prove every E4(d) precondition offline. Closed by default."""
    report: dict = {
        "schema": SCHEMA,
        "phase": PHASE,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "slot_id": slot_id,
        "upload_authorized": False,
        "upload_executed": False,
        "network_call_executed": False,
        "delete_capable": False,
        "wipe_capable": False,
        "public_publish_possible": False,
        "failures": [],
    }
    failures: list[str] = report["failures"]

    # Locked schedule first (consent binds against it).
    try:
        if schedule_path.is_symlink() or not schedule_path.is_file():
            raise OSError("missing")
        if schedule_path.stat().st_size > MAX_SCHEDULE_BYTES:
            raise ValueError("oversized")
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
        if not isinstance(schedule, dict):
            raise ValueError("not_object")
    except (OSError, ValueError):
        report["state"] = "BLOCKED_SCHEDULE"
        failures.append("ch1_launch_schedule_unreadable")
        return report

    consent = verify_consent(
        kit_root, slot_id=slot_id, consent_path=consent_path,
        owner_pubkey_path=owner_pubkey_path,
        consent_signature_path=consent_signature_path, schedule=schedule,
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
    report["authorization_id"] = consent.get("authorization_id")
    report["expires_at_utc"] = consent.get("expires_at_utc")

    vault = probe_vault(vault_path, kit_root)
    report["vault"] = vault
    if not vault.get("verified"):
        failures.extend(vault.get("failures") or ["oauth_vault_not_verified"])
        report["state"] = "BLOCKED_OAUTH_VAULT"
        return report

    slot_doc = next(
        (s for s in schedule.get("slots", []) if isinstance(s, dict) and s.get("slot_id") == slot_id),
        None,
    )
    # Legal plan invariants: privacy is FORCED private (never read from consent),
    # no delete/wipe/update path exists, channel is the consent-bound UC id.
    report["legal_plan"] = {
        "privacy_status": "private",
        "parts": ["snippet", "status", "contentDetails"],
        "channel_id": consent.get("channel_id"),
        "title": (slot_doc or {}).get("primary_title"),
        "language": (slot_doc or {}).get("language"),
        "delete_path_present": False,
        "wipe_path_present": False,
        "update_path_present": False,
    }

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
                try:
                    byte_count = item.stat().st_size
                except OSError:
                    failures.append(f"{label}_file_missing_or_unsafe")
                    continue
                if label == "asset" and not 0 < byte_count <= MAX_UPLOAD_BYTES:
                    failures.append("asset_size_out_of_bounds")
                    continue
                if byte_count <= 0:
                    failures.append(f"{label}_file_empty")
                    continue
                expected = (slot_doc or {}).get(key)
                if key == "v3_thumbnail":
                    expected = (expected or {}).get("sha256")
                if _sha256_file(item) != expected:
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
        "exact slot and asset hashes, private-vault OAuth session with a least-privilege scope "
        "firewall, private privacy only. Phase 1 executes nothing: no network call, no upload, "
        "no deletion and no wipe was performed by this hook."
    )
    return report


def _write_report(out: Path, report: dict) -> str | None:
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        return f"{type(exc).__name__}"
    return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="E4(d) legal-uploader hook (Phase 1: dry-run only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder for the report")
    ap.add_argument("--slot", required=True, help="CH1 slot id (e.g. S01_A)")
    ap.add_argument("--consent", default=None, help="Owner consent JSON (outside the kit)")
    ap.add_argument("--owner-pubkey", default=None, help="Owner Ed25519 public key PEM (outside the kit)")
    ap.add_argument("--consent-signature", default=None, help="Detached signature over the consent bytes")
    ap.add_argument("--asset", default=None, help="Video file to hash-bind")
    ap.add_argument("--thumbnail", default=None, help="Thumbnail file to hash-bind")
    ap.add_argument("--schedule", default=None, help="Launch schedule JSON (default: kit app config)")
    ap.add_argument("--vault", default=None, help="Private vault directory (outside the kit)")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/legal-uploader-hook.json)")
    ap.add_argument("--execute", action="store_true",
                    help="Phase 1: always refused with phase_1_dry_run_only")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)
    schedule_path = (
        Path(clean_path_arg(args.schedule)).expanduser() if args.schedule
        else kit_root / "app" / "config" / "ch1-youtube-launch-schedule.json"
    )

    def _opt(raw: object) -> Path | None:
        text = clean_path_arg(raw)
        return Path(text).expanduser() if text else None

    report = build_hook_report(
        kit_root,
        slot_id=str(args.slot),
        consent_path=_opt(args.consent),
        owner_pubkey_path=_opt(args.owner_pubkey),
        consent_signature_path=_opt(args.consent_signature),
        asset_path=_opt(args.asset),
        thumbnail_path=_opt(args.thumbnail),
        schedule_path=schedule_path,
        vault_path=_opt(args.vault),
    )

    if args.execute:
        # Phase 1: the refusal is the feature. The report keeps its offline
        # verdict, but execution is unconditionally refused — no executor ships.
        report["upload_executed"] = False
        report["execute_refused"] = "phase_1_dry_run_only"
        report["execute_note"] = (
            "Phase 1 dry-run only: this hook proves preconditions but never executes. "
            "E4(d) execution stays unproven until a reviewed Phase 2 executor ships."
        )

    err = _write_report(out, report)
    if err is not None:
        print(f"LEGAL_HOOK_REPORT_WRITE_FAILED err={err}", flush=True)
        return 1

    state = report.get("state")
    auth = bool(report.get("upload_authorized"))
    print(f"LEGAL_HOOK state={state} slot={args.slot} authorized={auth} "
          f"executed=False network_calls=0 path={_diag_path(out)}", flush=True)
    if args.execute:
        print("LEGAL_HOOK_EXECUTE_REFUSED reason=phase_1_dry_run_only", flush=True)
        return 3
    return 0 if auth else 3


if __name__ == "__main__":
    raise SystemExit(main())
