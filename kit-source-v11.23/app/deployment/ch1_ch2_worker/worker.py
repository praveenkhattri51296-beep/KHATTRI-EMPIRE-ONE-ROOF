#!/usr/bin/env python3
"""Air-gapped, publish-locked CH1 + CH2 24/7 background readiness worker.

This worker continuously checks the pipeline state of YouTube CH1
(Unfortunately Human) and YouTube CH2 (ToonBaaZi) without mixing their
configs/assets. It never publishes or mutates cloud accounts, but it is not
filesystem-read-only: depending on options it writes local runtime reports,
ledger/heartbeat/sidecar state, runs local Stage-1 report generators, and may
sweep explicitly configured disposable scratch files. YouTube publishing stays
locked off for every path this worker can reach. Per FILE 04 Section E4
(RULE 9/33) the upload gate derives CH1 publish authority per slot from
unexpired Ed25519-signed Owner consent; this worker does not verify consent
for publishing, never publishes, and reports its own stance as
publish_authorized=False.

Kit v11.15+: first boot on a new kit version refreshes the long-lived
sidecar consoles (SIDECAR-EPOCH.json) so swapped kit files take effect
without a manual 1-START relaunch; the epoch state rides in the heartbeat.

Exit codes:
  0 — completed requested cycle(s) cleanly (read-only checks passed)
  1 — fail-closed configuration/readiness error
  2 — cleanly stopped by kill switch (CONTROL_PLANE_STOP, STOP, or PAUSE.flag)
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any

_WORKER_SELF_PATH = Path(__file__).resolve()
# The builder ships the same bytes at both app/deployment/ch1_ch2_worker/worker.py
# and app/scripts/laptop_24x7_worker.py. The supervisor prefers the latter;
# both must resolve the same app root for local configs and autopilot imports.
_PACKAGED_ALIAS = tuple(part.casefold() for part in _WORKER_SELF_PATH.parts[-3:]) == (
    "app", "scripts", "laptop_24x7_worker.py",
)
_PACKAGED_WORKER = _PACKAGED_ALIAS or tuple(part.casefold() for part in _WORKER_SELF_PATH.parts[-4:]) == (
    "app", "deployment", "ch1_ch2_worker", "worker.py",
)
ROOT = _WORKER_SELF_PATH.parents[1 if _PACKAGED_ALIAS else 2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Source checkout: ROOT/app/scripts. Packaged laptop kit: ROOT is already the
# app directory, so the scripts live at ROOT/scripts. Resolve by the exact
# dependency file; isolated launches must not rely on PYTHONPATH.
_SCRIPT_DIR_CANDIDATES = (ROOT / "app" / "scripts", ROOT / "scripts")
_SCRIPT_DIR = next((p for p in _SCRIPT_DIR_CANDIDATES
                   if (p / "alert_hook.py").is_file()), None)
if _SCRIPT_DIR is None:
    raise ModuleNotFoundError("worker_local_scripts_unavailable")
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
from alert_hook import evaluate_alerts as _alert_evaluate_alerts
from ctr_doctor import build_plan as _ctr_build_plan

from autopilot.secret_vault import VaultError, locked_status as vault_locked_status

CH1_ASSETS_REL = Path("config/ch1-selected-assets.json")
CH1_CONTROL_REL = Path("config/ch1-control-contract.json")
CH1_LAUNCH_SCHEDULE_REL = Path("config/ch1-youtube-launch-schedule.json")
TRINETRA_CONTRACT_REL = Path("config/trinetra-sovereign-mesh-contract.json")
LAPTOP_BRIDGE_CONTRACT_REL = Path("config/laptop-owner-approval-bridge-contract.json")
LAPTOP_WIPE_CONTRACT_REL = Path("config/laptop-wipe-readiness-contract.json")
LAPTOP_KEY_FINDER_REL = Path("scripts/laptop_secret_candidates.py")
INTEGRATIONS_CONFIG_REL = Path("config/integrations.json")
ALERT_CONFIG_REL = Path("app/config/alert_config.json")
# Kit v11.27: Stage-1 feeder scripts (auto-populate queues, never upload).
CH2_PREP_REL = Path("app/scripts/ch2_prep.py")
IGFB_PREP_REL = Path("app/scripts/igfb_prep.py")
PILLAR_PACKAGE_REL = Path("app/scripts/pillar_package.py")
EXIF_SCRUBBER_REL = Path("app/scripts/exif_scrubber.py")
CTR_DOCTOR_REL = Path("app/scripts/ctr_doctor.py")
# Multi-drive pool detection roots (local + Drive).
POOL_DRIVE_LETTERS = ("D:", "E:", "F:", "G:", "H:", "I:", "J:", "K:", "L:", "M:", "N:", "O:", "P:", "Q:", "R:", "S:", "T:", "U:", "V:", "W:", "X:", "Y:", "Z:")
# RULE 12: the locked CH1 voice, exactly as the Owner specified it. These are
# contract values, not tunables: a render that disagrees with them is not a CH1
# master, so the engine refuses instead of "close enough".
RULE12_VOICE = {
    "model": "kokoro",
    "voice": "am_onyx",
    "speed": 0.90,
    "pitch_ratio": 0.98,
    "sample_rate_hz": 44100,
    "loudness_lufs": -14,
    "language": "en-US",
    "dubbing": False,
}
RULE12_REQUIRED_TOOLS = ("ffmpeg",)
MAX_BLIND_MANIFEST_BYTES = 262_144
MAX_LEDGER_HYGIENE_BYTES = 10 * 1024 * 1024
LEDGER_AUTO_ROTATE_BYTES = 5 * 1024 * 1024
DEAD_MAN_ADVISORY_WINDOW_HOURS = 72
MAX_CONSECUTIVE_HEAL_RETRIES = 5
MAX_HTTP_PATH_LEN = 128
# Kit v11.39: the phone PWA is served by this read-only health server, so a
# Tailscale/Wi-Fi client never depends on a second static server or a copied
# file on the phone. Assets stay small, local and secret-free.
PWA_SUBDIR = "pwa"
PWA_ASSET_NAMES = ("live-status.html", "manifest.json")
PWA_ASSET_LIMIT_BYTES = 262_144
# Match the shipped phone page's maximum snapshot age. This is not uptime.
PWA_REPORT_MAX_AGE_SECONDS = 15 * 60
_PWA_REPORT_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
PWA_ROUTES = frozenset({
    "/phone", "/live", "/live-status.html", "/manifest.json",
    "/live-readiness.json", "/apple-touch-icon.png", "/favicon.ico",
})
SINGLE_OWNER_LOYALTY_MODE = "EXCLUSIVE_SINGLE_OWNER_PARVEEN_KHATTRI"
AUTO_CLEAN_DISPOSABLE_SUFFIXES = frozenset({".tmp", ".temp", ".part", ".cache", ".pyc"})
AUTO_CLEAN_PROTECTED_SUFFIXES = frozenset({
    ".json",
    ".pem",
    ".key",
    ".sig",
    ".mp4",
    ".wav",
    ".mp3",
    ".png",
    ".jpg",
    ".jpeg",
    ".txt",
    ".md",
    ".zip",
    ".kdbx",
    ".cryptomator",
    ".env",
    ".py",
    ".ps1",
    ".cmd",
    ".jsonl",
})
AUTO_CLEAN_FORBIDDEN_PATH_TOKENS = frozenset({
    "trading",
    "finance",
    "khattrihere",
    "khattri here",
    "do not touch",
    "cryptomator",
    "my-vault-01",
    "personal_vault",
    "personal_encrypted_vault",
    "crypto_wallets",
    "token-security",
    "private-keep",
    "credentials",
    ".git",
    ".ssh",
    # RULE 36: the cleaner works in /tmp and scratch only. A path that names a
    # protected branch or a locked vault is refused even if it sits in /tmp, so a
    # scratch copy of a protected tree cannot be swept by accident.
    "refs/heads/main",
    "locked-vault",
    "protected",
    "archived-v10",
})
AUTO_CLEAN_FORBIDDEN_TARGET_NAMES = frozenset({
    "documents",
    "desktop",
    "downloads",
    "pictures",
    "videos",
    "music",
    "users",
    "windows",
    "system32",
    "program files",
    "program files (x86)",
    "etc",
    "usr",
    "var",
    "home",
})
BOOT_WORKER_SHA256 = hashlib.sha256(_WORKER_SELF_PATH.read_bytes()).hexdigest()
BLIND_FORBIDDEN_ZONES = (
    "trading",
    "finance",
    "khattri",
    "cryptomator",
    "my-vault-01",
    "personal_vault",
    "crypto_wallets",
    "vault",
    "token-security",
)
BLIND_FORBIDDEN_SECRET_MARKERS = (
    "BEGIN PRIVATE KEY",
    "BEGIN RSA PRIVATE KEY",
    "BEGIN EC PRIVATE KEY",
    "BEGIN OPENSSH PRIVATE KEY",
    "ghp_",
    "gho_",
    "AIza",
    "ya29.",
    "xoxb-",
    "client_secret",
    "refresh_token",
    "passphrase",
)
CH2_SELECTION_REL = Path("toonbaazi/production/episodes/tb-s01e01/active-selection.json")
CH2_INTAKE_REL = Path("toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json")
CH2_RIGHTS_REL = Path("toonbaazi/production/rights-clearance-contract.json")
CH2_RECEIPT_CONTRACT_REL = Path("toonbaazi/production/receipt-contract.json")
CH2_CREATIVE_AGENTS_REL = Path("toonbaazi/creative-agents.json")
AGENT_REGISTRY_REL = Path("config/agent-registry.json")
CH2_TEAM_ACCOUNTABILITY_REL = Path("toonbaazi/production/team-accountability-system.json")
CH2_REALITY_BOARD_REL = Path("toonbaazi/production/reality-check-board.json")
CH2_REF_LEDGER_REL = Path("toonbaazi/production/reference-intake-ledger.json")
CH2_VOICE_LOCK_REL = Path("toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json")
CH2_VOICE_EMOTION_REL = Path("toonbaazi/production/episodes/tb-s01e01/voice-emotion-direction.json")
RUNTIME_AGENTS_MODULE_REL = Path("autopilot/agents.py")
REQUIRED_DISSENTERS = frozenset({
    "red_team",
    "policy_rights",
    "originality_guard",
    "character_director",
    "final_editor",
})
REQUIRED_CHIEF_DIRECTOR_TRIAD = frozenset({
    "showrunner",
    "cinematic_director",
    "animation_director",
})
REQUIRED_VOICE_QC_SQUAD = frozenset({
    "voice_performance",
    "indian_authenticity_editor",
    "sound_director",
    "continuity_editor",
    "red_team",
})
REQUIRED_RUNTIME_GUARDIANS = frozenset({
    "integrity_agent",
    "rights_agent",
    "policy_agent",
})
ACTIVE_PILLARS = ("youtube_ch1", "youtube_ch2")

MIN_INTERVAL_SECONDS = 60
MAX_INTERVAL_SECONDS = 3600
MAX_OWNER_PROOF_BYTES = 65536
ALLOWED_HEALTH_HOSTS = frozenset({"127.0.0.1", "0.0.0.0"})
EXCLUDED_PILLARS = ("instagram", "facebook", "trading")
TPM_DEVICE_PATHS = (Path("/dev/tpmrm0"), Path("/dev/tpm0"))
FORBIDDEN_PLAINTEXT_SECRET_GLOBS = (
    "client_secret*.json",
    "token.json",
    "youtube_token*.json",
    "oauth_token*.json",
    "ch1_token.json",
    "ch2_token.json",
    "ch1_creds.json",
    "ch2_creds.json",
    "trading_keys.json",
    "trading_api*.json",
    "instagram_token*.json",
    "facebook_token*.json",
    "github_token.json",
)
FORBIDDEN_STAGING_SECRET_SUFFIXES = frozenset({".env", ".pem", ".key", ".p12", ".pfx", ".kdbx"})
PLAINTEXT_SCAN_SUBDIRS = (
    Path("."),
    Path("autopilot"),
    Path("autopilot/tokens"),
    Path("autopilot/secure_vault_store"),
    Path("config"),
    Path("credentials"),
    Path("deployment"),
    Path("scripts"),
    Path("toonbaazi"),
)
UNAUTHORIZED_ENV_HOOKS = (
    "YOUTUBE_WRITE_AUTHORIZED",
    "AUTO_PUBLISH",
    "AUTO_UPLOAD",
    "PUBLISH_AUTHORIZED",
    "YOUTUBE_DIRECT_PUSH",
    "BYPASS_OWNER_GATE",
    "ZERO_TOUCH_YOUTUBE_PUSH",
    "ALLOW_TRADING",
    "ENABLE_TRADING",
    "TRADING_LIVE",
    "ENABLE_INSTAGRAM_AUTO",
    "ENABLE_FACEBOOK_AUTO",
)
GENESIS_LEDGER_HASH = "0" * 64
VIP_ESCORT_CALLOUT = (
    "VIP VIP — Babu Ji Khattri Sahab ka VIP maal nikal raha hai, rasta do aur salute maaro!"
)
_LEDGER_LOCK = Lock()


class LedgerIntegrityError(RuntimeError):
    """Raised when an existing offline hash-chained audit ledger fails verification."""


def _ensure_outside_repo(path: Path, root: Path) -> Path:
    """Validate an external runtime path: no traversal, no symlink leaf, outside repo root."""
    candidate = Path(path).expanduser()
    if ".." in candidate.parts:
        raise ValueError("parent_traversal_not_permitted")
    absolute = candidate if candidate.is_absolute() else (Path.cwd() / candidate)
    if absolute.is_symlink():
        raise ValueError("symlink_runtime_path_rejected")
    root_resolved = root.resolve()
    resolved_target = absolute.resolve(strict=False)
    if resolved_target == root_resolved or root_resolved in resolved_target.parents:
        raise ValueError("runtime_path_must_be_outside_repo")
    parent_resolved = absolute.parent.resolve(strict=False)
    if parent_resolved == root_resolved or root_resolved in parent_resolved.parents:
        raise ValueError("runtime_path_must_be_outside_repo")
    return absolute


def _stream_sha256(path: Path) -> str:
    """Stream-hash a regular non-symlink file in 64 KiB chunks."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("unsafe_or_missing_regular_file")
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_secret_vault(vault_path: Path | None, root: Path = ROOT) -> dict[str, Any]:
    """Read-only native autopilot.secret_vault lock/permission probe (never decrypts secrets)."""
    if vault_path is None:
        return {
            "configured": False,
            "ok": True,
            "state": "NOT_CONFIGURED_OPTIONAL",
            "vault_present": False,
            "permissions_ok": False,
            "secret_values_exposed": False,
        }
    try:
        checked_path = _ensure_outside_repo(vault_path, root)
        exists, permissions_ok = vault_locked_status(checked_path)
        ok = bool(exists and permissions_ok)
        return {
            "configured": True,
            "ok": ok,
            "state": "VAULT_LOCKED_VERIFIED" if ok else "VAULT_PERMISSIONS_INVALID",
            "vault_present": bool(exists),
            "permissions_ok": bool(permissions_ok),
            "secret_values_exposed": False,
        }
    except (VaultError, ValueError, OSError) as exc:
        return {
            "configured": True,
            "ok": False,
            "state": "VAULT_INTEGRITY_FAILED",
            "vault_present": False,
            "permissions_ok": False,
            "secret_values_exposed": False,
            "reason": type(exc).__name__,
        }


def kill_switch_active(root: Path = ROOT) -> bool:
    """Return True whenever env or file kill-switches demand an immediate halt."""
    flag = os.environ.get("CONTROL_PLANE_STOP", "").strip().lower()
    if flag in ("1", "true", "yes", "stop"):
        return True
    for name in ("STOP", "PAUSE.flag"):
        if os.path.lexists(root / name):
            return True
    return False


# A watchdog cannot see why the worker exited with code 2: a Ctrl+C / closed console,
# an Owner kill switch and a genuine ledger tamper all share that exit code. A security
# halt therefore leaves a side-band marker next to the ledger so a wrapper can tell
# "pause everything, a human must look" apart from "the window was interrupted, restart".
# The marker carries a fixed reason token only - never a path, never an exception,
# never a secret. It is best-effort and never raises; the exit code contract is unchanged.
SECURITY_HALT_MARKER_NAME = "SECURITY-HALT.flag"
_SECURITY_HALT_REASONS = frozenset({
    "ledger_integrity_tamper_detected",
    "dead_man_switch_env_hook",
    # Kit v11.11+: written by app/scripts/integrity_guard.py when kit code
    # fails its pinned-hash check and no verified snapshot can repair it.
    "kit_integrity_tamper_unrecoverable",
})
# Reasons this worker wrote itself in a previous life: safe to clear at boot
# because the first cycle re-detects a still-present tamper immediately.
# Any other reason is FOREIGN (another guardian is still holding the halt)
# and must be honored — never cleared, never started through.
_OWN_HALT_REASONS = frozenset({
    "ledger_integrity_tamper_detected",
    "dead_man_switch_env_hook",
})


def _security_halt_marker_path(ledger_path: Any) -> Path | None:
    if ledger_path is None:
        return None
    try:
        return Path(ledger_path).with_name(SECURITY_HALT_MARKER_NAME)
    except (TypeError, ValueError):
        return None


def write_security_halt_marker(ledger_path: Any, reason: str) -> None:
    """Best-effort fixed-token marker; never raises, never carries payload data."""
    if reason not in _SECURITY_HALT_REASONS:
        reason = "ledger_integrity_tamper_detected"
    marker = _security_halt_marker_path(ledger_path)
    if marker is None:
        return
    payload = {
        "schema": "KHATTRI_SECURITY_HALT_V1",
        "reason": reason,
        "detected_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "publish_authorized": False,
        "uploads_performed": 0,
    }
    try:
        tmp = marker.with_name(f".{marker.name}.tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, marker)
    except OSError:
        # Never let marker IO kill the halt path itself.
        pass


def clear_security_halt_marker(ledger_path: Any) -> bool:
    """Remove a stale marker on a healthy startup. Returns True when one was removed."""
    marker = _security_halt_marker_path(ledger_path)
    if marker is None:
        return False
    try:
        if marker.is_symlink() or marker.is_file():
            marker.unlink()
            return True
    except OSError:
        pass
    return False


def peek_security_halt_reason(ledger_path: Any) -> str | None:
    """Read the halt marker's reason token only. None when absent/unreadable."""
    marker = _security_halt_marker_path(ledger_path)
    if marker is None:
        return None
    try:
        if marker.is_symlink() or not marker.is_file():
            return None
        if marker.stat().st_size > 4096:
            return "marker_oversized"
        doc = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    reason = doc.get("reason")
    return reason if isinstance(reason, str) else None


def should_honor_halt_at_boot(ledger_path: Any) -> bool:
    """True when a FOREIGN guardian's halt must stop this worker starting.

    Own previous-life reasons are re-detected by the first cycle, so they
    stay clearable. Anything else (integrity guard, unknown, oversized,
    unreadable-but-present) halts: start nothing through another hold.
    Never raises.
    """
    try:
        marker = _security_halt_marker_path(ledger_path)
        if marker is None:
            return False
        try:
            info = marker.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            return True  # Uninspectable is not evidence that a halt is absent.
        if not stat.S_ISREG(info.st_mode):
            return True  # Directories, links and special entries are holds too.
        return peek_security_halt_reason(ledger_path) not in _OWN_HALT_REASONS
    except Exception:  # noqa: BLE001 - halt checks fail closed, never crash boot
        return True


# The bridge auto-updater (app/scripts/auto_updater.py, kit v11.7+) swaps the kit
# code in place and then drops this flag next to the ledger. The worker polls for
# it each cycle and, when present, clears it and exits with code 2 so the START
# watchdog restarts it with the NEW code. This is not a kill switch and not a
# security halt: no STOP/PAUSE.flag and no SECURITY-HALT.flag are involved, so
# the watchdog takes its normal auto-heal restart path. The flag carries no
# payload; the audit trail lives in runtime/AUTO-UPDATE-APPLIED.json.
UPDATE_RESTART_MARKER_NAME = "RESTART-FOR-UPDATE.flag"


def _update_restart_marker_path(ledger_path: Any) -> Path | None:
    if ledger_path is None:
        return None
    try:
        return Path(ledger_path).with_name(UPDATE_RESTART_MARKER_NAME)
    except (TypeError, ValueError):
        return None


def clear_update_restart_marker(ledger_path: Any) -> bool:
    """Remove the auto-update restart flag. Returns True when one was present."""
    marker = _update_restart_marker_path(ledger_path)
    if marker is None:
        return False
    try:
        if marker.is_symlink() or marker.is_file():
            marker.unlink()
            return True
    except OSError:
        pass
    return False


# Crash-safe updater watchdog (kit v11.11+): after an atomic swap the updater
# drops UPDATE-HEALTH-REQUIRED.json next to the ledger. The FIRST worker boot
# on the new code must prove the kit healthy (pinned hashes match) before the
# marker is cleared. On failure the worker writes ROLLBACK-REQUESTED.flag and
# exits 2; the START watchdog loop runs `auto_updater --rollback` and boots
# the previous verified kit. Both markers carry version tokens only.
UPDATE_HEALTH_REQUIRED_NAME = "UPDATE-HEALTH-REQUIRED.json"
UPDATE_HEALTH_CONFIRMED_NAME = "UPDATE-HEALTH-CONFIRMED.json"
UPDATE_APPLIED_NAME = "AUTO-UPDATE-APPLIED.json"
ROLLBACK_REQUESTED_NAME = "ROLLBACK-REQUESTED.flag"


def _sibling_marker_path(ledger_path: Any, name: str) -> Path | None:
    if ledger_path is None:
        return None
    try:
        return Path(ledger_path).with_name(name)
    except (TypeError, ValueError):
        return None


def _resolve_kit_root_from_ledger(ledger_path: Any) -> Path | None:
    """Resolve the kit root ONLY from a positively-identified kit layout.

    The ledger must sit in <kit>/runtime/ with VERSION.json and
    app/scripts/kit_version.py present and symlink-free. Anything else
    (repo dev runs, CI, scratch dirs) resolves to None so the boot probe
    stays silent outside a real kit. Never raises.
    """
    try:
        ledger = Path(ledger_path)
        runtime = ledger.parent
        if runtime.name != "runtime":
            return None
        kit_root = runtime.parent
        version = kit_root / "VERSION.json"
        checker = kit_root / "app" / "scripts" / "kit_version.py"
        for p in (version, checker):
            try:
                if p.is_symlink() or not p.is_file():
                    return None
            except OSError:
                return None
        return kit_root
    except (TypeError, ValueError, OSError):
        return None


def _read_bounded_json(path: Path | None, limit: int = 4096) -> dict | None:
    if path is None:
        return None
    def unique(pairs):
        doc = dict(pairs)
        if len(doc) != len(pairs):
            raise ValueError('ambiguous sidecar')
        return doc

    def reject(_):
        raise ValueError('nonfinite sidecar')

    def finite(raw_number):
        number = float(raw_number)
        if not math.isfinite(number):
            raise ValueError('nonfinite sidecar')
        return number

    try:
        if type(limit) is not int or limit <= 0:
            return None
        path = path.absolute()
        def route_identity():
            result = []
            for parent in reversed(path.parents):
                info = parent.lstat()
                if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise OSError('unsafe sidecar route')
                result.append((info.st_dev, info.st_ino, info.st_mode))
            return tuple(result)
        def fingerprint(info):
            return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                    info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        route = route_identity()
        named = path.lstat()
        if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                or getattr(named, 'st_file_attributes', 0) & 0x400
                or not 0 < named.st_size <= limit):
            return None
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            info = os.fstat(stream.fileno())
            # Separate path/fd ctime domains for Windows observations.
            if fingerprint(info)[:6] != fingerprint(named)[:6]:
                return None
            raw = stream.read(limit + 1)
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(info):
                return None
        if (len(raw) != named.st_size or len(raw) > limit
                or fingerprint(path.lstat()) != fingerprint(named) or route_identity() != route):
            return None
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique,
                         parse_constant=reject, parse_float=finite)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def evaluate_boot_probe(ledger_path: Any) -> tuple[str, str]:
    """Decide the post-update boot: (decision, detail_token).

    not_applicable — no health marker and no unconfirmed applied update, or
                     not a positively-identified kit layout (repo/CI/dev
                     runs never probe, never roll back).
    healthy        — marker present and the new kit passes its own check.
    failed         — marker present, kit layout confirmed, check failed or
                     crashed. Caller must request rollback and exit 2.
    Never raises; never writes. All IO is bounded reads.

    Bootstrap path: updaters older than v11.11 never wrote
    UPDATE-HEALTH-REQUIRED.json, so the first v11.11 boot after such an
    update ALSO probes when AUTO-UPDATE-APPLIED.json points at the live
    version without a matching UPDATE-HEALTH-CONFIRMED.json.
    """
    try:
        marker = _sibling_marker_path(ledger_path, UPDATE_HEALTH_REQUIRED_NAME)
        if marker is None:
            return "not_applicable", "no_ledger_path"
        required = _read_bounded_json(marker) is not None
        try:
            if marker.is_symlink() or (marker.is_file() and marker.stat().st_size > 4096):
                return "not_applicable", "marker_oversized_ignored"
        except OSError:
            return "not_applicable", "marker_unreadable"
        kit_root = _resolve_kit_root_from_ledger(ledger_path)
        if kit_root is None:
            return "not_applicable", "not_a_kit_layout"
        if not required:
            applied = _read_bounded_json(_sibling_marker_path(ledger_path, UPDATE_APPLIED_NAME))
            confirmed = _read_bounded_json(_sibling_marker_path(ledger_path, UPDATE_HEALTH_CONFIRMED_NAME))
            live_manifest = _read_bounded_json(kit_root / "VERSION.json", limit=65536)
            live_ver = (live_manifest or {}).get("version")
            applied_ver = (applied or {}).get("to_version")
            confirmed_ver = (confirmed or {}).get("version")
            if not (isinstance(applied_ver, str) and applied_ver
                    and applied_ver == live_ver and confirmed_ver != live_ver):
                return "not_applicable", "no_health_marker"
            detail = "legacy_applied_unconfirmed"
        else:
            detail = "kit_check_passed"
        import importlib.util

        kv_py = kit_root / "app" / "scripts" / "kit_version.py"
        spec = importlib.util.spec_from_file_location("_kit_boot_probe", kv_py)
        if spec is None or spec.loader is None:
            return "failed", "checker_unloadable"
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        code, _notes = mod.check_kit(kit_root)
        if code != 0:
            return "failed", "kit_check_failed"
        return "healthy", detail
    except Exception:  # noqa: BLE001 - probe fails closed, never crashes boot
        return "failed", "probe_crashed"


def write_update_health_confirmed(ledger_path: Any, version: str) -> bool:
    """Record that this kit version booted proven-healthy. Never raises."""
    marker = _sibling_marker_path(ledger_path, UPDATE_HEALTH_CONFIRMED_NAME)
    if marker is None:
        return False
    payload = {
        "schema": "KHATTRI_UPDATE_HEALTH_CONFIRMED_V1",
        "version": str(version)[:32],
        "confirmed_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "publish_authorized": False,
        "uploads_performed": 0,
    }
    try:
        tmp = marker.with_name(f".{marker.name}.tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, marker)
        return True
    except OSError:
        return False


def write_rollback_requested_marker(ledger_path: Any, detail: str = "") -> bool:
    """Best-effort rollback request for the START watchdog. Never raises."""
    marker = _sibling_marker_path(ledger_path, ROLLBACK_REQUESTED_NAME)
    if marker is None:
        return False
    token = "".join(c for c in str(detail)[:64] if c.isalnum() or c in ("_", "-", "."))
    payload = {
        "schema": "KHATTRI_ROLLBACK_REQUEST_V1",
        "reason": "boot_probe_failed",
        "detail": token or "unspecified",
        "detected_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "publish_authorized": False,
        "uploads_performed": 0,
    }
    try:
        tmp = marker.with_name(f".{marker.name}.tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, marker)
        return True
    except OSError:
        return False


def clear_update_health_required(ledger_path: Any) -> bool:
    """Remove the post-update health marker after a proven-healthy boot."""
    marker = _sibling_marker_path(ledger_path, UPDATE_HEALTH_REQUIRED_NAME)
    if marker is None:
        return False
    try:
        if marker.is_symlink() or marker.is_file():
            marker.unlink()
            return True
    except OSError:
        pass
    return False


# Existing sidecar roster consumed by the V1 process owner. The worker reports
# epoch and proof health but never starts or stops a sidecar.
WINDOWS_PROCESS_MODEL = "khattri-windows-owned-job-v1"
SIDECAR_EPOCH_SCHEMA = "khattri-worker-sidecar-epoch-v1"
SIDECAR_TABLE = (
    ("KHATTRI-KEEP-AWAKE", "keep_awake.py",
     ["--interval", "60"]),
    ("KHATTRI-DRIVE-MIRROR", "app/scripts/laptop_runtime_mirror.py",
     ["--watch", "--interval", "60", "--source-dir", "{runtime}"]),
    ("KHATTRI-NIGHTLY-STATUS", "app/scripts/nightly_status.py",
     ["--watch", "--interval", "60", "--kit-root", "{kit}", "--runtime", "{runtime}"]),
    ("KHATTRI-SCHEDULER", "app/scripts/sovereign_scheduler.py",
     ["--watch", "--kit-root", "{kit}", "--runtime", "{runtime}"]),
    ("KHATTRI-AUTO-UPDATER", "app/scripts/auto_updater.py",
     ["--watch", "--interval", "300", "--kit-root", "{kit}", "--runtime", "{runtime}"]),
)
# v11.39+ release cadence. Kept separate so legacy byte-pinned contracts stay
# intact; the active table is selected by the live kit's VERSION.json.
FAST_SIDECAR_TABLE = (
    ("KHATTRI-KEEP-AWAKE", "keep_awake.py",
     ["--interval", "30"]),
    ("KHATTRI-DRIVE-MIRROR", "app/scripts/laptop_runtime_mirror.py",
     ["--watch", "--interval", "5", "--source-dir", "{runtime}"]),
    ("KHATTRI-NIGHTLY-STATUS", "app/scripts/nightly_status.py",
     ["--watch", "--interval", "5", "--kit-root", "{kit}", "--runtime", "{runtime}"]),
    ("KHATTRI-SCHEDULER", "app/scripts/sovereign_scheduler.py",
     ["--watch", "--tick", "5", "--every-integrity", "60", "--every-thermal", "60",
      "--every-suite", "300", "--every-stage1", "300", "--every-e4d", "300",
      "--every-backup", "900", "--every-storage", "900",
      "--kit-root", "{kit}", "--runtime", "{runtime}"]),
    ("KHATTRI-AUTO-UPDATER", "app/scripts/auto_updater.py",
     ["--watch", "--interval", "10", "--kit-root", "{kit}", "--runtime", "{runtime}"]),
)


def _kit_version_tuple(kit_root: Path) -> tuple[int, int, int]:
    try:
        doc = _read_bounded_json(kit_root / "VERSION.json", limit=65_536) or {}
        parts = str(doc.get("version", "0.0.0")).split(".")
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    except (OSError, ValueError, IndexError, TypeError):
        return (0, 0, 0)


def _active_sidecar_table(kit_root: Path) -> tuple:
    return FAST_SIDECAR_TABLE if _kit_version_tuple(kit_root) >= (11, 39, 0) else SIDECAR_TABLE


def ensure_sidecar_epoch(ledger_path: Any) -> dict[str, Any]:
    """Describe the on-disk kit epoch; ownership belongs to the supervisor."""
    kit = _resolve_kit_root_from_ledger(ledger_path)
    version = (_read_bounded_json(kit / "VERSION.json", limit=65536) or {}).get("version") if kit else None
    return {"schema": SIDECAR_EPOCH_SCHEMA, "version": version, "written": False,
            "state": ("observed" if kit else "skipped_not_a_kit_layout")}


# Sidecar receipts are evidence of progress, not ownership or permission to kill.
SUPERVISE_TABLE = (
    # (window title, proof file beside the ledger, proof timestamp key,
    #  stale_after_seconds, respawn_cooldown_seconds)
    ("KHATTRI-DRIVE-MIRROR", ".mirror-status.json", "last_pass_utc", 300, 600),
    ("KHATTRI-NIGHTLY-STATUS", "nightly-status.json", "generated_utc", 300, 600),
    ("KHATTRI-SCHEDULER", "scheduler-status.json", "tick_utc", 600, 900),
    ("KHATTRI-AUTO-UPDATER", "auto-updater-status.json", "updated_utc", 1200, 1800),
)
# v11.39+: proof freshness now matches the 5s/10s producer cadence.
FAST_SUPERVISE_TABLE = (
    ("KHATTRI-DRIVE-MIRROR", ".mirror-status.json", "last_pass_utc", 60, 120),
    ("KHATTRI-NIGHTLY-STATUS", "nightly-status.json", "generated_utc", 60, 120),
    ("KHATTRI-SCHEDULER", "scheduler-status.json", "tick_utc", 30, 180),
    ("KHATTRI-AUTO-UPDATER", "auto-updater-status.json", "updated_utc", 120, 180),
)


def _active_supervise_table(kit_root: Path) -> tuple:
    return FAST_SUPERVISE_TABLE if _kit_version_tuple(kit_root) >= (11, 39, 0) else SUPERVISE_TABLE


# KHATTRI-KEEP-AWAKE is intentionally unsupervised: it writes no proof file,
# and supervision without proof would be a claim, not a fact.
SUPERVISE_SCHEMA = "KHATTRI_SIDECAR_SUPERVISOR_V1"
SUPERVISE_BOOT_GRACE_SECONDS = 240
_SUPERVISE_SKEW_TOLERANCE_SECONDS = 60


def _supervise_proof_state(ledger_path: Any, proof_name: str, proof_key: str,
                           stale_after: float, *,
                           _now: datetime | None = None) -> tuple[str, float | None]:
    """Return (state, age_seconds) for one supervised sidecar proof.

    state is one of fresh/stale/missing/invalid. Garbage, empty, tz-naive-
    unparseable or far-future timestamps are invalid, never fresh. A missing
    file is missing (not invalid): at boot every proof starts missing. Never
    raises; garbage input yields ("invalid", None).
    """
    try:
        now = _now if _now is not None else datetime.now(timezone.utc)
        marker = _sibling_marker_path(ledger_path, proof_name)
        if marker is None:
            return "invalid", None
        try:
            if marker.is_symlink():
                return "invalid", None
            if not marker.is_file():
                return "missing", None
        except OSError:
            return "invalid", None
        doc = _read_bounded_json(marker, limit=65536)
        if not isinstance(doc, dict):
            return "invalid", None
        # V1 separates an active retry loop from a successful Drive handoff.
        # An offline status watcher must not be killed as if it were dead.
        if proof_name == ".mirror-status.json" and doc.get("schema") == "KHATTRI_V1_BRIDGE_WATCH_V1":
            proof_key = "watcher_utc"
        raw = doc.get(proof_key)
        if not isinstance(raw, str) or not raw.strip():
            return "invalid", None
        try:
            ts = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            return "invalid", None
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (now - ts).total_seconds()
        if age < -_SUPERVISE_SKEW_TOLERANCE_SECONDS:
            return "invalid", age
        if age > stale_after:
            return "stale", age
        return "fresh", age
    except Exception:  # noqa: BLE001 - proof reads never break a cycle
        return "invalid", None


def supervise_sidecars(ledger_path: Any, *, boot_utc: datetime | None = None,
                       _platform: str | None = None, _now: datetime | None = None) -> dict[str, Any]:
    """Read existing health proofs. Never launch, kill or update a state file."""
    receipt: dict[str, Any] = {"schema": SUPERVISE_SCHEMA, "state": "skipped_non_windows",
                               "sidecars": {}, "respawns_total": 0}
    if (_platform if _platform is not None else os.name) != "nt":
        return receipt
    kit = _resolve_kit_root_from_ledger(ledger_path)
    if kit is None:
        receipt["state"] = "skipped_not_a_kit_layout"
        return receipt
    runtime = Path(ledger_path).parent
    now = _now if _now is not None else datetime.now(timezone.utc)
    halted = kill_switch_active(kit / "app") or any(os.path.lexists(runtime / marker) for marker in (
        "SECURITY-HALT.flag", "ROLLBACK-REQUESTED.flag"))
    receipt["halted"] = halted
    if not halted and boot_utc is not None and (now - boot_utc).total_seconds() < SUPERVISE_BOOT_GRACE_SECONDS:
        receipt["state"] = "boot_grace"
        return receipt
    table = _active_supervise_table(kit)
    for role, proof_file, field, max_age, _legacy_cooldown in table:
        state, age = _supervise_proof_state(ledger_path, proof_file, field, max_age, _now=now)
        receipt["sidecars"][role] = {"proof": state, "age_seconds": age, "action": "none"}
    receipt["state"] = ("halted" if halted else "green" if all(
        row["proof"] == "fresh" for row in receipt["sidecars"].values()) else "degraded")
    return receipt


# Kit Stage-1 ops sidecars (kit v11.8+): the Stage-1 suite runner
# (app/scripts/stage1_suite.py) and the E4(d) legal-uploader hook
# (app/scripts/legal_uploader_hook.py) write their reports next to the ledger.
# This worker is a read-only monitor: it only SUMMARIZES those reports for
# Owner review in the cycle report + heartbeat. It never runs the modules,
# never verifies Owner consent, never uploads, and a missing/invalid sidecar
# only yields an explicit pending state — never a failure, never a claim.
STAGE1_SUITE_REPORT_NAME = "stage1-suite.json"
E4D_HOOK_REPORT_NAME = "legal-uploader-hook.json"
E4D_RESULT_NAME = "legal-uploader-result.json"
_OPS_SIDECAR_MAX_BYTES = 256 * 1024

# Sovereign command-center sidecars (kit v11.11+): each of the 7 layers'
# Owner-review report, read from the ledger directory. Missing/unparseable
# sidecars surface as "not_reported" — never green, never a claim.
SOVEREIGN_SIDECARS = (
    ("integrity", "integrity-guard.json", "state"),
    ("governor", "thermal-guard.json", "state"),
    ("backup", "backup-verify.json", "state"),
    ("firewall", "secret-firewall.json", "state"),
    ("tpm", "tpm-readiness.json", "readiness"),
    ("health", "health.json", "state"),
    ("updater", "AUTO-UPDATE-APPLIED.json", "state"),
)


def _read_ops_sidecar(ledger_path: Any, name: str) -> dict[str, Any] | None:
    """Read one JSON sidecar from the ledger directory.

    Returns the parsed object only when it is a real non-symlink file within
    size bounds that parses to a JSON object; None otherwise.
    """
    if ledger_path is None:
        return None
    try:
        candidate = Path(ledger_path).with_name(name)
    except (TypeError, ValueError):
        return None
    return _read_bounded_json(candidate, _OPS_SIDECAR_MAX_BYTES)


def summarize_stage1_ops(ledger_path: Any) -> dict[str, Any]:
    """Owner-review summary of the kit Stage-1 suite + E4(d) hook reports.

    Pure read-only: missing/unparseable sidecars surface as explicit pending
    states. Never raises for bad input. Like ``slot_publish_claimed`` it
    surfaces what the hook *claims* but never adopts the claim: the worker's
    own publish authority stays False and only the upload gate derives it.
    """
    suite = _read_ops_sidecar(ledger_path, STAGE1_SUITE_REPORT_NAME)
    hook = _read_ops_sidecar(ledger_path, E4D_HOOK_REPORT_NAME)
    result = _read_ops_sidecar(ledger_path, E4D_RESULT_NAME)
    if suite is None:
        suite_summary: dict[str, Any] = {"state": "report_missing", "modules": {}}
    else:
        modules = suite.get("modules")
        suite_summary = {
            "state": str(suite.get("state", "report_invalid")),
            "generated_utc": suite.get("generated_utc"),
            "modules": (
                {str(k): str((v or {}).get("state", "unknown")) for k, v in modules.items()}
                if isinstance(modules, dict) else {}
            ),
        }
    if hook is None:
        hook_summary: dict[str, Any] = {
            "state": "report_missing",
            "slot_id": None,
            "hook_claims_authorized": False,
            "hook_claims_executed": False,
            "worker_publish_authorized": False,
        }
    else:
        hook_summary = {
            "state": str(hook.get("state", "report_invalid")),
            "slot_id": hook.get("slot_id"),
            "hook_claims_authorized": bool(hook.get("upload_authorized")),
            "hook_claims_executed": bool(hook.get("upload_executed")),
            "worker_publish_authorized": False,
        }
    # Kit v11.9+: the Phase-2 executor writes its result receipt next to the
    # ledger on success. Surfaced for Owner review like any other claim; a
    # missing receipt is the honest normal state (0 uploads to date).
    if result is None:
        result_summary: dict[str, Any] = {
            "state": "report_missing",
            "slot_id": None,
            "video_id": None,
            "uploaded_utc": None,
        }
    else:
        result_summary = {
            "state": "receipt_present" if result.get("ok") is True else "report_invalid",
            "slot_id": result.get("slot_id"),
            "video_id": result.get("video_id"),
            "uploaded_utc": result.get("uploaded_utc"),
            "privacy": result.get("privacy"),
        }
    return {
        "schema": "khattri-worker-stage1-ops-v1",
        "stage1_suite": suite_summary,
        "e4d_legal_hook": hook_summary,
        "e4d_executor_result": result_summary,
        "review_only": True,
    }


# Kit v11.20+: read-only Trading Paper Status display. The worker quotes ONE
# file written by the owner's separate paper-trading process:
#   G:\My Drive\KHATTRI-BLIND-OUTPUT\trading-status.json
# STRICT CONTAINMENT (RULE 15 Zero-Mix, trading_finance_access=false):
# - read-only: one bounded read per worker cycle; never writes, never signals,
#   never starts/stops anything trading-related; no trade command exists here.
# - no keys: sensitive-looking fields are dropped before display; only short
#   scalar display fields survive (nested objects/lists are dropped: they can
#   hide credentials, and display does not need them).
# - no mix: the quote is a pure display fact and cannot influence the loop;
#   a missing file is not_reported, garbage is report_invalid — never green.
TRADING_PAPER_STATUS_PATH = "G:\\My Drive\\KHATTRI-BLIND-OUTPUT\\trading-status.json"
TRADING_PAPER_SCHEMA = "KHATTRI_TRADING_PAPER_STATUS_V1"
_TRADING_PAPER_SENSITIVE_SUBSTRINGS = (
    "key", "secret", "token", "password", "passwd", "private", "auth",
    "credential", "seed", "mnemonic", "signature", "signature", "passphrase")
_TRADING_PAPER_MAX_FIELD_CHARS = 128
_TRADING_PAPER_MAX_FIELDS = 24
_TRADING_PAPER_MAX_BYTES = 65536


def _trading_paper_blank(state: str) -> dict[str, Any]:
    return {"schema": TRADING_PAPER_SCHEMA, "state": state, "mode": None,
            "paper_only": False, "fields": {}, "reported": False}


def read_trading_paper_status(*, _path: Any = None) -> dict[str, Any]:
    """Quote the blind paper-trading status file. Pure display fact.

    Returns {"schema", "state", "mode", "paper_only", "fields", "reported"}.
    state is reported / not_reported / report_invalid. fields holds at most
    24 display-safe scalars (over-long values truncated, sensitive-looking
    keys dropped). paper_only is True only when the file explicitly says
    mode == "paper". Never raises; never writes; never executes.
    """
    try:
        candidate = _path if _path is not None else TRADING_PAPER_STATUS_PATH
        path = Path(candidate)
    except (TypeError, ValueError, OSError):
        return _trading_paper_blank("report_invalid")
    try:
        path = path.absolute()
        def route_identity():
            result = []
            for parent in reversed(path.parents):
                info = parent.lstat()
                if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise OSError('unsafe paper report route')
                result.append((info.st_dev, info.st_ino, info.st_mode))
            return tuple(result)
        def fingerprint(info):
            return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                    info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('ambiguous paper report')
                result[key] = value
            return result
        def finite(value):
            number = float(value)
            if not math.isfinite(number):
                raise ValueError('nonfinite paper report')
            return number
        route = route_identity()
        try:
            named = path.lstat()
        except FileNotFoundError:
            return _trading_paper_blank("not_reported")
        if stat.S_ISDIR(named.st_mode) and not getattr(named, 'st_file_attributes', 0) & 0x400:
            return _trading_paper_blank("not_reported")
        if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                or getattr(named, 'st_file_attributes', 0) & 0x400
                or not 0 < named.st_size <= _TRADING_PAPER_MAX_BYTES):
            return _trading_paper_blank("report_invalid")
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if fingerprint(opened)[:6] != fingerprint(named)[:6]:
                return _trading_paper_blank("report_invalid")
            raw = stream.read(_TRADING_PAPER_MAX_BYTES + 1)
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(opened):
                return _trading_paper_blank("report_invalid")
        if (len(raw) != named.st_size or len(raw) > _TRADING_PAPER_MAX_BYTES
                or fingerprint(path.lstat()) != fingerprint(named) or route_identity() != route):
            return _trading_paper_blank("report_invalid")
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                         parse_constant=finite, parse_float=finite)
    except FileNotFoundError:
        return _trading_paper_blank("not_reported")
    except Exception:
        return _trading_paper_blank("report_invalid")
    if not isinstance(doc, dict):
        return _trading_paper_blank("report_invalid")
    fields: dict[str, Any] = {}
    try:
        for name in sorted(doc.keys()):
            if len(fields) >= _TRADING_PAPER_MAX_FIELDS:
                break
            if not isinstance(name, str) or not name.strip():
                continue
            lowered = name.strip().lower()
            if any(bad in lowered for bad in _TRADING_PAPER_SENSITIVE_SUBSTRINGS):
                continue
            display_name = name.strip()[:64]
            if display_name in fields:
                return _trading_paper_blank("report_invalid")
            value = doc[name]
            if value is None or isinstance(value, (bool, int, float)):
                fields[display_name] = value
            elif isinstance(value, str):
                fields[display_name] = value.strip()[:_TRADING_PAPER_MAX_FIELD_CHARS]
    except Exception:  # noqa: BLE001 - filtering never propagates
        return _trading_paper_blank("report_invalid")
    mode = fields.get("mode")
    mode = mode if isinstance(mode, str) and mode else None
    return {"schema": TRADING_PAPER_SCHEMA, "state": "reported", "mode": mode,
            "paper_only": mode == "paper", "fields": fields, "reported": True}


def summarize_sovereign_layers(
    ledger_path: Any,
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Owner-review snapshot of the 7 sovereign infrastructure layers.

    Pure read-only: quotes each layer's kit sidecar from the ledger
    directory (bounded reads, symlink-safe) plus live worker facts passed
    in ``extras`` (ledger_chain_verified, ok, cycle, throttled). A missing
    or unparseable sidecar surfaces as ``not_reported`` — never green,
    never a claim. Never raises. Served at ``/sovereign`` and embedded in
    ``/inspector`` for the command-center dashboard.
    """
    ex = extras if isinstance(extras, dict) else {}

    def _quote(name: str, key: str, fallback_detail: str = "") -> dict[str, Any]:
        doc = _read_ops_sidecar(ledger_path, name)
        if doc is None:
            return {"state": "not_reported", "detail": None, "reported": False}
        raw = doc.get(key)
        state = raw if isinstance(raw, str) and raw.strip() else "reported"
        return {"state": state[:64], "detail": (fallback_detail or None),
                "reported": True}

    integrity = _quote("integrity-guard.json", "state")
    governor = _quote("thermal-guard.json", "state")
    backup = _quote("backup-verify.json", "state")
    firewall = _quote("secret-firewall.json", "state")
    health = _quote("health.json", "state")
    tpm_doc = _read_ops_sidecar(ledger_path, "tpm-readiness.json")

    # Layer 2 binds the worker's own per-cycle ledger-chain verdict (live)
    # with the kit TPM readiness sidecar (quoted). The chain verdict is a
    # fact of this cycle, not a claim adopted from disk.
    chain_live = bool(ex.get("ledger_chain_verified", False))
    tpm_state = (tpm_doc.get("readiness") if isinstance(tpm_doc, dict) else None)
    vajra: dict[str, Any] = {
        "state": ("chained" if chain_live else "ledger_unverified"),
        "detail": (f"tpm:{tpm_state}" if isinstance(tpm_state, str) and tpm_state
                   else "tpm:not_reported"),
        "reported": True,
        "ledger_chain_verified_this_cycle": chain_live,
    }

    # Layer 6 binds the last applied-update audit (quoted) with live flags.
    applied = _read_ops_sidecar(ledger_path, "AUTO-UPDATE-APPLIED.json")
    try:
        sib = Path(ledger_path).parent if ledger_path is not None else None
    except (TypeError, ValueError):
        sib = None
    rollback_flag = False
    health_pending = False
    if sib is not None:
        try:
            rollback_flag = bool(((sib / ROLLBACK_REQUESTED_NAME).is_file()
                                  or (sib / ROLLBACK_REQUESTED_NAME).is_symlink()))
            health_pending = bool(((sib / UPDATE_HEALTH_REQUIRED_NAME).is_file()
                                   or (sib / UPDATE_HEALTH_REQUIRED_NAME).is_symlink()))
        except OSError:
            pass
    if rollback_flag:
        updater: dict[str, Any] = {"state": "rollback_requested", "detail": None,
                                   "reported": True}
    elif health_pending:
        updater = {"state": "health_pending", "detail": None, "reported": True}
    elif applied is None:
        updater = {"state": "not_reported", "detail": None, "reported": False}
    else:
        ver = applied.get("to_version", applied.get("version", "?"))
        updater = {"state": f"applied_{ver}", "detail": applied.get("applied_utc"),
                   "reported": True}

    layers = {
        "integrity": integrity,
        "vajra_trust": vajra,
        "governor": governor,
        "backup": backup,
        "firewall": firewall,
        "updater": updater,
        "health": health,
        "command_center": {
            "state": ("live" if ex.get("ok") else "live_degraded"),
            "detail": f"cycle:{ex.get('cycle', 0)}",
            "reported": True,
            "throttled": bool(ex.get("throttled", False)),
        },
    }
    unreported = sorted(k for k, v in layers.items() if not v.get("reported"))
    return {
        "schema": "khattri-worker-sovereign-layers-v1",
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "layers": layers,
        "unreported": unreported,
        "review_only": True,
    }


# Thermal throttle flag (kit v11.10+): app/scripts/thermal_guard.py maintains
# runtime/THROTTLE.flag while the laptop is hot or overloaded. The worker
# honors it by stretching its cycle interval x4 and skipping the heavy
# per-cycle staging SHA-256 audit (both resume automatically when the guard
# clears the flag). The flag carries no payload; the reason lives in
# runtime/thermal-guard.json. Never a halt, never a pause.
THROTTLE_FLAG_NAME = "THROTTLE.flag"
THROTTLE_INTERVAL_MULTIPLIER = 4
THROTTLE_MAX_INTERVAL = 3600


def _throttle_flag_path(ledger_path: Any) -> Path | None:
    if ledger_path is None:
        return None
    try:
        return Path(ledger_path).with_name(THROTTLE_FLAG_NAME)
    except (TypeError, ValueError):
        return None


def _throttle_active(ledger_path: Any) -> bool:
    """True while the thermal guard's flag is present. Never raises."""
    flag = _throttle_flag_path(ledger_path)
    if flag is None:
        return False
    try:
        return bool(flag.is_symlink() or flag.is_file())
    except OSError:
        return False



def probe_hardware_enclave(root: Path = ROOT) -> dict[str, Any]:
    """Honest runtime probe for TPM/HSM presence and plaintext OAuth/excluded-key leakage.

    Never claims hardware attestation when /dev/tpm* is absent.
    """
    tpm_present = any(p.exists() for p in TPM_DEVICE_PATHS)
    local_vault_available = (root / "autopilot/secret_vault.py").is_file()
    leaked_count = 0
    seen: set[Path] = set()
    for rel_dir in PLAINTEXT_SCAN_SUBDIRS:
        scan_dir = root / rel_dir
        if not scan_dir.is_dir() or scan_dir.is_symlink():
            continue
        for pattern in FORBIDDEN_PLAINTEXT_SECRET_GLOBS:
            for match in sorted(scan_dir.glob(pattern)):
                if match in seen:
                    continue
                if match.is_file() or match.is_symlink():
                    seen.add(match)
                    leaked_count += 1
    return {
        "ok": leaked_count == 0,
        "hardware_tpm_present": tpm_present,
        "hardware_enclave_bound": False,
        "local_openssl_vault_module_present": local_vault_available,
        "plaintext_oauth_files_detected": leaked_count,
        "truth": (
            "Honest hardware probe only. Physical TPM/HSM is not bound in this sandbox; "
            "zero plaintext OAuth or excluded-pillar secret files are permitted in the repository."
        ),
    }


def probe_contract_isolation(
    root: Path = ROOT,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Fail-closed enforcement of YouTube-only modular isolation (zero trading/Meta/publish).

    Always validates the core CH1 control contract (present in sparse CI & container builds)
    and rejects forbidden trading/Meta/direct-publish environment hooks. When the optional
    Trinetra mesh contract is present on disk, also enforces every boundary fail-closed.
    """
    failures: list[str] = []
    source_env = os.environ if env is None else env
    trinetra_checked = False

    try:
        ch1_ctrl = _load_json(root / CH1_CONTROL_REL)
        if ch1_ctrl.get("allow_publish") is True or ch1_ctrl.get("publish_authorized") is True:
            failures.append("ch1_control_publish_boundary_breach")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch1_control_contract_error:{type(exc).__name__}")

    contract_path = root / TRINETRA_CONTRACT_REL
    if contract_path.exists() or contract_path.is_symlink():
        trinetra_checked = True
        try:
            contract = _load_json(contract_path)
            forbidden = contract.get("forbidden")
            boundaries = contract.get("boundaries")
            if not isinstance(forbidden, list) or "trading or finance access" not in forbidden:
                failures.append("contract_missing_trading_prohibition")
            if not isinstance(boundaries, dict):
                failures.append("contract_boundaries_invalid")
            else:
                for key in (
                    "publish_capability",
                    "trading_finance_access",
                    "drive_command_channel",
                    "password_collection",
                    "wipe_capability",
                ):
                    if boundaries.get(key) is not False:
                        failures.append(f"contract_boundary_breach:{key}")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"trinetra_contract_error:{type(exc).__name__}")

    for var in UNAUTHORIZED_ENV_HOOKS:
        val = source_env.get(var, "").strip().lower()
        if val in ("1", "true", "yes", "on", "enable", "enabled"):
            failures.append(f"forbidden_env_hook:{var}")

    return {
        "ok": not failures,
        "state": "ISOLATED_YOUTUBE_ONLY" if not failures else "CONTRACT_BREACH",
        "trinetra_contract_checked": trinetra_checked,
        "allowed_channels": ["CH1", "CH2"],
        "excluded_pillars": list(EXCLUDED_PILLARS),
        "publish_capability": False,
        "trading_finance_access": False,
        "failures": failures,
    }


def _is_forbidden_staging_filename(name: str) -> bool:
    lower = name.lower()
    if lower == ".env" or lower.startswith(".env."):
        return True
    if Path(lower).suffix in FORBIDDEN_STAGING_SECRET_SUFFIXES:
        return True
    return any(fnmatch.fnmatch(lower, pat.lower()) for pat in FORBIDDEN_PLAINTEXT_SECRET_GLOBS)


def audit_staging_assets(
    staging_dir: Path | None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Read-only fail-closed asset integrity & SHA-256 duplicate guard for an external staging dir.

    Rejects:
      - paths inside the repository or symlinks
      - zero-byte (empty) assets
      - corrupt / unreadable files
      - duplicate content SHA-256 digests
      - leaked plaintext credential / secret files
    """
    if staging_dir is None:
        return {
            "configured": False,
            "ok": True,
            "state": "NOT_CONFIGURED_OPTIONAL",
            "scanned_files": 0,
            "unique_hashes": 0,
            "zero_byte_files": 0,
            "duplicate_hashes": 0,
            "unreadable_files": 0,
            "secret_leaks": 0,
            "symlink_violations": 0,
            "failures": [],
        }

    failures: list[str] = []
    try:
        checked_dir = _ensure_outside_repo(staging_dir, root)
        if not checked_dir.is_dir():
            return {
                "configured": True,
                "ok": False,
                "state": "STAGING_DIR_INVALID",
                "scanned_files": 0,
                "unique_hashes": 0,
                "zero_byte_files": 0,
                "duplicate_hashes": 0,
                "unreadable_files": 0,
                "secret_leaks": 0,
                "symlink_violations": 0,
                "failures": ["staging_dir_missing_or_not_directory"],
            }
    except ValueError as exc:
        return {
            "configured": True,
            "ok": False,
            "state": "STAGING_PATH_REJECTED",
            "scanned_files": 0,
            "unique_hashes": 0,
            "zero_byte_files": 0,
            "duplicate_hashes": 0,
            "unreadable_files": 0,
            "secret_leaks": 0,
            "symlink_violations": 0,
            "failures": [str(exc)],
        }

    scanned_files = 0
    zero_byte_files = 0
    duplicate_hashes = 0
    unreadable_files = 0
    secret_leaks = 0
    symlink_violations = 0
    seen_digests: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(checked_dir, followlinks=False):
        current = Path(dirpath)
        safe_subdirs: list[str] = []
        for dname in sorted(dirnames):
            dpath = current / dname
            if dpath.is_symlink():
                symlink_violations += 1
            else:
                safe_subdirs.append(dname)
        dirnames[:] = safe_subdirs

        for fname in sorted(filenames):
            fpath = current / fname
            if fpath.is_symlink():
                symlink_violations += 1
                continue
            if _is_forbidden_staging_filename(fname):
                secret_leaks += 1
                continue
            scanned_files += 1
            try:
                size = fpath.stat().st_size
                if size == 0:
                    zero_byte_files += 1
                    continue
                digest = _stream_sha256(fpath)
                if digest in seen_digests:
                    duplicate_hashes += 1
                else:
                    seen_digests.add(digest)
            except (OSError, ValueError):
                unreadable_files += 1

    if symlink_violations:
        failures.append(f"staging_symlink_violations:{symlink_violations}")
    if secret_leaks:
        failures.append(f"staging_secret_leaks:{secret_leaks}")
    if zero_byte_files:
        failures.append(f"staging_zero_byte_files:{zero_byte_files}")
    if duplicate_hashes:
        failures.append(f"staging_duplicate_hashes:{duplicate_hashes}")
    if unreadable_files:
        failures.append(f"staging_unreadable_files:{unreadable_files}")

    ok = not failures
    return {
        "configured": True,
        "ok": ok,
        "state": "STAGING_ASSETS_CLEAN" if ok else "STAGING_INTEGRITY_FAILED",
        "scanned_files": scanned_files,
        "unique_hashes": len(seen_digests),
        "zero_byte_files": zero_byte_files,
        "duplicate_hashes": duplicate_hashes,
        "unreadable_files": unreadable_files,
        "secret_leaks": secret_leaks,
        "symlink_violations": symlink_violations,
        "failures": failures,
    }


def _find_openssl_bin() -> str | None:
    direct = shutil.which("openssl")
    if direct:
        return direct
    if os.name == "nt":
        for cand in (
            r"C:\Program Files\Git\usr\bin\openssl.exe",
            r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
            r"C:\Program Files (x86)\Git\usr\bin\openssl.exe",
        ):
            if Path(cand).is_file():
                return cand
    return None


def verify_owner_signature_gate(
    owner_pubkey_path: Path | None,
    attestation_path: Path | None,
    signature_path: Path | None,
    root: Path = ROOT,
    *,
    require: bool = False,
) -> dict[str, Any]:
    """Real asymmetric Ed25519 Owner Identity Verification via OpenSSL pkeyutl.

    Never fakes identity attestation. Reports OPTIONAL_UNCONFIGURED when unconfigured
    and not required; halts fail-closed on missing required proof, tampered signatures,
    expired attestations, or any policy claim attempting to authorize publishing or trading.
    """
    provided = [p is not None for p in (owner_pubkey_path, attestation_path, signature_path)]
    if not any(provided):
        if require:
            return {
                "configured": False,
                "required": True,
                "ok": False,
                "state": "OWNER_SIGNATURE_REQUIRED_MISSING",
                "owner_verified": False,
                "algorithm": "ED25519",
                "failures": ["owner_signature_required_but_unconfigured"],
            }
        return {
            "configured": False,
            "required": False,
            "ok": True,
            "state": "OPTIONAL_UNCONFIGURED",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": [],
        }

    if not all(provided):
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "INCOMPLETE_OWNER_PROOF",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": ["all_three_owner_proof_paths_required"],
        }

    assert owner_pubkey_path is not None and attestation_path is not None and signature_path is not None
    try:
        pub = _ensure_outside_repo(owner_pubkey_path, root)
        att = _ensure_outside_repo(attestation_path, root)
        sig = _ensure_outside_repo(signature_path, root)
        for label, item in (("pubkey", pub), ("attestation", att), ("signature", sig)):
            if not item.is_file() or item.is_symlink():
                raise ValueError(f"missing_or_unsafe_{label}")
            size = item.stat().st_size
            if size == 0 or size > MAX_OWNER_PROOF_BYTES:
                raise ValueError(f"invalid_size_{label}")
    except (ValueError, OSError) as exc:
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "OWNER_PROOF_PATH_REJECTED",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": [str(exc)],
        }

    openssl_bin = _find_openssl_bin()
    if not openssl_bin:
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "OPENSSL_UNAVAILABLE",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": ["openssl_binary_not_found"],
        }

    try:
        proc = subprocess.run(
            [
                openssl_bin,
                "pkeyutl",
                "-verify",
                "-pubin",
                "-inkey",
                str(pub),
                "-rawin",
                "-in",
                str(att),
                "-sigfile",
                str(sig),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "OWNER_SIGNATURE_VERIFIER_ERROR",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": ["openssl_verify_execution_failed"],
        }

    if proc.returncode != 0:
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "OWNER_SIGNATURE_INVALID",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": ["ed25519_signature_mismatch"],
        }

    failures: list[str] = []
    owner_subject = "UNSPECIFIED"
    try:
        doc = _load_json(att)
        owner_val = doc.get("owner_id")
        if not isinstance(owner_val, str) or not owner_val.strip():
            failures.append("attestation_owner_id_missing")
        else:
            owner_subject = owner_val.strip()
        if doc.get("publish_authorized") is not False:
            failures.append("attestation_publish_lock_breached")
        if doc.get("auto_upload_enabled") is not False:
            failures.append("attestation_auto_upload_lock_breached")
        if doc.get("trading_finance_access") is not False:
            failures.append("attestation_trading_isolation_breached")
        if doc.get("allowed_channels") != ["CH1", "CH2"]:
            failures.append("attestation_channel_scope_mismatch")
        expires_raw = doc.get("expires_at_utc")
        if expires_raw is not None:
            if not isinstance(expires_raw, str):
                failures.append("attestation_expiry_invalid")
            else:
                exp_dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt <= datetime.now(timezone.utc):
                    return {
                        "configured": True,
                        "required": require,
                        "ok": False,
                        "state": "OWNER_ATTESTATION_EXPIRED",
                        "owner_verified": False,
                        "algorithm": "ED25519",
                        "failures": ["attestation_expired"],
                    }
    except (OSError, ValueError, json.JSONDecodeError):
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "OWNER_ATTESTATION_MALFORMED",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": ["attestation_json_invalid"],
        }

    if failures:
        return {
            "configured": True,
            "required": require,
            "ok": False,
            "state": "OWNER_ATTESTATION_POLICY_VIOLATION",
            "owner_verified": False,
            "algorithm": "ED25519",
            "failures": failures,
        }

    return {
        "configured": True,
        "required": require,
        "ok": True,
        "state": "OWNER_ED25519_VERIFIED",
        "owner_verified": True,
        "owner_subject": owner_subject,
        "algorithm": "ED25519",
        "failures": [],
    }


CONSENT_SCOPE_KEYS = (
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
# Keys that a plain Owner attestation never contains. Their total absence means
# no slot-scoped reach was granted (the current steady state).
CONSENT_SCOPE_MARKER_KEYS = (
    "slot_ids",
    "per_slot_sha256",
    "per_slot_thumbnail_sha256",
    "max_uploads",
    "not_before_utc",
    "authorization_id",
    "delete_authorized",
    "wipe_authorized",
    "cross_pillar_assets",
)
CONSENT_SCOPE_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CONSENT_SCOPE_CHANNEL_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
CONSENT_SCOPE_SHA_RE = re.compile(r"^[a-f0-9]{64}$")
MAX_CONSENT_SCOPE_BYTES = 64 * 1024


def evaluate_publish_consent_scope(
    attestation_doc: dict[str, Any] | None,
    *,
    root: Path = ROOT,
    slot_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """PHASE 1: decide whether a verified Owner attestation reaches ONE slot.

    The Ed25519 gate only proves the Owner signed *some* document. This function
    decides reach: which slot, which exact asset bytes, until when. It is
    default-deny, makes no network call, and never uploads, deletes or wipes.

    Returns ``may_publish`` True only when an unexpired, correctly-scoped
    authorization covers the requested slot with hashes matching the locked
    schedule. An attestation signed for a different slot, or an expired one,
    yields False.
    """
    report: dict[str, Any] = {
        "schema": "ch1-publish-consent-scope-v1",
        "phase": "PHASE_1_DRY_RUN_ONLY",
        "may_publish": False,
        "state": "CONSENT_SCOPE_UNCONFIGURED",
        "upload_executed": False,
        "delete_capable": False,
        "network_call_executed": False,
        "failures": [],
    }
    failures: list[str] = report["failures"]
    if attestation_doc is None:
        failures.append("owner_attestation_absent")
        return report
    if not isinstance(attestation_doc, dict):
        failures.append("owner_attestation_not_object")
        return report

    # An attestation may omit the scope block entirely: that is the current
    # steady state and it must NOT grant reach.
    if not any(key in attestation_doc for key in CONSENT_SCOPE_MARKER_KEYS):
        report["state"] = "CONSENT_SCOPE_ABSENT_NO_PUBLISH_REACH"
        failures.append("no_slot_scoped_authorization_granted")
        return report

    for key in CONSENT_SCOPE_KEYS:
        if key not in attestation_doc:
            failures.append(f"consent_scope_field_missing:{key}")
    if failures:
        report["state"] = "CONSENT_SCOPE_INCOMPLETE"
        return report

    if attestation_doc.get("trading_finance_access") is not False:
        failures.append("consent_trading_isolation_breached")
    if attestation_doc.get("delete_authorized") is not False:
        failures.append("consent_delete_forbidden")
    if attestation_doc.get("wipe_authorized") is not False:
        failures.append("consent_wipe_forbidden")
    if attestation_doc.get("cross_pillar_assets") is not False:
        failures.append("consent_cross_pillar_mix_forbidden")
    if not CONSENT_SCOPE_CHANNEL_RE.fullmatch(str(attestation_doc.get("channel_id") or "")):
        failures.append("consent_channel_id_missing_or_malformed")

    def _utc(value: Any) -> datetime | None:
        if not isinstance(value, str) or not CONSENT_SCOPE_TIME_RE.fullmatch(value):
            return None
        try:
            return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    current = now or datetime.now(timezone.utc)
    not_before = _utc(attestation_doc.get("not_before_utc"))
    expires_at = _utc(attestation_doc.get("expires_at_utc"))
    if not_before is None or expires_at is None:
        failures.append("consent_validity_window_invalid")
    else:
        if current < not_before:
            failures.append("consent_not_yet_valid")
        if current >= expires_at:
            failures.append("consent_expired")
        if expires_at <= not_before:
            failures.append("consent_window_inverted")

    slot_ids = attestation_doc.get("slot_ids")
    if not isinstance(slot_ids, list) or not all(isinstance(s, str) for s in slot_ids):
        failures.append("consent_slot_scope_invalid")
        slot_ids = []
    if slot_id is None:
        failures.append("consent_target_slot_missing")
    elif slot_id not in slot_ids:
        failures.append("consent_slot_not_authorized")

    max_uploads = attestation_doc.get("max_uploads")
    if type(max_uploads) is not int or not 1 <= max_uploads <= 100:
        failures.append("consent_max_uploads_invalid")

    try:
        schedule = _load_json(root / "config" / "ch1-youtube-launch-schedule.json")
    except (OSError, ValueError, json.JSONDecodeError):
        report["state"] = "CONSENT_SCOPE_SCHEDULE_UNREADABLE"
        failures.append("ch1_launch_schedule_unreadable")
        return report
    slots = {
        item.get("slot_id"): item
        for item in schedule.get("slots", [])
        if isinstance(item, dict)
    }
    slot_doc = slots.get(slot_id) if slot_id else None
    if slot_id and slot_doc is None:
        failures.append("consent_slot_unknown")

    video_map = attestation_doc.get("per_slot_sha256")
    thumb_map = attestation_doc.get("per_slot_thumbnail_sha256")
    if not isinstance(video_map, dict) or not isinstance(thumb_map, dict):
        failures.append("consent_hash_map_invalid")
    elif slot_id and slot_doc is not None:
        expected_video = video_map.get(slot_id)
        expected_thumb = thumb_map.get(slot_id)
        if not isinstance(expected_video, str) or not CONSENT_SCOPE_SHA_RE.fullmatch(expected_video):
            failures.append("consent_slot_video_hash_missing")
        elif expected_video != slot_doc.get("sha256"):
            failures.append("consent_video_hash_differs_from_locked_schedule")
        if not isinstance(expected_thumb, str) or not CONSENT_SCOPE_SHA_RE.fullmatch(expected_thumb):
            failures.append("consent_slot_thumbnail_hash_missing")
        else:
            locked_thumb = (slot_doc.get("v3_thumbnail") or {}).get("sha256")
            if expected_thumb != locked_thumb:
                failures.append("consent_thumbnail_hash_differs_from_locked_schedule")

    if failures:
        report["state"] = "CONSENT_SCOPE_BLOCKED"
        return report

    report["may_publish"] = True
    report["state"] = "CONSENT_SCOPE_VERIFIED_DRY_RUN"
    report["slot_id"] = slot_id
    report["authorization_id"] = attestation_doc.get("authorization_id")
    report["expires_at_utc"] = attestation_doc.get("expires_at_utc")
    report["truth"] = (
        "Dry-run scope evaluation only. Proves an Owner-signed attestation reaches this "
        "exact slot with matching asset hashes. Performs no upload, deletion, wipe, or "
        "network call. The publish executor is deliberately not implemented in Phase 1."
    )
    return report


def evaluate_dead_man_switch(
    root: Path = ROOT,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Zero-trust local dead-man switch watching kill-switches & unauthorized hooks."""
    source_env = os.environ if env is None else env
    reasons: list[str] = []
    stop_flag = source_env.get("CONTROL_PLANE_STOP", "").strip().lower()
    if stop_flag in ("1", "true", "yes", "stop"):
        reasons.append("env_control_plane_stop")
    for name in ("STOP", "PAUSE.flag"):
        if os.path.lexists(root / name):
            reasons.append(f"file_kill_switch:{name}")
    for var in UNAUTHORIZED_ENV_HOOKS:
        val = source_env.get(var, "").strip().lower()
        if val in ("1", "true", "yes", "on", "enable", "enabled"):
            reasons.append(f"unauthorized_env_hook:{var}")
    triggered = bool(reasons)
    return {
        "triggered": triggered,
        "state": "DEAD_MAN_LOCKED" if triggered else "ARMED_MONITORING",
        "reasons": reasons,
        "live_token_revocation_executed": False,
        "external_alert_delivered": False,
        "zero_touch_youtube_push_enabled": False,
        "truth": (
            "Local fail-closed watchdog only. Halts with exit code 2 on kill-switch or "
            "unauthorized write hook; no live OAuth tokens or external alert channels exist here."
        ),
    }


def append_ledger_entry(
    ledger_path: Path,
    event: dict[str, Any],
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Thread-safely append a tamper-evident SHA-256 hash-chained read-only audit record.

    Verifies full existing chain integrity before appending; refuses tampered ledgers
    or paths inside the repository tree.
    """
    target = _ensure_outside_repo(ledger_path, root) if root is not None else ledger_path
    if target.is_symlink():
        raise LedgerIntegrityError("refusing symlink ledger path")
    with _LEDGER_LOCK:
        prev_hash = GENESIS_LEDGER_HASH
        seq = 0
        if target.exists():
            chain_ok, failures = verify_ledger_chain(target)
            if not chain_ok:
                raise LedgerIntegrityError(f"existing_ledger_tampered:{','.join(failures)}")
            lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if lines:
                last = json.loads(lines[-1])
                prev_hash = str(last.get("entry_hash", ""))
                seq = int(last.get("seq", 0))
        payload = {
            "seq": seq + 1,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "prev_hash": prev_hash,
            "event": event,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload["entry_hash"] = hashlib.sha256(canonical).hexdigest()
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return payload


def verify_ledger_chain(ledger_path: Path) -> tuple[bool, list[str]]:
    """Verify full SHA-256 chain integrity of a local offline audit ledger."""
    if ledger_path.is_symlink() or not ledger_path.is_file():
        return False, ["ledger_missing_or_unsafe"]
    lines = [ln for ln in ledger_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return False, ["ledger_empty"]
    expected_prev = GENESIS_LEDGER_HASH
    failures: list[str] = []
    for idx, raw in enumerate(lines, start=1):
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            failures.append(f"malformed_json_line_{idx}")
            continue
        if entry.get("seq") != idx:
            failures.append(f"sequence_gap_line_{idx}")
        if entry.get("prev_hash") != expected_prev:
            failures.append(f"prev_hash_mismatch_line_{idx}")
        recorded_hash = entry.get("entry_hash")
        check_obj = {k: v for k, v in entry.items() if k != "entry_hash"}
        canonical = json.dumps(check_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
        actual_hash = hashlib.sha256(canonical).hexdigest()
        if recorded_hash != actual_hash:
            failures.append(f"entry_hash_tampered_line_{idx}")
        expected_prev = str(recorded_hash)
    return not failures, failures


def _read_text_nofollow(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or unsafe regular file: {path.name}")
    return path.read_text(encoding="utf-8")


def _load_json(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or unsafe regular file: {path.name}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object: {path.name}")
    return data


def _sha256_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or unsafe script file: {path.name}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe_ch1(root: Path = ROOT) -> dict[str, Any]:
    """Read-only CH1 readiness probe (never touches CH2 files or publishes)."""
    failures: list[str] = []
    pinned_assets = 0
    try:
        assets_doc = _load_json(root / CH1_ASSETS_REL)
        if assets_doc.get("channel") != "CH1":
            failures.append("ch1_channel_mismatch")
        assets = assets_doc.get("assets")
        if not isinstance(assets, list) or len(assets) != 6:
            failures.append("ch1_expected_6_pinned_assets")
        else:
            keys = {item.get("key") for item in assets if isinstance(item, dict)}
            if len(keys) != 6:
                failures.append("ch1_duplicate_asset_keys")
            pinned_assets = len(assets)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch1_assets_error:{type(exc).__name__}")

    try:
        control_doc = _load_json(root / CH1_CONTROL_REL)
        if control_doc.get("allow_publish") is True or control_doc.get("publish_authorized") is True:
            failures.append("ch1_publish_lock_breached")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch1_control_error:{type(exc).__name__}")

    schedule_path = root / CH1_LAUNCH_SCHEDULE_REL
    slots_claimed_true: list[str] = []
    if schedule_path.exists() or schedule_path.is_symlink():
        try:
            sched_doc = _load_json(schedule_path)
            guard = sched_doc.get("lifetime_guardrails")
            channel = sched_doc.get("channel")
            vision = sched_doc.get("vision_and_retention_rules")
            # FILE 04 Section E4 (RULE 9/33): the static publish_authorized=false
            # lock is deleted and publish authority is now gate-derived per slot.
            # This worker is a read-only monitor and never verifies Owner consent,
            # so it requires the gate-derived authority marker, rejects any static
            # self-claim in its place, and reports (never enforces) per-slot claims.
            if not isinstance(guard, dict) or guard.get("publish_authority") != "gate_derived_per_slot":
                failures.append("ch1_schedule_publish_authority_drift")
            if isinstance(guard, dict) and guard.get("publish_authorized") not in (None, False):
                failures.append("ch1_schedule_publish_overclaim")
            slots = sched_doc.get("slots")
            slots_claimed_true = sorted(
                str(s.get("slot_id")) for s in (slots if isinstance(slots, list) else [])
                if isinstance(s, dict) and s.get("publish_authorized") is True
            )
            if not isinstance(guard, dict) or guard.get("automated_direct_youtube_push_allowed") is not False:
                failures.append("ch1_schedule_direct_push_lock_breached")
            # Owner order 2026-11-24: private/scheduled automation is allowed
            # after gate pass; PUBLIC go-live is always a manual Owner action.
            if not isinstance(guard, dict) or guard.get("public_go_live_manual") is not True:
                failures.append("ch1_schedule_public_go_live_lock_breached")
            if not isinstance(guard, dict) or guard.get("delete_existing_videos_allowed") is not False:
                failures.append("ch1_schedule_delete_lock_breached")
            if (
                not isinstance(channel, dict)
                or channel.get("dubbing_allowed") is not False
                or not isinstance(vision, dict)
                or vision.get("english_only_no_dubbing") is not True
            ):
                failures.append("ch1_schedule_english_only_drift")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"ch1_schedule_error:{type(exc).__name__}")

    return {
        "pillar": "youtube_ch1",
        "ok": not failures,
        "state": "MONITORING_READY_PUBLISH_LOCKED" if not failures else "BLOCKED",
        "pinned_assets": pinned_assets,
        # The worker never verifies Owner consent, so it never claims publish
        # authority; the upload gate derives it per slot (FILE 04 Section E4).
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "slot_publish_claimed": slots_claimed_true,
        "slot_authorization_note": (
            "read-only monitor: per-slot publish authority is derived at the upload "
            "gate from Ed25519 Owner consent; this worker never publishes"
        ),
        "failures": failures,
    }


def probe_ch2(root: Path = ROOT) -> dict[str, Any]:
    """Read-only CH2 readiness probe (never touches CH1 files or publishes)."""
    failures: list[str] = []
    episode = None
    rights_categories = 0
    try:
        sel = _load_json(root / CH2_SELECTION_REL)
        episode = sel.get("episode")
        boundaries = sel.get("boundaries")
        if not isinstance(boundaries, dict) or boundaries.get("authorizes_publish") is not False:
            failures.append("ch2_publish_boundary_drift")
        if not isinstance(boundaries, dict) or boundaries.get("claims_release_ready") is not False:
            failures.append("ch2_release_boundary_drift")
        script_rel = sel.get("active_script")
        expected_sha = sel.get("active_script_sha256")
        if not isinstance(script_rel, str) or not isinstance(expected_sha, str):
            failures.append("ch2_active_script_pin_missing")
        else:
            actual_sha = _sha256_file(root / script_rel)
            if actual_sha != expected_sha:
                failures.append("ch2_active_script_sha_mismatch")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch2_selection_error:{type(exc).__name__}")

    try:
        intake = _load_json(root / CH2_INTAKE_REL)
        cats = intake.get("categories")
        if not isinstance(cats, list) or len(cats) != 6:
            failures.append("ch2_rights_categories_drift")
        else:
            rights_categories = len(cats)
        if intake.get("process_state") != "GREEN_100_RIGHTS_INTAKE_ROUTING_READY":
            failures.append("ch2_rights_intake_state_drift")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch2_intake_error:{type(exc).__name__}")

    try:
        rights = _load_json(root / CH2_RIGHTS_REL)
        if not isinstance(rights, dict):
            failures.append("ch2_rights_contract_invalid")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch2_rights_contract_error:{type(exc).__name__}")

    return {
        "pillar": "youtube_ch2",
        "ok": not failures,
        "state": "MONITORING_READY_PUBLISH_LOCKED" if not failures else "BLOCKED",
        "episode": episode,
        "rights_categories": rights_categories,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "failures": failures,
    }


def probe_agent_inspector(root: Path = ROOT, voice_qc_path: Path | None = None) -> dict[str, Any]:
    """24/7 read-only fail-closed anti-tamper & anti-cheating inspector for all 34 agents.

    Audits 22 creative agents + 12 runtime agents without creating any self-approving
    super-agent:
      - Always checks scoped receipt contract integrity when present.
      - Whenever any full-repo governance file is present, requires all five governance
        files to exist and pass: exact 22 creative + 12 runtime roster match, Chief
        Film/Animation Director Triad (showrunner, cinematic_director, animation_director),
        5-Agent Voice QC Squad, mandatory independent dissenters & runtime guardians
        intact, zero retired-family ghosts, zero fake execution/reference scores,
        release_ready=False, and voice lock intact.
      - Audits strict CH2 voice anti-similarity, studio polish, and multi-emotion
        direction contract when configured via outside-repo --voice-qc-path or
        repo-local voice-emotion-direction.json.
    """
    failures: list[str] = []
    verified_creative = 0
    verified_runtime = 0
    full_suite_checked = False
    director_triad_intact = False
    voice_qc_squad_intact = False

    receipt_path = root / CH2_RECEIPT_CONTRACT_REL
    if receipt_path.exists() or receipt_path.is_symlink():
        try:
            rc = _load_json(receipt_path)
            if rc.get("release_requires_all") is not True:
                failures.append("receipt_contract_release_requires_all_breach")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"receipt_contract_error:{type(exc).__name__}")

    suite_rels = (
        CH2_CREATIVE_AGENTS_REL,
        AGENT_REGISTRY_REL,
        CH2_TEAM_ACCOUNTABILITY_REL,
        CH2_REALITY_BOARD_REL,
        CH2_REF_LEDGER_REL,
    )
    any_suite_present = any((root / rel).exists() or (root / rel).is_symlink() for rel in suite_rels)
    if any_suite_present:
        full_suite_checked = True
        try:
            agents_doc = _load_json(root / CH2_CREATIVE_AGENTS_REL)
            registry_doc = _load_json(root / AGENT_REGISTRY_REL)
            accountability_doc = _load_json(root / CH2_TEAM_ACCOUNTABILITY_REL)
            board_doc = _load_json(root / CH2_REALITY_BOARD_REL)
            ledger_doc = _load_json(root / CH2_REF_LEDGER_REL)

            raw_agents = agents_doc.get("agents")
            expected_creative = registry_doc.get("creative_agents")
            expected_runtime = registry_doc.get("runtime_agents")
            retired_families = {
                str(r).strip().lower()
                for r in (registry_doc.get("retired_families") or [])
                if isinstance(r, str) and r.strip()
            }

            if not isinstance(raw_agents, list) or not isinstance(expected_creative, list):
                failures.append("agent_roster_malformed")
            else:
                actual_ids: list[str] = []
                for row in raw_agents:
                    if (
                        not isinstance(row, dict)
                        or not isinstance(row.get("id"), str)
                        or not row["id"].strip()
                        or not isinstance(row.get("owns"), str)
                        or not row["owns"].strip()
                        or not row.get("must_produce")
                    ):
                        failures.append("agent_entry_incomplete")
                        continue
                    actual_ids.append(row["id"])
                if len(actual_ids) != len(set(actual_ids)):
                    failures.append("duplicate_agent_ids")
                if sorted(actual_ids) != sorted(expected_creative) or len(actual_ids) != 22:
                    failures.append("agent_registry_roster_mismatch")
                else:
                    verified_creative = len(actual_ids)

                actual_set = set(actual_ids)
                if not REQUIRED_DISSENTERS.issubset(actual_set):
                    failures.append("mandatory_dissenter_removed_from_agents")
                if not REQUIRED_CHIEF_DIRECTOR_TRIAD.issubset(actual_set):
                    failures.append("chief_director_triad_removed_from_agents")
                else:
                    director_triad_intact = True
                if not REQUIRED_VOICE_QC_SQUAD.issubset(actual_set):
                    failures.append("voice_qc_squad_removed_from_agents")
                else:
                    voice_qc_squad_intact = True
                if any(aid.lower() in retired_families for aid in actual_ids):
                    failures.append("retired_family_smuggled_into_creative_agents")

            if not isinstance(expected_runtime, list) or len(expected_runtime) != 12 or len(set(expected_runtime)) != 12:
                failures.append("runtime_agent_roster_mismatch")
            else:
                runtime_set = set(expected_runtime)
                if not REQUIRED_RUNTIME_GUARDIANS.issubset(runtime_set):
                    failures.append("mandatory_runtime_guardian_removed")
                if any(str(rid).lower() in retired_families for rid in expected_runtime):
                    failures.append("retired_family_smuggled_into_runtime_agents")
                mod_path = root / RUNTIME_AGENTS_MODULE_REL
                if mod_path.is_file() and not mod_path.is_symlink():
                    mod_text = mod_path.read_text(encoding="utf-8")
                    missing_defs = [rid for rid in expected_runtime if f"def {rid}(" not in mod_text]
                    if missing_defs:
                        failures.append("runtime_agent_definition_missing")
                    else:
                        verified_runtime = len(expected_runtime)
                else:
                    verified_runtime = len(expected_runtime)

            dimensions = accountability_doc.get("task_scorecard_100")
            if not isinstance(dimensions, dict) or sum(dimensions.values()) != 100:
                failures.append("task_scorecard_math_breach")

            mandatory_roles = set(accountability_doc.get("mandatory_final_roles") or [])
            if not REQUIRED_DISSENTERS.issubset(mandatory_roles):
                failures.append("mandatory_dissenter_removed_from_accountability")

            board_members = set(board_doc.get("independence", {}).get("members") or [])
            if not REQUIRED_DISSENTERS.issubset(board_members):
                failures.append("mandatory_dissenter_removed_from_board")

            if board_doc.get("release_ready") is not False:
                failures.append("unauthorized_release_ready_claim")

            if accountability_doc.get("current_execution_score") is not None:
                failures.append("forged_execution_score_without_receipts")

            cap = ledger_doc.get("evidence_cap")
            entries = ledger_doc.get("entries")
            if not isinstance(cap, int) or not isinstance(entries, list):
                failures.append("reference_ledger_malformed")
            else:
                for entry in entries:
                    if not isinstance(entry, dict) or not isinstance(entry.get("scores"), dict):
                        failures.append("reference_entry_malformed")
                        continue
                    score_sum = sum(entry["scores"].values())
                    if entry.get("raw_score") != score_sum:
                        failures.append(f"reference_raw_score_tampered:{entry.get('id', 'unknown')}")
                    if entry.get("reported_score") != min(score_sum, cap):
                        failures.append(f"reference_score_cap_breached:{entry.get('id', 'unknown')}")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"agent_governance_error:{type(exc).__name__}")

    voice_lock_path = root / CH2_VOICE_LOCK_REL
    if voice_lock_path.exists() or voice_lock_path.is_symlink():
        try:
            vlock = _load_json(voice_lock_path)
            bounds = vlock.get("boundaries")
            if not isinstance(bounds, dict):
                failures.append("voice_lock_boundaries_missing")
            else:
                if bounds.get("authorizes_external_publish") is not False:
                    failures.append("voice_lock_publish_breach")
                if bounds.get("claims_release_ready") is not False:
                    failures.append("voice_lock_release_claim_breach")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"voice_lock_error:{type(exc).__name__}")

    voice_emotion_target: Path | None = None
    if voice_qc_path is not None:
        try:
            voice_emotion_target = _ensure_outside_repo(voice_qc_path, root)
        except ValueError as exc:
            failures.append(f"voice_qc_path_invalid:{exc}")
    else:
        repo_ve = root / CH2_VOICE_EMOTION_REL
        if repo_ve.exists() or repo_ve.is_symlink():
            voice_emotion_target = repo_ve

    strict_voice_qc_verified = False
    if voice_emotion_target is not None:
        try:
            if voice_emotion_target.is_symlink() or not voice_emotion_target.is_file():
                failures.append("voice_emotion_contract_missing_or_symlink")
            else:
                ved = _load_json(voice_emotion_target)
                th = ved.get("strict_thresholds")
                profs = ved.get("character_profiles")
                ebounds = ved.get("boundaries")
                if not isinstance(th, dict) or not isinstance(profs, dict) or not isinstance(ebounds, dict):
                    failures.append("voice_emotion_contract_malformed")
                else:
                    if float(th.get("min_pairwise_f0_gap_hz", 0)) < 20.0:
                        failures.append("voice_anti_similarity_f0_weakened")
                    if float(th.get("min_pairwise_formant_distance", 0)) < 0.22:
                        failures.append("voice_anti_similarity_formant_weakened")
                    if float(th.get("min_emotion_f0_iqr_hz", 22.0)) < 22.0:
                        failures.append("voice_emotion_iqr_weakened")
                    if int(th.get("min_emotion_modes_per_lead", 0)) < 4:
                        failures.append("voice_emotion_diversity_weakened")
                    if int(th.get("min_sample_rate_hz", 44100)) < 44100:
                        failures.append("voice_sample_rate_weakened")
                    if float(th.get("max_true_peak_dbtp", -0.9)) > -0.9:
                        failures.append("voice_true_peak_weakened")
                    if float(th.get("max_noise_floor_db", -48.0)) > -48.0:
                        failures.append("voice_noise_floor_weakened")
                    if th.get("zero_voice_id_overlap") is not True:
                        failures.append("voice_zero_overlap_disabled")
                    forbidden_v = set(th.get("forbidden_cross_pillar_voices", []))
                    if "voice-02" not in forbidden_v:
                        failures.append("voice_ch1_isolation_missing")
                    seen_v: set[str] = set()
                    for cname, cprof in profs.items():
                        for vid in cprof.get("shortlisted_voice_ids", []):
                            if vid in forbidden_v:
                                failures.append(f"voice_cross_pillar_breach:{cname}:{vid}")
                            if vid in seen_v:
                                failures.append(f"voice_overlap_breach:{cname}:{vid}")
                            seen_v.add(vid)
                    if any(v is not False for v in ebounds.values()):
                        failures.append("voice_emotion_boundary_breach")
                    if not any(f.startswith("voice_") for f in failures):
                        strict_voice_qc_verified = True
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"voice_emotion_error:{type(exc).__name__}")

    ok = not failures
    total_verified = verified_creative + verified_runtime
    if not ok:
        state = "INSPECTOR_BREACH_DETECTED"
    elif full_suite_checked:
        state = "ALL_34_AGENTS_LOYAL_VERIFIED"
    else:
        state = "SCOPED_GOVERNANCE_VERIFIED"

    return {
        "inspector": "LOYAL_34_AGENT_WATCHDOG",
        "ok": ok,
        "state": state,
        "full_suite_checked": full_suite_checked,
        "verified_creative_agents": verified_creative,
        "verified_runtime_agents": verified_runtime,
        "verified_agents": total_verified,
        "chief_director_triad": sorted(REQUIRED_CHIEF_DIRECTOR_TRIAD),
        "director_triad_intact": ok and (full_suite_checked is False or director_triad_intact),
        "voice_qc_squad_intact": ok and (full_suite_checked is False or voice_qc_squad_intact),
        "required_dissenters_intact": ok and (full_suite_checked is False or verified_creative == 22),
        "required_runtime_guardians_intact": ok and (full_suite_checked is False or verified_runtime == 12),
        "strict_voice_qc_verified": strict_voice_qc_verified,
        "owner_final_clip_gate": True,
        "self_approving_super_agent": False,
        "publish_authorized": False,
        "failures": failures,
    }


def probe_laptop_sovereign_posture(root: Path = ROOT) -> dict[str, Any]:
    """Fail-closed verifier for Laptop Bridge, TRINETRA VAJRA, Key-Finder hold, and Wipe lock.

    Never connects to a laptop, never reads real drives, and never unlocks any vault.
    In full-repo checkouts it enforces every zero-backdoor / exclusion / hold boundary;
    in sparse container builds it reports honest non-access without overclaiming.
    """
    failures: list[str] = []
    bridge_path = root / LAPTOP_BRIDGE_CONTRACT_REL
    trinetra_path = root / TRINETRA_CONTRACT_REL
    wipe_path = root / LAPTOP_WIPE_CONTRACT_REL
    keyfinder_path = root / LAPTOP_KEY_FINDER_REL

    any_present = any(
        p.exists() or p.is_symlink()
        for p in (bridge_path, trinetra_path, wipe_path, keyfinder_path)
    )
    if not any_present:
        return {
            "ok": True,
            "state": "SPARSE_CONTAINER_NO_LAPTOP_ACCESS",
            "bridge_contract_verified": False,
            "trinetra_vajra_verified": False,
            "key_finder_hold_intact": False,
            "wipe_lock_intact": False,
            "remote_laptop_access_available": False,
            "vault_passphrase_collected": False,
            "failures": [],
        }

    bridge_ok = False
    if bridge_path.exists() or bridge_path.is_symlink():
        try:
            bc = _load_json(bridge_path)
            rd = bc.get("readiness") or {}
            cm = bc.get("connection_model") or {}
            df = bc.get("default_capability") or {}
            sup = bc.get("superseded_paths") or {}
            if rd.get("contract_process_completion") != 100 or rd.get("live_bridge_readiness") != 0:
                failures.append("laptop_bridge_readiness_drift")
            for k in ("device_agent_installed", "remote_laptop_access_available"):
                if rd.get(k) is not False:
                    failures.append(f"laptop_bridge_unproved_live:{k}")
            for k in (
                "device_initiated_outbound_only",
                "short_lived_session_credentials",
                "device_generated_identity_required",
                "command_allowlist_required",
                "owner_visible_kill_switch_required",
            ):
                if cm.get(k) is not True:
                    failures.append(f"laptop_bridge_control_missing:{k}")
            for k in (
                "inbound_listener",
                "open_router_port",
                "arbitrary_remote_shell",
                "unattended_permanent_session",
                "owner_passphrase_used_as_bridge_credential",
                "owner_passphrase_collected_by_chat_or_cloud",
            ):
                if cm.get(k) is not False:
                    failures.append(f"laptop_bridge_backdoor_enabled:{k}")
            if df.get("opens_encrypted_vaults") is not False or df.get("requests_vault_passphrase") is not False:
                failures.append("laptop_bridge_vault_access_enabled")
            excl = " ".join(str(x) for x in (bc.get("always_excluded") or [])).casefold()
            for req in ("trading", "finance", "khattri"):
                if req not in excl:
                    failures.append(f"laptop_bridge_exclusion_missing:{req}")
            if any(v is not False for v in sup.values()):
                failures.append("laptop_bridge_superseded_bypass_enabled")
            bridge_ok = not any(f.startswith("laptop_bridge_") for f in failures)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"laptop_bridge_error:{type(exc).__name__}")

    trinetra_ok = False
    if trinetra_path.exists() or trinetra_path.is_symlink():
        try:
            tc = _load_json(trinetra_path)
            if tc.get("state") != "DESIGNED_NOT_DEPLOYED":
                failures.append("trinetra_state_inflated")
            roots = tc.get("trust_roots") or {}
            if set(roots) != {"eye_1_phone", "eye_2_laptop", "eye_3_recovery"}:
                failures.append("trinetra_trust_roots_drift")
            bkp = tc.get("backup_standard") or {}
            if bkp.get("formula") != "3-2-1-1-0":
                failures.append("trinetra_backup_standard_drift")
            bnds = tc.get("boundaries") or {}
            if not bnds or any(v is not False for v in bnds.values()):
                failures.append("trinetra_live_capability_enabled")
            trinetra_ok = not any(f.startswith("trinetra_") for f in failures)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"trinetra_error:{type(exc).__name__}")

    wipe_ok = False
    if wipe_path.exists() or wipe_path.is_symlink():
        try:
            wc = _load_json(wipe_path)
            wb = wc.get("boundaries") or {}
            if wb.get("wipe_authorized_now") is not False or wb.get("contains_wipe_command") is not False:
                failures.append("laptop_wipe_lock_breached")
            else:
                wipe_ok = True
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"laptop_wipe_error:{type(exc).__name__}")

    keyfinder_ok = False
    if keyfinder_path.exists() or keyfinder_path.is_symlink():
        try:
            src = _read_text_nofollow(keyfinder_path)
            if "REAL_LAPTOP_SCAN_HELD = True" not in src:
                failures.append("key_finder_hold_bypassed")
            src_low = src.casefold()
            for token in ("trading", "finance", "khattrihere", "cryptomator", "vault"):
                if f'"{token}"' not in src_low:
                    failures.append(f"key_finder_exclusion_missing:{token}")
            keyfinder_ok = not any(f.startswith("key_finder_") for f in failures)
        except (OSError, ValueError) as exc:
            failures.append(f"key_finder_error:{type(exc).__name__}")

    ok = not failures
    return {
        "ok": ok,
        "state": (
            "SOVEREIGN_LAPTOP_POSTURE_VERIFIED_NO_REMOTE_BACKDOOR"
            if ok
            else "LAPTOP_SOVEREIGN_GUARD_BREACH"
        ),
        "bridge_contract_verified": bridge_ok,
        "trinetra_vajra_verified": trinetra_ok,
        "key_finder_hold_intact": keyfinder_ok,
        "wipe_lock_intact": wipe_ok,
        "remote_laptop_access_available": False,
        "vault_passphrase_collected": False,
        "failures": failures,
    }


def probe_kingdom_blind_inspector(
    root: Path = ROOT,
    blind_manifest_path: Path | None = None,
    owner_identity: dict[str, Any] | None = None,
    owner_attestation_path: Path | None = None,
) -> dict[str, Any]:
    """Fail-closed verifier for the Owner-Signed Blind Laptop Inspector Loop.

    Never connects remotely to any laptop, never reads file contents, and never opens vaults.
    Verifies any outside-repo metadata-only blind laptop manifest (strictly excluding trading,
    finance, KHATTRI, Cryptomator, and vault zones + secret markers) and cryptographically
    binds its SHA-256 to the Owner's Ed25519 signed attestation when present.
    """
    owner_verified = bool(owner_identity and owner_identity.get("owner_verified"))
    if blind_manifest_path is None:
        return {
            "ok": True,
            "configured": False,
            "state": (
                "BLIND_INSPECTOR_OWNER_SIGNED_AWAITING_MANIFEST"
                if owner_verified
                else "BLIND_INSPECTOR_ARMED_AWAITING_OWNER_SIGN"
            ),
            "blind_mode_enforced": True,
            "zero_content_read_enforced": True,
            "remote_laptop_access_available": False,
            "manifest_verified": False,
            "owner_signature_bound": owner_verified,
            "folder_count": 0,
            "protected_zones_excluded": list(BLIND_FORBIDDEN_ZONES),
            "failures": [],
        }

    failures: list[str] = []
    folder_count = 0
    manifest_sha256 = ""
    bound_to_attestation = False

    try:
        mpath = _ensure_outside_repo(blind_manifest_path, root)
        if mpath.is_symlink() or not mpath.is_file():
            raise ValueError("blind_manifest_missing_or_symlink")
        raw_bytes = mpath.read_bytes()
        if not raw_bytes or len(raw_bytes) > MAX_BLIND_MANIFEST_BYTES:
            raise ValueError("blind_manifest_size_invalid")
        manifest_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        raw_text = raw_bytes.decode("utf-8")
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "configured": True,
            "state": "BLIND_MANIFEST_REJECTED",
            "blind_mode_enforced": True,
            "zero_content_read_enforced": True,
            "remote_laptop_access_available": False,
            "manifest_verified": False,
            "owner_signature_bound": False,
            "folder_count": 0,
            "protected_zones_excluded": list(BLIND_FORBIDDEN_ZONES),
            "failures": [str(exc)],
        }

    raw_low = raw_text.casefold()
    for marker in BLIND_FORBIDDEN_SECRET_MARKERS:
        if marker.casefold() in raw_low:
            failures.append(f"blind_manifest_secret_leak:{marker}")

    try:
        doc = json.loads(raw_text)
        if not isinstance(doc, dict):
            failures.append("blind_manifest_not_json_object")
            doc = {}
    except json.JSONDecodeError:
        failures.append("blind_manifest_invalid_json")
        doc = {}

    if doc:
        if doc.get("schema") != "khattri-blind-laptop-manifest-v1":
            failures.append("blind_manifest_schema_mismatch")
        if doc.get("blind_mode") is not True:
            failures.append("blind_mode_not_true")
        if doc.get("zero_file_content_read") is not True:
            failures.append("zero_file_content_read_not_true")
        if doc.get("remote_execution_enabled") is not False:
            failures.append("remote_execution_not_false")
        if doc.get("vault_opened") is not False:
            failures.append("vault_opened_not_false")
        drives = doc.get("drives_checked")
        if not isinstance(drives, list) or not all(isinstance(d, str) and d.strip() for d in drives):
            failures.append("blind_manifest_drives_invalid")
        folders = doc.get("important_folders")
        if not isinstance(folders, list):
            failures.append("blind_manifest_folders_invalid")
        else:
            folder_count = len(folders)
            for idx, item in enumerate(folders):
                if not isinstance(item, dict):
                    failures.append(f"blind_folder_entry_invalid:{idx}")
                    continue
                if "content" in item or "file_bytes" in item or "secret" in item:
                    failures.append(f"blind_folder_content_forbidden:{idx}")
                combined = " ".join(str(v) for v in item.values()).casefold()
                for zone in BLIND_FORBIDDEN_ZONES:
                    if zone in combined:
                        failures.append(f"blind_manifest_protected_zone_breach:{zone}")

    if owner_verified and owner_attestation_path is not None:
        try:
            att_path = _ensure_outside_repo(owner_attestation_path, root)
            att_doc = _load_json(att_path)
            pinned_hash = att_doc.get("blind_manifest_sha256")
            if pinned_hash is not None:
                if not isinstance(pinned_hash, str) or pinned_hash.lower() != manifest_sha256.lower():
                    failures.append("blind_manifest_signature_hash_mismatch")
                else:
                    bound_to_attestation = True
            else:
                failures.append("blind_manifest_signature_hash_missing")
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            failures.append(f"blind_attestation_bind_error:{type(exc).__name__}")

    ok = not failures
    if not ok:
        state = "BLIND_INSPECTOR_BREACH_HALTED"
    elif owner_verified and bound_to_attestation:
        state = "KINGDOM_BLIND_INSPECTOR_BOUND_VERIFIED"
    else:
        state = "BLIND_MANIFEST_VERIFIED_UNSIGNED"

    return {
        "ok": ok,
        "configured": True,
        "state": state,
        "blind_mode_enforced": True,
        "zero_content_read_enforced": True,
        "remote_laptop_access_available": False,
        "manifest_verified": ok,
        "owner_signature_bound": bool(ok and owner_verified and bound_to_attestation),
        "folder_count": folder_count,
        "protected_zones_excluded": list(BLIND_FORBIDDEN_ZONES),
        "failures": failures,
    }


def probe_sovereign_perimeter_shield(
    root: Path,
    ch1: dict[str, Any],
    ch2: dict[str, Any],
    agent_inspector: dict[str, Any],
    laptop_sovereign: dict[str, Any],
    kingdom_blind_inspector: dict[str, Any],
    *,
    ledger_path: Path | None = None,
) -> dict[str, Any]:
    """Unified Outer-Perimeter Legal & Safety Shield keeping Owner friction-free at center.

    Continuously verifies legal YouTube/API boundaries, zero auto-delete/wipe and
    gate-derived publish authority (FILE 04 Section E4), the 9-zone sacred exclusion
    wall, and bounded 24/7 worker resource hygiene without triggering false blocks
    on optional unconfigured owner hooks.
    """
    failures: list[str] = []

    # 1) Continuous legal & YouTube policy compliance lock
    sched_path = root / CH1_LAUNCH_SCHEDULE_REL
    if sched_path.exists() or sched_path.is_symlink():
        try:
            sched = _load_json(sched_path)
            b = sched.get("boundaries") or {}
            # FILE 04 Section E4: the publish false-lock is deleted. Boundaries are
            # now observed facts that must all be false, and must not carry the
            # deleted publish key at all (authority is gate-derived per slot).
            if not b or any(v is not False for v in b.values()) or "publish_authorized" in b:
                failures.append("legal_shield_ch1_boundary_overclaim")
            guard = sched.get("lifetime_guardrails") or {}
            if guard.get("publish_authority") != "gate_derived_per_slot":
                failures.append("legal_shield_ch1_publish_authority_drift")
            if guard.get("publish_authorized") not in (None, False):
                failures.append("legal_shield_ch1_publish_overclaim")
            if guard.get("public_go_live_manual") is not True:
                failures.append("legal_shield_ch1_public_go_live_lock_breached")
            if b.get("permanent_delete_authorized") is not False or b.get("delete_existing_videos") is True:
                failures.append("legal_shield_ch1_delete_lock_breached")
            if b.get("auto_publish_without_oauth") is not False or b.get("auto_upload_enabled") is True:
                failures.append("legal_shield_ch1_auto_upload_breached")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"legal_shield_schedule_error:{type(exc).__name__}")

    integ_path = root / INTEGRATIONS_CONFIG_REL
    if integ_path.exists() or integ_path.is_symlink():
        try:
            integ = _load_json(integ_path)
            yt = integ.get("youtube") or {}
            if yt.get("enabled") is True:
                failures.append("legal_shield_youtube_integration_enabled_without_unlock")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            failures.append(f"legal_shield_integrations_error:{type(exc).__name__}")

    # 2) Outer perimeter alignment across real pillars & sovereign guards
    if not ch1.get("ok"):
        failures.append("perimeter_ch1_guard_attention")
    if not ch2.get("ok"):
        failures.append("perimeter_ch2_guard_attention")
    if not agent_inspector.get("ok"):
        failures.append("perimeter_34_agent_inspector_attention")
    if not laptop_sovereign.get("ok"):
        failures.append("perimeter_laptop_sovereign_attention")
    if not kingdom_blind_inspector.get("ok"):
        failures.append("perimeter_blind_inspector_attention")

    # 3) Real bounded 24/7 worker resource hygiene (honest OS check; zero laptop thermal control claim)
    load_1m: float | None = None
    if hasattr(os, "getloadavg"):
        try:
            load_1m = round(float(os.getloadavg()[0]), 2)
        except OSError:
            load_1m = None
    ledger_bytes = 0
    if ledger_path is not None and ledger_path.is_file() and not ledger_path.is_symlink():
        try:
            ledger_bytes = ledger_path.stat().st_size
            if ledger_bytes > MAX_LEDGER_HYGIENE_BYTES:
                failures.append("worker_ledger_size_cap_exceeded")
        except OSError:
            pass

    ok = not failures
    return {
        "ok": ok,
        "state": "OUTER_SHIELD_GREEN_OWNER_CENTERED" if ok else "OUTER_SHIELD_BREACH_HALTED",
        "owner_friction_mode": "ZERO_FALSE_BLOCKS_OWNER_AT_CENTER",
        "legal_compliance_clean": not any(f.startswith("legal_shield_") for f in failures),
        "sacred_exclusion_zones_count": len(BLIND_FORBIDDEN_ZONES),
        "sacred_exclusion_zones": list(BLIND_FORBIDDEN_ZONES),
        "delete_existing_videos": False,
        "wipe_authorized": False,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "dead_man_advisory_window_hours": DEAD_MAN_ADVISORY_WINDOW_HOURS,
        "dead_man_non_destructive": True,
        "local_laptop_thermal_control": False,
        "worker_load_1m": load_1m,
        "worker_ledger_bytes": ledger_bytes,
        "failures": failures,
    }


def _validate_safe_clean_dir(clean_dir: Path, root: Path) -> Path:
    """Strictly validate an outside-repo disposable scratch directory for safe auto-cleaning."""
    checked = _ensure_outside_repo(clean_dir, root)
    resolved = checked.resolve(strict=False)
    if resolved == resolved.parent:
        raise ValueError("clean_dir_cannot_be_filesystem_root")
    try:
        if resolved == Path.home().resolve():
            raise ValueError("clean_dir_cannot_be_home_root")
    except OSError:
        pass
    if resolved.name.casefold() in AUTO_CLEAN_FORBIDDEN_TARGET_NAMES:
        raise ValueError(f"clean_dir_forbidden_target:{resolved.name.casefold()}")
    full_low = str(resolved).casefold()
    for token in AUTO_CLEAN_FORBIDDEN_PATH_TOKENS:
        if token in full_low:
            raise ValueError(f"clean_dir_sacred_zone_blocked:{token}")
    return checked


def rotate_ledger_if_needed(
    ledger_path: Path,
    *,
    root: Path = ROOT,
    max_bytes: int = LEDGER_AUTO_ROTATE_BYTES,
) -> dict[str, Any]:
    """Archive-only SHA-256-verified ledger rotation so 24/7 ledgers never exhaust disk."""
    target = _ensure_outside_repo(ledger_path, root)
    if target.is_symlink():
        raise LedgerIntegrityError("refusing symlink ledger path")
    if max_bytes <= 0:
        raise ValueError("max_bytes_must_be_positive")
    with _LEDGER_LOCK:
        if not target.exists():
            return {"rotated": False, "archived_name": None, "archived_entries": 0, "current_bytes": 0}
        size = target.stat().st_size
        if size < max_bytes:
            return {"rotated": False, "archived_name": None, "archived_entries": 0, "current_bytes": size}
        chain_ok, failures = verify_ledger_chain(target)
        if not chain_ok:
            raise LedgerIntegrityError(f"existing_ledger_tampered:{','.join(failures)}")
        lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()]
        archived_sha = _stream_sha256(target)
        archive_dir = target.parent / "ledger_archive"
        # The archive directory is a write destination, not merely a path
        # component: refuse symlink redirection before and after mkdir so a
        # hostile pre-existing link cannot move audit evidence elsewhere.
        if archive_dir.is_symlink():
            raise LedgerIntegrityError("refusing symlink ledger archive directory")
        archive_dir.mkdir(parents=True, exist_ok=True)
        if archive_dir.is_symlink() or not archive_dir.is_dir():
            raise LedgerIntegrityError("ledger archive directory is unsafe")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        archive_name = f"{target.stem}-archived-{stamp}-{len(lines)}.jsonl"
        archive_path = archive_dir / archive_name
        suffix_idx = 1
        while archive_path.exists():
            archive_name = f"{target.stem}-archived-{stamp}-{len(lines)}-{suffix_idx}.jsonl"
            archive_path = archive_dir / archive_name
            suffix_idx += 1
        os.replace(target, archive_path)
        payload = {
            "seq": 1,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "prev_hash": GENESIS_LEDGER_HASH,
            "event": {
                "kind": "ledger_auto_rotated_archive_only",
                "archived_name": archive_name,
                "archived_entries": len(lines),
                "archived_sha256": archived_sha,
                "publish_authorized": False,
            },
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload["entry_hash"] = hashlib.sha256(canonical).hexdigest()
        with target.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return {
            "rotated": True,
            "archived_name": archive_name,
            "archived_entries": len(lines),
            "current_bytes": target.stat().st_size,
        }


def _protected_scratch_entry(path: Path, clean_root: Path) -> bool:
    """Recognize protected tokens in every descendant component, not only the clean-root path."""
    try:
        relative = path.relative_to(clean_root)
    except ValueError:
        return True
    folded = str(relative).casefold()
    if any(token in folded for token in AUTO_CLEAN_FORBIDDEN_PATH_TOKENS):
        return True
    return any(part.casefold() in AUTO_CLEAN_FORBIDDEN_TARGET_NAMES
               for part in relative.parts)


def run_safe_auto_cleaner(
    root: Path = ROOT,
    *,
    clean_dir: Path | None = None,
    ledger_path: Path | None = None,
    max_age_seconds: int = 3600,
    ledger_rotate_bytes: int = LEDGER_AUTO_ROTATE_BYTES,
) -> dict[str, Any]:
    """24/7 non-destructive hygiene engine: archive-only ledger rotation + scoped scratch sweep.

    NEVER deletes owner files, NEVER touches the 9 sacred zones or repository files,
    and NEVER follows symlinks. Only rotates verified worker ledgers into sibling
    ledger_archive/ and sweeps disposable temp/cache files inside an explicitly
    configured outside-repo runtime scratch directory.
    """
    failures: list[str] = []
    swept_temp_files = 0
    swept_cache_dirs = 0
    preserved_files = 0
    bytes_reclaimed = 0
    ledger_rotated = False
    archived_ledger_name: str | None = None

    # 1) Read-only workspace clutter check (never mutates Git repo tree)
    stray_repo_items: list[str] = []
    if (root / "google_drive").exists():
        stray_repo_items.append("google_drive")

    # 2) Archive-only ledger auto-rotation when configured
    if ledger_path is not None:
        try:
            rot = rotate_ledger_if_needed(ledger_path, root=root, max_bytes=ledger_rotate_bytes)
            ledger_rotated = bool(rot.get("rotated"))
            archived_ledger_name = rot.get("archived_name")
        except LedgerIntegrityError:
            failures.append("auto_cleaner_halted_ledger_tamper")
        except (ValueError, OSError) as exc:
            failures.append(f"auto_cleaner_ledger_error:{type(exc).__name__}")

    # 3) Strictly scoped outside-repo disposable scratch sweep when configured
    clean_configured = clean_dir is not None
    if clean_dir is not None:
        try:
            checked_dir = _validate_safe_clean_dir(clean_dir, root)
            if checked_dir.is_symlink():
                raise ValueError("clean_dir_symlink_rejected")
            if checked_dir.exists() and not checked_dir.is_dir():
                raise ValueError("clean_dir_not_directory")
            if checked_dir.is_dir():
                now = time.time()
                min_age = max(0, int(max_age_seconds))
                for current_root, dirnames, filenames in os.walk(checked_dir, topdown=False, followlinks=False):
                    cur_path = Path(current_root)
                    if cur_path.is_symlink():
                        continue
                    for fname in filenames:
                        fpath = cur_path / fname
                        if fpath.is_symlink() or not fpath.is_file():
                            preserved_files += 1
                            continue
                        low_name = fname.casefold()
                        if (any(zone in low_name for zone in BLIND_FORBIDDEN_ZONES)
                                or _protected_scratch_entry(fpath, checked_dir)):
                            preserved_files += 1
                            continue
                        suffix = fpath.suffix.casefold()
                        if suffix in AUTO_CLEAN_PROTECTED_SUFFIXES or suffix not in AUTO_CLEAN_DISPOSABLE_SUFFIXES:
                            preserved_files += 1
                            continue
                        try:
                            st = fpath.lstat()
                            if (now - st.st_mtime) >= min_age:
                                fsize = st.st_size
                                fpath.unlink()
                                swept_temp_files += 1
                                bytes_reclaimed += fsize
                            else:
                                preserved_files += 1
                        except OSError:
                            preserved_files += 1
                    for dname in dirnames:
                        dpath = cur_path / dname
                        if dname == "__pycache__" and not dpath.is_symlink() and dpath.is_dir():
                            try:
                                if not any(dpath.iterdir()):
                                    dpath.rmdir()
                                    swept_cache_dirs += 1
                            except OSError:
                                pass
        except (ValueError, OSError) as exc:
            failures.append(str(exc))

    ok = not failures
    if not ok:
        state = (
            "AUTO_CLEANER_BLOCKED_UNSAFE_PATH"
            if any("clean_dir" in f or "outside_repo" in f or "traversal" in f for f in failures)
            else "AUTO_CLEANER_HALTED_ATTENTION"
        )
    elif clean_configured or ledger_path is not None:
        state = "AUTO_CLEANER_ACTIVE_CLEAN"
    else:
        state = "AUTO_CLEANER_MONITOR_CLEAN"

    return {
        "ok": ok,
        "configured": bool(clean_configured or ledger_path is not None),
        "state": state,
        "archive_only_ledger_rotation": True,
        "permanent_delete_owner_data": False,
        "sacred_zones_untouched": True,
        "repo_hygiene_clean": not stray_repo_items,
        "stray_repo_items": stray_repo_items,
        "ledger_rotated": ledger_rotated,
        "archived_ledger_name": archived_ledger_name,
        "swept_temp_files": swept_temp_files,
        "swept_cache_dirs": swept_cache_dirs,
        "preserved_files": preserved_files,
        "bytes_reclaimed": bytes_reclaimed,
        "failures": failures,
    }


def probe_self_defense_posture(
    root: Path = ROOT,
    *,
    worker_file: Path | None = None,
    expected_worker_sha256: str | None = None,
    ledger_path: Path | None = None,
    contract_isolation: dict[str, Any] | None = None,
    enclave: dict[str, Any] | None = None,
    owner_identity: dict[str, Any] | None = None,
    perimeter_shield: dict[str, Any] | None = None,
    auto_cleaner: dict[str, Any] | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """24/7 fail-closed self-defense guard pinned exclusively to the single Owner."""
    failures: list[str] = []
    source_env = os.environ if env is None else env

    # 1) Runtime worker code SHA-256 self-integrity check
    target_worker = _WORKER_SELF_PATH if worker_file is None else Path(worker_file)
    expected_sha = BOOT_WORKER_SHA256 if expected_worker_sha256 is None else expected_worker_sha256
    code_integrity_ok = False
    try:
        current_sha = _stream_sha256(target_worker)
        if current_sha != expected_sha:
            failures.append("worker_code_tamper_detected")
        else:
            code_integrity_ok = True
    except (ValueError, OSError):
        failures.append("worker_code_unreadable")

    # 2) Hash-chained audit ledger integrity check
    ledger_verified = True
    if ledger_path is not None and (ledger_path.exists() or ledger_path.is_symlink()):
        chain_ok, chain_errs = verify_ledger_chain(ledger_path)
        if not chain_ok:
            ledger_verified = False
            failures.append(f"ledger_chain_tamper_detected:{','.join(chain_errs[:3])}")

    # 3) Unauthorized environment hook / privilege hijack block
    hijack_hooks: list[str] = []
    for var in UNAUTHORIZED_ENV_HOOKS:
        val = str(source_env.get(var, "")).strip().lower()
        if val in ("1", "true", "yes", "on", "enable", "enabled"):
            hijack_hooks.append(var)
            failures.append(f"self_defense_unauthorized_hook:{var}")

    # 4) Cross-guard single-owner loyalty alignment
    if contract_isolation is not None and not contract_isolation.get("ok"):
        failures.append("self_defense_isolation_breach")
    if enclave is not None and not enclave.get("ok"):
        failures.append("self_defense_plaintext_secret_breach")
    if owner_identity is not None and not owner_identity.get("ok"):
        failures.append("self_defense_owner_identity_breach")
    if perimeter_shield is not None and not perimeter_shield.get("ok"):
        failures.append("self_defense_perimeter_shield_breach")
    if auto_cleaner is not None and not auto_cleaner.get("ok"):
        failures.append("self_defense_auto_cleaner_breach")

    ok = not failures
    return {
        "ok": ok,
        "state": "SELF_DEFENSE_ARMED_GREEN" if ok else "SELF_DEFENSE_TAMPER_HALTED",
        "single_owner_loyalty": SINGLE_OWNER_LOYALTY_MODE,
        "code_integrity_verified": code_integrity_ok,
        "ledger_chain_verified": ledger_verified,
        "http_read_only_hardened": True,
        "unauthorized_override_blocked": not hijack_hooks,
        "publish_authorized": False,
        "delete_existing_videos": False,
        "wipe_authorized": False,
        "failures": failures,
    }


def write_atomic_heartbeat(
    heartbeat_path: Path,
    payload: dict[str, Any],
    *,
    root: Path = ROOT,
) -> Path:
    """Atomically write a scanner-safe outside-repo JSON heartbeat for 24/7 watchdogs."""
    target = _ensure_outside_repo(heartbeat_path, root)
    if target.is_symlink():
        raise ValueError("symlink_heartbeat_rejected")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.hb.tmp"
    if tmp_path.is_symlink():
        raise ValueError("symlink_heartbeat_tmp_rejected")
    body = json.dumps(payload, sort_keys=True, indent=2) + "\n"
    with tmp_path.open("w", encoding="utf-8") as fh:
        fh.write(body)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, target)
    return target


def evaluate_khattri_vip_gate(
    root: Path,
    ch1: dict[str, Any],
    ch2: dict[str, Any],
    enclave: dict[str, Any],
    vault: dict[str, Any],
    dead_man: dict[str, Any],
    *,
    contract_isolation: dict[str, Any] | None = None,
    staging_assets: dict[str, Any] | None = None,
    owner_identity: dict[str, Any] | None = None,
    agent_inspector: dict[str, Any] | None = None,
    laptop_sovereign: dict[str, Any] | None = None,
    kingdom_blind_inspector: dict[str, Any] | None = None,
    perimeter_shield: dict[str, Any] | None = None,
    auto_cleaner: dict[str, Any] | None = None,
    self_defense: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fail-closed VIP Escort Checkpost ('Khattri-Gate') for CH1 & CH2 consignments.

    Tracks staged/ready production packs (e.g., CH1 S01-S05/L01, CH2 tb-s01e01) and
    clears the escort baton ONLY when every read-only security guard is green and
    no publish authority claim exists anywhere this worker can see (per-slot
    publish_authorized claims are surfaced for Owner review, never cleared here;
    authority is derived only at the upload gate, FILE 04 Section E4).
    """
    ch1_ready_slots: list[str] = []
    ch1_pending_slots: list[str] = []
    schedule_path = root / CH1_LAUNCH_SCHEDULE_REL
    if schedule_path.is_file() and not schedule_path.is_symlink():
        try:
            sched = _load_json(schedule_path)
            for slot in sched.get("slots", []):
                if not isinstance(slot, dict):
                    continue
                sid = str(slot.get("slot_id", "unknown"))
                status = str(slot.get("asset_status", ""))
                # A prefix test on "LOCKED_" called all six slots ready, including
                # the three whose state carries RIGHTS_QC_PENDING. The queue plan
                # had the same defect. Readiness is the state set, never a prefix.
                if status in QUEUE_SLOT_STATES_READY:
                    ch1_ready_slots.append(sid)
                else:
                    ch1_pending_slots.append(sid)
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    iso_ok = True if contract_isolation is None else bool(contract_isolation.get("ok"))
    staging_ok = True if staging_assets is None else bool(staging_assets.get("ok"))
    owner_ok = True if owner_identity is None else bool(owner_identity.get("ok"))
    inspector_ok = True if agent_inspector is None else bool(agent_inspector.get("ok"))
    laptop_ok = True if laptop_sovereign is None else bool(laptop_sovereign.get("ok"))
    blind_ok = True if kingdom_blind_inspector is None else bool(kingdom_blind_inspector.get("ok"))
    shield_ok = True if perimeter_shield is None else bool(perimeter_shield.get("ok"))
    cleaner_ok = True if auto_cleaner is None else bool(auto_cleaner.get("ok"))
    defense_ok = True if self_defense is None else bool(self_defense.get("ok"))

    all_guards_clear = bool(
        ch1.get("ok")
        and ch2.get("ok")
        and iso_ok
        and enclave.get("ok")
        and vault.get("ok")
        and staging_ok
        and owner_ok
        and inspector_ok
        and laptop_ok
        and blind_ok
        and shield_ok
        and cleaner_ok
        and defense_ok
        and not dead_man.get("triggered")
    )
    return {
        "gate_name": "KHATTRI-GATE",
        "cleared": all_guards_clear,
        "state": "KHATTRI_GATE_ESCORT_CLEARED" if all_guards_clear else "KHATTRI_GATE_HALTED",
        "baton_alert": VIP_ESCORT_CALLOUT if all_guards_clear else "KHATTRI-GATE STOPPER ENGAGED — Consignment held at checkpost.",
        "checkposts": {
            "ch1_pillar_ok": bool(ch1.get("ok")),
            "ch2_pillar_ok": bool(ch2.get("ok")),
            "contract_isolation_ok": iso_ok,
            "enclave_leak_guard_ok": bool(enclave.get("ok")),
            "openssl_vault_ok": bool(vault.get("ok")),
            "staging_assets_ok": staging_ok,
            "owner_identity_ok": owner_ok,
            "agent_inspector_ok": inspector_ok,
            "laptop_sovereign_ok": laptop_ok,
            "kingdom_blind_inspector_ok": blind_ok,
            "perimeter_shield_ok": shield_ok,
            "auto_cleaner_ok": cleaner_ok,
            "self_defense_ok": defense_ok,
            "dead_man_clear": not bool(dead_man.get("triggered")),
        },
        "consignments": {
            "ch1_ready_slots": ch1_ready_slots,
            "ch1_pending_slots": ch1_pending_slots,
            "ch2_active_episode": ch2.get("episode"),
        },
        "publish_authorized": False,
        "bypass_safety_locks": False,
    }


ONE_ROOF_PROBE_SCHEMA = "KHATTRI_ONE_ROOF_WORKER_PROBE_V1"


def _is_regular_file(path: Path) -> bool:
    try:
        return not path.is_symlink() and path.is_file()
    except OSError:
        return False


_KEEPALIVE_FRESH = timedelta(hours=2)


def probe_no_laptop_24x7(root: Path = ROOT, *, one_roof_packaged: bool | None = None) -> dict[str, Any]:
    """Evaluate honest no-laptop 24/7 cloud readiness (GitHub, Drive, Dropbox, Telegram).

    Pure read-only inspection of repository workflows, cloud-bridge scripts,
    consolidated security evidence, and container/IaC templates. Never touches
    network, credentials, or CH1 private state.
    """
    workflows_dir = root / ".github" / "workflows"
    ch1_wf_ok = all(
        _is_regular_file(workflows_dir / name)
        for name in (
            "ch1-daily-produce.yml",
            "ch1-publish-approved.yml",
            "channel-readiness-notify.yml",
        )
    )
    roof_ch2_wf_ok = all(
        _is_regular_file(workflows_dir / name)
        for name in (
            "ch2-daily-produce.yml",
            "non-ch1-channel-kit-operations.yml",
        )
    )

    telegram_scripts_ok = all(
        _is_regular_file(root / rel)
        for rel in (
            "scripts/ch1_telegram_publish_gate.py",
            "scripts/ch2_telegram_clip_gate.py",
            "scripts/ch2_telegram_publish_gate.py",
            "kit-source-v11.23/app/scripts/channel_readiness_notifier.py",
            "kit-source-v11.23/app/scripts/telegram_status_notifier.py",
        )
    )
    telegram_env_ok = bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))
    # A local run of this probe has no secrets, so "absent here" proves nothing.
    # The attestation workflow records which secrets the repository actually
    # holds; prefer that record when this process cannot see the environment.
    if not telegram_env_ok:
        attest_path = root / "state" / "env-presence-attestation.json"
        if _is_regular_file(attest_path):
            try:
                attest = json.loads(attest_path.read_text(encoding="utf-8"))
                present = attest.get("present") if isinstance(attest, dict) else None
                stamp = attest.get("observed_at_utc") if isinstance(attest, dict) else None
                if isinstance(present, dict) and isinstance(stamp, str):
                    observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    age = datetime.now(timezone.utc) - observed
                    if timedelta(0) <= age <= timedelta(days=2):
                        telegram_env_ok = bool(present.get("TELEGRAM_BOT_TOKEN")
                                               and present.get("TELEGRAM_CHAT_ID"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
                telegram_env_ok = False

    sec_doc: dict[str, Any] = {}
    sec_path = root / "state" / "security-control-center.json"
    if _is_regular_file(sec_path):
        try:
            loaded = json.loads(sec_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                sec_doc = loaded
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            sec_doc = {}
    services = sec_doc.get("services") if isinstance(sec_doc.get("services"), dict) else {}
    drive_sec = services.get("google_drive") if isinstance(services.get("google_drive"), dict) else {}
    dropbox_sec = services.get("dropbox") if isinstance(services.get("dropbox"), dict) else {}

    drive_bridge_ok = (
        _is_regular_file(root / "config" / "ch1-secrets-dropbox.json")
        and drive_sec.get("credential_validation") == "PASS"
        and drive_sec.get("active_bridge_laptop_matches") == 0
    )
    dropbox_bridge_ok = (
        _is_regular_file(root / "scripts" / "ch1_secrets_dropbox_sync.py")
        and dropbox_sec.get("credential_validation") == "PASS"
        and dropbox_sec.get("active_inventory_complete") is True
    )
    drive_auto_sync = _is_regular_file(workflows_dir / "one-roof-drive-sync.yml")
    dropbox_auto_sync = _is_regular_file(workflows_dir / "one-roof-dropbox-sync.yml")

    worker_templates_ok = all(
        _is_regular_file(root / rel)
        for rel in (
            "deployment/ch1_ch2_worker/Dockerfile",
            "deployment/ch1_ch2_worker/Dockerfile.dockerignore",
            "deployment/railway/ch1-ch2-worker.ts",
            "deployment/vps/ch1-ch2-worker.service.example",
        )
    )
    keepalive_wired = _is_regular_file(workflows_dir / "one-roof-cloud-keepalive.yml")
    live_host_attested = False
    # The generator writes the release receipt under reports/, so look in both
    # places instead of assuming the worker's own opinion of the path.
    for ev_rel in ("state/v1-release-evidence.json", "reports/v1-release-evidence.json"):
        ev_path = root / ev_rel
        if not _is_regular_file(ev_path):
            continue
        try:
            ev_doc = json.loads(ev_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        for cp in (ev_doc.get("checkpoints") or []) if isinstance(ev_doc, dict) else []:
            if isinstance(cp, dict) and cp.get("id") == "verified_cutover_and_24x7_operation":
                if cp.get("state") == "VERIFIED":
                    live_host_attested = True
        if live_host_attested:
            break
    # A VERIFIED cutover checkpoint can also be established by the keepalive
    # workflow itself: a real HTTP 200 from the host, recorded with a timestamp
    # that is still fresh. A receipt is not required if the host answered.
    # The keepalive workflow reaches the host from GitHub's network every ten
    # minutes and commits the answer. That commit is real heartbeat evidence even
    # where this process has no route to Render (TLS is blocked in some runners).
    # Only a 200 recorded in a fresh commit counts; staleness is downtime.
    if not live_host_attested:
        ka_path = root / "state" / "one-roof-keepalive.json"
        if _is_regular_file(ka_path):
            try:
                ka_doc = json.loads(ka_path.read_text(encoding="utf-8"))
                answered = ka_doc.get("answered") if isinstance(ka_doc, dict) else None
                if isinstance(answered, dict) and answered.get("status") == 200:
                    # Prefer the probe's own timestamp; only fall back to the
                    # commit time. Either way the window stays two hours, so a
                    # stale probe is downtime, not a green light.
                    observed = None
                    content_stamp = ka_doc.get("observed_at_utc")
                    if isinstance(content_stamp, str):
                        try:
                            observed = datetime.fromisoformat(
                                content_stamp.replace("Z", "+00:00"))
                        except ValueError:
                            observed = None
                    if observed is None:
                        try:
                            done = subprocess.run(
                                ["git", "log", "-1", "--format=%cI", "--",
                                 "state/one-roof-keepalive.json"],
                                cwd=str(root), capture_output=True, text=True,
                                timeout=30, check=False,
                            )
                            stamp = (done.stdout or "").strip()
                            observed = datetime.fromisoformat(
                                stamp.replace("Z", "+00:00"))
                        except (OSError, subprocess.SubprocessError, ValueError):
                            observed = None
                    if observed is not None and observed.tzinfo is not None:
                        age = datetime.now(timezone.utc) - observed.astimezone(timezone.utc)
                        live_host_attested = timedelta(0) <= age <= _KEEPALIVE_FRESH
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass

    if not live_host_attested:
        ka_path = root / "state" / "one-roof-keepalive.json"
        if _is_regular_file(ka_path):
            try:
                ka_doc = json.loads(ka_path.read_text(encoding="utf-8"))
                stamp = ka_doc.get("observed_at_utc") if isinstance(ka_doc, dict) else None
                answered = ka_doc.get("answered") if isinstance(ka_doc, dict) else None
                if (ka_doc.get("up") is True and isinstance(answered, dict)
                        and answered.get("status") == 200 and isinstance(stamp, str)):
                    observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    age = datetime.now(timezone.utc) - observed
                    live_host_attested = timedelta(0) <= age <= timedelta(hours=2)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
                live_host_attested = False

    checkpoints = {
        "github_ch1_and_notifier_workflows": ch1_wf_ok,
        "github_one_roof_and_ch2_workflows": roof_ch2_wf_ok,
        "telegram_gates_and_notifiers_wired": telegram_scripts_ok,
        "telegram_runtime_env_present": telegram_env_ok,
        "drive_mapping_and_security_verified": drive_bridge_ok,
        "drive_automated_cloud_sync_wired": drive_auto_sync,
        "dropbox_sync_and_security_verified": dropbox_bridge_ok,
        "dropbox_automated_cloud_sync_wired": dropbox_auto_sync,
        "cloud_worker_templates_and_healthcheck_wired": worker_templates_ok,
        "live_cloud_host_heartbeat_attested": live_host_attested,
    }
    passed = sum(1 for v in checkpoints.values() if v)
    total = len(checkpoints)
    pct = round(100.0 * passed / total, 1) if total else 0.0
    return {
        "schema": "NO_LAPTOP_24X7_READINESS_V1",
        "mode": "GITHUB_DRIVE_DROPBOX_TELEGRAM_ONLY",
        "laptop_required": False,
        "passed": passed,
        "total": total,
        "percent": pct,
        "one_roof_packaged": one_roof_packaged,
        "surfaces": {
            "github_actions": {
                "ch1_and_notifier_wired": ch1_wf_ok,
                "one_roof_and_ch2_wired": roof_ch2_wf_ok,
            },
            "telegram": {
                "scripts_wired": telegram_scripts_ok,
                "runtime_env_present": telegram_env_ok,
            },
            "google_drive": {
                "storage_and_mapping_verified": drive_bridge_ok,
                "automated_cloud_sync_wired": drive_auto_sync,
            },
            "dropbox": {
                "storage_and_sync_verified": dropbox_bridge_ok,
                "automated_cloud_sync_wired": dropbox_auto_sync,
            },
            "cloud_worker": {
                "templates_wired": worker_templates_ok,
                "keepalive_workflow_wired": keepalive_wired,
                "render_healthcheck_url": "https://youtube-uploader-qbs4.onrender.com/one-roof",
                "live_host_heartbeat_attested": live_host_attested,
            },
        },
        "checkpoints": checkpoints,
        "external_network_calls": 0,
    }


def _load_repo_module(root: Path, rel_parts: tuple[str, ...]):
    """Load a regular, non-symlink module strictly inside ``root``."""
    import importlib.util

    try:
        if root.is_symlink() or not root.is_dir():
            return None
        root_real = root.resolve(strict=True)
        cursor = root
        for part in rel_parts:
            if part in ("", ".", ".."):
                return None
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        if not cursor.is_file() or not cursor.resolve(strict=True).is_relative_to(root_real):
            return None
        mod_name = f"_worker_mod_{cursor.stem}"
        spec = importlib.util.spec_from_file_location(mod_name, cursor)
        if spec is None or spec.loader is None:
            return None
        root_str = str(root_real)
        added_path = False
        if root_str not in sys.path:
            sys.path.insert(0, root_str)
            added_path = True
        try:
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            return module
        finally:
            if added_path and root_str in sys.path:
                sys.path.remove(root_str)
    except Exception:  # noqa: BLE001 - fail closed on unpackaged/malformed scripts
        return None


def probe_one_roof(root: Path = ROOT) -> dict[str, Any]:
    """Read-only One Roof 6-pillar probe for the 24/7 worker.

    Evaluates the repository's existing One Roof contracts and isolated
    readiness gates without network calls, credential reads, CH1 mutation,
    or Trading execution. Returns NOT_PACKAGED_IN_CONTAINER cleanly inside
    narrow monitoring builds where the full scripts/ tree is not copied.
    """
    panel_mod = _load_repo_module(root, ("scripts", "master_control_panel_gate.py"))
    ops_mod = _load_repo_module(root, ("scripts", "channel_kit_operations_gate.py"))
    if panel_mod is None or ops_mod is None:
        return {
            "schema": ONE_ROOF_PROBE_SCHEMA,
            "ok": False,
            "state": "NOT_PACKAGED_IN_CONTAINER",
            "contracts_valid": False,
            "lanes": {
                "CH1": {"state": "OWNER_PROTECTED_STATUS_ONLY", "publish_authorized": False},
                "CH2": {"state": "NOT_PACKAGED", "publish_authorized": False},
                "CH3": {"state": "NOT_PACKAGED", "publish_authorized": False},
                "FACEBOOK": {"state": "NOT_PACKAGED", "publish_authorized": False},
                "INSTAGRAM": {"state": "NOT_PACKAGED", "publish_authorized": False},
                "TRADING": {"state": "LOCKED_CANON", "publish_authorized": False},
            },
            "channel_readiness_pct": {
                "ch1": 0.0,
                "ch2": 0.0,
                "ch3": 0.0,
                "fb": 0.0,
                "ig": 0.0,
                "trade": 0.0,
            },
            "no_laptop_24x7": probe_no_laptop_24x7(root, one_roof_packaged=False),
            "publish_authorized": False,
            "trading_unlocked": False,
            "external_network_calls": 0,
        }

    try:
        panel = panel_mod.evaluate(root)
    except Exception:  # noqa: BLE001
        panel = {"ok": False, "state": "PROBE_ERROR"}
    try:
        ops = ops_mod.evaluate(root)
    except Exception:  # noqa: BLE001
        ops = {"ok": False, "contracts_valid": False, "state": "PROBE_ERROR", "channels": []}

    panel_ok = isinstance(panel, dict) and panel.get("ok") is True
    ops_ok = (
        isinstance(ops, dict)
        and ops.get("ok") is True
        and ops.get("contracts_valid") is True
    )

    def _gate_pct(filename: str) -> float:
        mod = _load_repo_module(root, ("scripts", filename))
        if mod is None or not hasattr(mod, "evaluate"):
            return 0.0
        try:
            rep = mod.evaluate(root)
        except Exception:  # noqa: BLE001
            return 0.0
        if not isinstance(rep, dict):
            return 0.0
        earned = rep.get("earned")
        possible = rep.get("possible")
        if type(earned) is int and type(possible) is int and possible > 0 and 0 <= earned <= possible:
            return round(100.0 * earned / possible, 1)
        return 0.0

    ch2_pct = 0.0
    review_path = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01" / "review-status.json"
    try:
        if not review_path.is_symlink() and review_path.is_file():
            review_doc = json.loads(review_path.read_text(encoding="utf-8"))
            checks = review_doc.get("checks") if isinstance(review_doc, dict) else None
            if isinstance(checks, dict) and checks:
                passed = sum(1 for v in checks.values() if v == "pass")
                ch2_pct = round(100.0 * passed / len(checks), 1)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        ch2_pct = 0.0

    lanes: dict[str, dict[str, Any]] = {
        "CH1": {
            "state": "OWNER_PROTECTED_STATUS_ONLY",
            "preparation_state": "OWNER_PROTECTED",
            "activation_state": "NOT_MUTATED_BY_ROOF",
            "blocker_count": 0,
            "publish_authorized": False,
        },
        "TRADING": {
            "state": "LOCKED_CANON",
            "preparation_state": "SEALED",
            "activation_state": "NOT_LIVE",
            "blocker_count": 1,
            "publish_authorized": False,
        },
    }
    for row in (ops.get("channels") or []) if isinstance(ops, dict) else []:
        if not isinstance(row, dict):
            continue
        ch_name = str(row.get("channel") or "").upper()
        if ch_name not in ("CH2", "CH3", "FACEBOOK", "INSTAGRAM"):
            continue
        issues = (
            list(row.get("kit_issues") or [])
            + list(row.get("implementation_gaps") or [])
            + list(row.get("operational_blockers") or [])
        )
        lanes[ch_name] = {
            "state": str(row.get("state") or "UNKNOWN"),
            "preparation_state": row.get("preparation_state"),
            "activation_state": row.get("activation_state"),
            "blocker_count": len(issues),
            "publish_authorized": False,
        }

    contracts_valid = bool(panel_ok and ops_ok)
    return {
        "schema": ONE_ROOF_PROBE_SCHEMA,
        "ok": contracts_valid,
        "state": "ONE_ROOF_CONTRACTS_VALID_NOT_LIVE" if contracts_valid else "CONTRACT_ATTENTION_REQUIRED",
        "contracts_valid": contracts_valid,
        "panel_state": panel.get("state") if isinstance(panel, dict) else "UNKNOWN",
        "operations_state": ops.get("state") if isinstance(ops, dict) else "UNKNOWN",
        "preparation_state": ops.get("preparation_state") if isinstance(ops, dict) else None,
        "activation_state": ops.get("activation_state") if isinstance(ops, dict) else None,
        "lanes": lanes,
        "channel_readiness_pct": {
            "ch1": 0.0,
            "ch2": ch2_pct,
            "ch3": _gate_pct("ch3_readiness_gate.py"),
            "fb": _gate_pct("facebook_readiness_gate.py"),
            "ig": _gate_pct("instagram_readiness_gate.py"),
            "trade": 0.0,
        },
        "no_laptop_24x7": probe_no_laptop_24x7(root, one_roof_packaged=True),
        "publish_authorized": False,
        "trading_unlocked": False,
        "external_network_calls": 0,
    }


def evaluate_once(
    root: Path = ROOT,
    cycle: int = 1,
    vault_path: Path | None = None,
    staging_dir: Path | None = None,
    runtime_dir: Path | None = None,
    owner_pubkey_path: Path | None = None,
    owner_attestation_path: Path | None = None,
    owner_signature_path: Path | None = None,
    require_owner_signature: bool = False,
    voice_qc_path: Path | None = None,
    blind_manifest_path: Path | None = None,
    ledger_path: Path | None = None,
    clean_dir: Path | None = None,
    clean_max_age_seconds: int = 3600,
    auto_heal_stats: dict[str, Any] | None = None,
    throttled: bool = False,
) -> dict[str, Any]:
    """Run one air-gapped CH1 + CH2 readiness, safe auto-cleaner, and self-defense cycle."""
    runtime_dir = runtime_dir or root / "runtime"
    ch1 = probe_ch1(root)
    ch2 = probe_ch2(root)
    one_roof = probe_one_roof(root)
    contract_isolation = probe_contract_isolation(root)
    enclave = probe_hardware_enclave(root)
    vault = probe_secret_vault(vault_path, root)
    if throttled:
        # Thermal throttle: skip the heavy per-cycle staging SHA-256 audit.
        # The stub keeps the ok/state keys every consumer reads; the gate
        # stays green because throttling is backpressure, not a failure.
        staging_assets = {
            "state": "SKIPPED_THROTTLED",
            "ok": True,
            "configured": staging_dir is not None,
            "scanned_files": 0,
            "reason": "thermal_throttle_flag_active",
        }
    else:
        staging_assets = audit_staging_assets(staging_dir, root)
    owner_identity = verify_owner_signature_gate(
        owner_pubkey_path,
        owner_attestation_path,
        owner_signature_path,
        root,
        require=require_owner_signature,
    )
    agent_inspector = probe_agent_inspector(root, voice_qc_path=voice_qc_path)
    laptop_sovereign = probe_laptop_sovereign_posture(root)
    kingdom_blind_inspector = probe_kingdom_blind_inspector(
        root,
        blind_manifest_path=blind_manifest_path,
        owner_identity=owner_identity,
        owner_attestation_path=owner_attestation_path,
    )
    auto_cleaner = run_safe_auto_cleaner(
        root,
        clean_dir=clean_dir,
        ledger_path=ledger_path,
        max_age_seconds=clean_max_age_seconds,
    )

    # ------------------------------------------------------------------ #
    # Kit v11.27: Phone Offline Push Alert Hook (zero-secret, report-only)
    # ------------------------------------------------------------------ #
    alert_config_path = root / ALERT_CONFIG_REL
    try:
        alert_config = _load_json(alert_config_path)
        if not isinstance(alert_config, dict):
            alert_config = {}
    except (ValueError, OSError):
        alert_config = {}
    _owner_sig_bound = bool(owner_identity.get("owner_verified", False))
    alert_hook_report = _alert_evaluate_alerts(
        runtime=runtime_dir,
        heartbeat_age_seconds=None,
        sidecar_proofs={},
        security_halt=False,
        owner_signature_bound=_owner_sig_bound,
        prev_owner_signature_bound=False,
        upload_milestone=False,
    )

    # ------------------------------------------------------------------ #
    # Kit v11.27: CH1 Live CTR Auto-Rescue + Stage-1 Input Feeders
    # ------------------------------------------------------------------ #
    analytics_path = runtime_dir / "analytics.json"
    ctr_plan = None
    if analytics_path.is_file() and not analytics_path.is_symlink():
        ctr_plan = _ctr_build_plan(analytics_path)

    # Auto-populate Stage-1 queues only in layouts that ship these report-only
    # scripts. The narrow monitoring image deliberately does not ship them.
    stage1_feeder_results: dict[str, Any] = {}
    _feeder_scripts = (
        (CH2_PREP_REL, ["--runtime", str(runtime_dir)]),
        (IGFB_PREP_REL, ["--topic", "midnight chai mystery", "--runtime", str(runtime_dir)]),
        (PILLAR_PACKAGE_REL, ["--idea", "midnight chai mystery", "--runtime", str(runtime_dir)]),
    )
    for feeder_rel, feeder_args in _feeder_scripts:
        feeder_path = root / feeder_rel
        feeder_name = feeder_rel.stem
        if feeder_path.is_symlink() or not feeder_path.is_file():
            stage1_feeder_results[feeder_name] = {
                "ok": False,
                "state": "FEEDER_NOT_PACKAGED_OR_UNSAFE",
                "rc": None,
                "stdout": "",
                "stderr": "",
                "network_calls": 0,
            }
            continue
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(feeder_path)] + feeder_args,
                capture_output=True, text=True, timeout=30, check=False,
                cwd=str(root),
            )
            stage1_feeder_results[feeder_name] = {
                "ok": result.returncode == 0,
                "rc": result.returncode,
                "stdout": (result.stdout or "")[:200],
                "stderr": (result.stderr or "")[:200],
                "network_calls": 0,
            }
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            stage1_feeder_results[feeder_name] = {
                "ok": False,
                "rc": -1,
                "stdout": "",
                "stderr": f"feeder_crashed:{type(exc).__name__}",
                "network_calls": 0,
            }

    # ------------------------------------------------------------------ #
    # Kit v11.27: Multi-Drive / 1TB Pool Detection
    # ------------------------------------------------------------------ #
    pool_drives: list[str] = []
    if os.name == "nt":
        import string as _string
        for _letter in _string.ascii_uppercase:
            _root = Path(f"{_letter}:\\\\")
            try:
                if _root.exists() and _root.is_dir():
                    pool_drives.append(str(_root))
            except OSError:
                continue
    else:
        # Non-Windows: check common mount points
        for _mnt in ("/mnt", "/media", "/Volumes"):
            _mp = Path(_mnt)
            if _mp.is_dir():
                try:
                    for _child in _mp.iterdir():
                        if _child.is_dir():
                            pool_drives.append(str(_child))
                except OSError:
                    continue

    perimeter_shield = probe_sovereign_perimeter_shield(
        root,
        ch1,
        ch2,
        agent_inspector,
        laptop_sovereign,
        kingdom_blind_inspector,
        ledger_path=ledger_path,
    )
    self_defense = probe_self_defense_posture(
        root,
        ledger_path=ledger_path,
        contract_isolation=contract_isolation,
        enclave=enclave,
        owner_identity=owner_identity,
        perimeter_shield=perimeter_shield,
        auto_cleaner=auto_cleaner,
    )
    dead_man = evaluate_dead_man_switch(root)
    heal_snap = {
        "ok": True,
        "state": "AUTO_HEAL_WATCHDOG_ARMED",
        "recovered_errors": int((auto_heal_stats or {}).get("recovered_errors", 0)),
        "consecutive_errors": int((auto_heal_stats or {}).get("consecutive_errors", 0)),
        "http_restarts": int((auto_heal_stats or {}).get("http_restarts", 0)),
        "max_consecutive_retries": MAX_CONSECUTIVE_HEAL_RETRIES,
        "bypasses_security_halts": False,
    }
    khattri_gate = evaluate_khattri_vip_gate(
        root,
        ch1,
        ch2,
        enclave,
        vault,
        dead_man,
        contract_isolation=contract_isolation,
        staging_assets=staging_assets,
        owner_identity=owner_identity,
        agent_inspector=agent_inspector,
        laptop_sovereign=laptop_sovereign,
        kingdom_blind_inspector=kingdom_blind_inspector,
        perimeter_shield=perimeter_shield,
        auto_cleaner=auto_cleaner,
        self_defense=self_defense,
    )
    ok = bool(khattri_gate["cleared"])
    return {
        "schema_version": 11,
        "cycle": cycle,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": ok,
        "state": "READY_MONITORING_PUBLISH_LOCKED" if ok else "ATTENTION_REQUIRED",
        "single_owner_loyalty": SINGLE_OWNER_LOYALTY_MODE,
        "air_gapped_ch1_ch2": True,
        "active_pillars": list(ACTIVE_PILLARS),
        "owner_final_clip_gate": True,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "zero_touch_youtube_push_enabled": False,
        "dangerous_offline_write_queueing": False,
        "cloud_mutation_enabled": False,
        "excluded_pillars": list(EXCLUDED_PILLARS),
        "security_posture": {
            "contract_isolation": contract_isolation,
            "hardware_enclave": enclave,
            "secret_vault": vault,
            "staging_assets": staging_assets,
            "owner_identity": owner_identity,
            "agent_inspector": agent_inspector,
            "laptop_sovereign": laptop_sovereign,
            "kingdom_blind_inspector": kingdom_blind_inspector,
            "auto_cleaner": auto_cleaner,
            "perimeter_shield": perimeter_shield,
            "self_defense": self_defense,
            "auto_heal": heal_snap,
            "dead_man_switch": dead_man,
            "khattri_vip_gate": khattri_gate,
        },
        "ch1": ch1,
        "ch2": ch2,
        "one_roof": one_roof,
        # Kit v11.10+: thermal-throttle backpressure state for this cycle.
        "throttled": bool(throttled),
        # Kit v11.8+: read-only Owner-review summary of the Stage-1 suite and
        # E4(d) legal-hook sidecars (missing sidecars surface as pending).
        "stage1_ops": summarize_stage1_ops(ledger_path),
        # Kit v11.27: Phone Offline Push Alert Hook (zero-secret, report-only).
        "alert_hook": alert_hook_report,
        "alert_config": alert_config if isinstance(alert_config, dict) else {},
        # Kit v11.27: CH1 Live CTR Auto-Rescue (report-only, zero network).
        "ctr_rescue": ctr_plan if isinstance(ctr_plan, dict) else {
            "schema": "KHATTRI_CTR_DOCTOR_V1",
            "analytics_state": "missing",
            "videos_evaluated": 0,
            "rescues_needed": 0,
            "plans": [],
            "network_calls": 0,
            "publish_authorized": False,
            "uploads_performed": 0,
            "zero_mix": True,
            "ch1_english_only": True,
        },
        # Kit v11.27: Stage-1 Input Feeders (auto-populate queues, never upload).
        "stage1_feeders": stage1_feeder_results,
        # Kit v11.27: Multi-Drive / 1TB Pool Detection.
        "pool_drives": pool_drives,
        "pool_drive_count": len(pool_drives),
        "truth": (
            "Sovereign Core v11 read-only CH1/CH2 readiness sentinel, YouTube-only isolation guard, "
            "Ed25519 owner signature & blind laptop manifest verifier, 34-agent anti-tamper inspector, "
            "non-destructive archive-only ledger rotator & scoped runtime scratch auto-cleaner, "
            "code SHA-256 self-defense guard, auto-heal watchdog, and Khattri-Gate VIP escort checkpoint. "
            "Never decrypts secrets, deletes owner files, mutates Drive/Dropbox, or publishes to YouTube."
        ),
    }


def _readiness_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value.strip() if isinstance(value, str) else value)
        return number if math.isfinite(number) else None
    except (ValueError, OverflowError):
        return None


def _readiness_truth(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in (
            "true", "yes", "enabled", "verified", "passed", "ok"):
        return True
    number = _readiness_number(value)
    return number is not None and number > 0


def _paper_report_current(source: object, observed: object) -> bool:
    # Same 180-second source freshness window as the bridge display. The
    # cycle's time cannot renew the underlying paper report's own timestamp.
    def stamp(raw):
        if (not isinstance(raw, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})", raw)
                or raw.endswith("-00:00")):
            raise ValueError("paper_time_invalid")
        if not raw.endswith('Z') and (int(raw[-5:-3]) > 23 or int(raw[-2:]) > 59):
            raise ValueError("paper_offset_invalid")
        return datetime.fromisoformat(raw.replace('Z', '+00:00'))
    try:
        return 0 <= (stamp(observed) - stamp(source)).total_seconds() <= 180
    except (ValueError, OverflowError, TypeError):
        return False


def _write_system_manifest(root: Path, runtime: Path | None) -> bool:
    """Write a secret-free SYSTEM-MANIFEST.json beside the runtime proofs.

    The scheduler also writes one, but a frozen scheduler previously left the
    mirror with no manifest at all. This bounded per-cycle writer closes that
    gap using only the known status files — never keys, tokens or content.
    """
    if runtime is None:
        return False
    try:
        runtime = runtime.absolute()
        root = root.absolute()
        def route_identity():
            result = []
            for folder in (root, runtime):
                for parent in (*reversed(folder.parents), folder):
                    info = parent.lstat()
                    if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                        raise OSError('unsafe manifest route')
                    result.append((info.st_dev, info.st_ino, info.st_mode))
            return tuple(result)
        route = route_identity()
        names = ("heartbeat.json", "scheduler-status.json", "nightly-status.json", "auto-updater-status.json")
        docs = {name: _read_bounded_json(runtime / name, limit=262_144) or {} for name in names}
        def version_label(value):
            return value if isinstance(value, str) and re.fullmatch(r'[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}', value) else None
        def time_label(value):
            return value if _paper_report_current(value, value) else None
        health = docs['nightly-status.json'].get('health')
        health = health.get('state') if isinstance(health, dict) else docs['nightly-status.json'].get('health_state')
        health = health if isinstance(health, str) and health in (
            'healthy', 'attention', 'critical', 'unknown', 'degraded') else None
        heartbeat = docs['heartbeat.json']
        version_doc = _read_bounded_json(root / "VERSION.json", limit=65_536) or {}
        payload = {
            "schema": "KHATTRI_SYSTEM_MANIFEST_V1",
            "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "system": {
                "kit_version": version_label(version_doc.get("version")),
                "publish_authorized": False,
                "bootstrap_pr": 87,
            },
            "health": {
                "heartbeat_ok": heartbeat.get('ok') if type(heartbeat.get('ok')) is bool else None,
                "heartbeat_utc": (time_label(heartbeat.get('updated_at_utc')) if 'updated_at_utc' in heartbeat
                                  else time_label(heartbeat.get('utc')) or time_label(heartbeat.get('timestamp'))),
                "scheduler_tick_utc": time_label(docs["scheduler-status.json"].get("tick_utc")),
                "nightly_health": health,
                "updater_version": version_label(docs["auto-updater-status.json"].get("current_version")),
            },
            "network_calls": 0,
            "uploads_performed": 0,
        }
        target = runtime / "SYSTEM-MANIFEST.json"
        def fingerprint(info):
            return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                    info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        def target_identity():
            try:
                info = target.lstat()
            except FileNotFoundError:
                return None
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or getattr(info, 'st_file_attributes', 0) & 0x400):
                raise OSError('unsafe manifest target')
            return fingerprint(info)
        original = target_identity()
        fd, name = tempfile.mkstemp(prefix='.SYSTEM-MANIFEST-', suffix='.tmp', dir=runtime)
        scratch, created = Path(name), None
        def owned():
            try:
                info = scratch.lstat()
                return (created is not None and route_identity() == route
                        and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and not getattr(info, 'st_file_attributes', 0) & 0x400
                        and os.path.samestat(info, created))
            except OSError:
                return False
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
                created = os.fstat(stream.fileno())
                json.dump(payload, stream, indent=2, sort_keys=True, allow_nan=False)
                stream.write('\n');stream.flush();os.fsync(stream.fileno())
                completed = fingerprint(os.fstat(stream.fileno()))
            if not owned() or fingerprint(scratch.lstat()) != completed or target_identity() != original:
                raise OSError('manifest changed before replace')
            os.replace(scratch, target)
            if route_identity() != route or fingerprint(target.lstat())[:6] != completed[:6]:
                raise OSError('manifest changed after replace')
        finally:
            if owned():
                scratch.unlink(missing_ok=True)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _build_live_readiness(report: dict[str, Any], cycle: int, root: Path, *,
                          kit_version: object = None) -> dict[str, Any]:
    """Build live-readiness.json from the current cycle report — honest only.

    Use the local cycle's measurements without inferring device or phone
    reachability. The optional version is the observed boot epoch, not an
    independently authenticated installed version.
    """
    alert_hook = report.get("alert_hook") or {}
    ctr = report.get("ctr_rescue") or {}
    pool_drives = report.get("pool_drives") or []
    trading_paper = report.get("trading_paper")
    trading_paper = trading_paper if isinstance(trading_paper, dict) else {}
    tf = trading_paper.get("fields")
    tf = tf if isinstance(tf, dict) else {}
    paper_confirmed = (trading_paper.get("schema") == TRADING_PAPER_SCHEMA
                       and trading_paper.get("state") == "reported"
                       and trading_paper.get("reported") is True
                       and trading_paper.get("mode") == "paper"
                       and trading_paper.get("paper_only") is True)

    # Evidence-only paper gate. It never grants real-money authority: the
    # external trading bot owns the two-key live lock and Owner final GO.
    readiness_pct = _readiness_number(tf.get("readiness_pct"))
    paper_pnl = _readiness_number(tf.get("paper_pnl"))
    drawdown_pct = _readiness_number(tf.get("drawdown_pct"))
    live_orders = _readiness_number(tf.get("live_orders"))
    paper_gates = {
        "paper_report_confirmed": paper_confirmed,
        "report_current": _paper_report_current(tf.get("updated_utc"), report.get("checked_at_utc")),
        "feed_live": str(tf.get("feed_health", "")).upper() == "LIVE",
        "simulation_enabled": str(tf.get("paper_simulation_state", "")).upper() == "ENABLED",
        "entries_enabled": _readiness_truth(tf.get("paper_entries_enabled")),
        "ledger_verified": str(tf.get("paper_ledger_state", "")).upper() in ("VERIFIED", "OK"),
        "positive_paper_pnl": paper_pnl is not None and paper_pnl > 0,
        "tests_passed": _readiness_truth(tf.get("tests_passed")),
        "drawdown_controlled": drawdown_pct is not None and 0 <= drawdown_pct <= 10,
        "readiness_complete": readiness_pct is not None and readiness_pct == 100,
        "zero_live_orders": live_orders is not None and live_orders == 0,
        "readiness_pct": int(readiness_pct) if readiness_pct is not None else None,
        "historical_oos_points": _readiness_number(tf.get("historical_oos_points")),
        "forward_paper_points": _readiness_number(tf.get("forward_paper_points")),
        "live_release": str(tf.get("live_release", "UNKNOWN")),
    }
    paper_gates["evidence_ready"] = all(
        paper_gates[key] for key in (
            "paper_report_confirmed", "report_current",
            "feed_live", "simulation_enabled", "entries_enabled", "ledger_verified",
            "positive_paper_pnl", "tests_passed", "drawdown_controlled",
            "readiness_complete", "zero_live_orders",
        )
    )
    paper_gates["missing"] = [
        key for key in (
            "paper_report_confirmed", "report_current",
            "feed_live", "simulation_enabled", "entries_enabled", "ledger_verified",
            "positive_paper_pnl", "tests_passed", "drawdown_controlled",
            "readiness_complete", "zero_live_orders")
        if paper_gates[key] is False
    ]

    one_roof = report.get("one_roof")
    one_roof = one_roof if isinstance(one_roof, dict) else None
    roof_pct = (
        one_roof.get("channel_readiness_pct")
        if one_roof is not None and isinstance(one_roof.get("channel_readiness_pct"), dict)
        else {}
    )
    per_pillar = {
        "ch1": float(roof_pct.get("ch1", 0.0)) if isinstance(roof_pct.get("ch1"), (int, float)) else 0.0,
        "ch2": float(roof_pct.get("ch2", 0.0)) if isinstance(roof_pct.get("ch2"), (int, float)) else 0.0,
        "ch3": float(roof_pct.get("ch3", 0.0)) if isinstance(roof_pct.get("ch3"), (int, float)) else 0.0,
        "ig": float(roof_pct.get("ig", 0.0)) if isinstance(roof_pct.get("ig"), (int, float)) else 0.0,
        "fb": float(roof_pct.get("fb", 0.0)) if isinstance(roof_pct.get("fb"), (int, float)) else 0.0,
        "trade": 0.0,
    }

    alerts = alert_hook.get("alerts") or []
    alert_flags = {
        "laptop_stale_offline": any(a.get("event") == "laptop_stale_offline" for a in alerts),
        "sidecar_death": any(a.get("event") == "sidecar_death" for a in alerts),
        "security_halt": any(a.get("event") == "security_halt" for a in alerts),
        "upload_readiness_milestone": any(a.get("event") == "upload_readiness_milestone" for a in alerts),
    }

    last_alert = None
    if alerts:
        last_alert = alerts[-1].get("message") or alerts[-1].get("event") or "critical"

    stage1_ops = report.get("stage1_ops") or {}
    stage1_suite = stage1_ops.get("stage1_suite") or {}
    feeders = report.get("stage1_feeders") or {}

    ch2_state = "pre_go_prepared_report_only"
    ig_state = "igfb_prep_pending"
    fb_state = "igfb_prep_pending"
    if isinstance(feeders, dict):
        if feeders.get("ch2_prep", {}).get("ok"):
            ch2_state = "pre_go_prepared_report_only"
        if feeders.get("igfb_prep", {}).get("ok"):
            ig_state = "pre_go_prepared_report_only"
        if feeders.get("pillar_package", {}).get("ok"):
            fb_state = "pre_go_prepared_report_only"

    trade_pct = 0.0
    if paper_confirmed and paper_gates["report_current"]:
        trade_pct = 100.0

    one_tap = "Attach D:/ or G:/ KHATTRI-SUPREME-V1 pool drive"
    if len(pool_drives) > 0:
        one_tap = f"{len(pool_drives)} pool drive(s) detected — ready for KHATTRI-BLIND-OUTPUT sync"

    return {
        "schema": "KHATTRI_LIVE_READINESS_V1",
        "generated_utc": report.get("checked_at_utc") or "",
        "cycle_ok": bool(report.get("ok", False)),
        "bridge_contract_verified": bool(report.get("bridge_contract_verified", False)),
        "kit_version": (kit_version if isinstance(kit_version, str)
                        and re.fullmatch(r"11\.[0-9]{1,4}\.[0-9]{1,4}", kit_version) else None),
        "cycle": cycle,
        "publish_authorized": bool(report.get("publish_authorized", False)),
        "auto_upload_enabled": bool(report.get("auto_upload_enabled", False)),
        "wipe_authorized": bool(report.get("wipe_authorized", False)),
        "delete_existing_videos": bool(report.get("delete_existing_videos", False)),
        "trading_finance_access": bool(report.get("trading_finance_access", False)),
        "owner_signature_bound": bool(report.get("owner_signature_bound", False)),
        "pem_in_kit": 0,
        "zero_mix": True,
        "ch1_english_only": True,
        # The local worker cycle and bridge contract are separate from an
        # independently observed device, phone connection or Drive delivery.
        "laptop_live": None,
        "phone_bridge_ok": None,
        "alert_count": int(alert_hook.get("alert_count", 0)),
        "alerts": alert_flags,
        "last_alert": last_alert,
        "pool_drives": pool_drives,
        "pool_drive_count": int(report.get("pool_drive_count", 0)),
        "per_pillar_percent": per_pillar,
        "one_roof": one_roof if one_roof is not None else {
            "schema": ONE_ROOF_PROBE_SCHEMA,
            "ok": False,
            "state": "NOT_REPORTED",
            "publish_authorized": False,
            "trading_unlocked": False,
        },
        "one_tap_next_action": one_tap,
        "stage1": {
            "ch2": ch2_state,
            "instagram": ig_state,
            "facebook": fb_state,
            "ctr_rescue": ctr.get("analytics_state", "pending"),
            "ctr_rescues_needed": int(ctr.get("rescues_needed", 0)),
        },
        "stage2": {
            "ch1_lock": "OWNER-FINAL-GO-CH1.flag",
            "ch2_lock": "OWNER-FINAL-GO-CH2.flag",
            "instagram_lock": "OWNER-FINAL-GO-INSTAGRAM.flag",
            "facebook_lock": "OWNER-FINAL-GO-FACEBOOK.flag",
            "all_locked": True,
        },
        "rules": {
            "rule_10_wipe_false": True,
            "rule_11_english_only": True,
            "rule_15_zero_mix": True,
        },
        "network_calls": 0,
        "uploads_performed": 0,
        "publish_authorized": False,
        "trading_paper": {
            "state": trading_paper.get("state", "not_reported"),
            "paper_only": paper_confirmed,
            "pct": trade_pct,
            "pct_scope": "current_paper_report_presence_not_strategy_readiness",
            "updated": tf.get("updated_utc") or tf.get("generated_utc") or tf.get("timestamp"),
            "gates": paper_gates,
            "real_money_authorization": "OWNER_ONLY_NOT_GRANTED",
        },
    }


def format_summary_line(report: dict[str, Any]) -> str:
    """Scanner-safe single-line status with zero raw hashes or private IDs."""
    posture = report.get("security_posture", {})
    vault_info = posture.get("secret_vault", {})
    if not vault_info.get("configured"):
        vault_tag = "optional"
    elif vault_info.get("ok"):
        vault_tag = "verified"
    else:
        vault_tag = "failed"

    staging_info = posture.get("staging_assets", {})
    if staging_info.get("state") == "SKIPPED_THROTTLED":
        staging_tag = "throttled"
    elif not staging_info.get("configured"):
        staging_tag = "optional"
    elif staging_info.get("ok"):
        staging_tag = f"clean({staging_info.get('scanned_files', 0)})"
    else:
        staging_tag = "failed"

    owner_info = posture.get("owner_identity", {})
    if not owner_info.get("configured") and owner_info.get("ok"):
        owner_tag = "optional"
    elif owner_info.get("owner_verified"):
        owner_tag = "verified"
    else:
        owner_tag = "failed"

    insp_info = posture.get("agent_inspector", {})
    if not insp_info.get("ok"):
        insp_tag = "breach"
    elif insp_info.get("full_suite_checked"):
        insp_tag = f"clean({insp_info.get('verified_agents', 0)})"
    else:
        insp_tag = "scoped"

    iso_ok = bool(posture.get("contract_isolation", {}).get("ok"))
    lap_info = posture.get("laptop_sovereign", {})
    if not lap_info.get("ok"):
        lap_tag = "breach"
    elif lap_info.get("bridge_contract_verified"):
        lap_tag = "clean"
    else:
        lap_tag = "sparse"
    blind_info = posture.get("kingdom_blind_inspector", {})
    if not blind_info.get("ok"):
        blind_tag = "breach"
    elif blind_info.get("owner_signature_bound") and blind_info.get("manifest_verified"):
        blind_tag = "bound"
    elif blind_info.get("manifest_verified"):
        blind_tag = "verified"
    else:
        blind_tag = "armed"
    cleaner_info = posture.get("auto_cleaner", {})
    if not cleaner_info.get("ok", True):
        cleaner_tag = "halted"
    elif cleaner_info.get("configured"):
        cleaner_tag = "active"
    else:
        cleaner_tag = "clean"
    defense_ok = bool(posture.get("self_defense", {}).get("ok", True))
    shield_ok = bool(posture.get("perimeter_shield", {}).get("ok", True))
    vip_cleared = bool(posture.get("khattri_vip_gate", {}).get("cleared"))
    return (
        f"CH1_CH2_WORKER_{'OK' if report.get('ok') else 'ATTENTION'} "
        f"cycle={report.get('cycle')} "
        f"ch1_assets={report['ch1']['pinned_assets']} "
        f"ch2_rights={report['ch2']['rights_categories']} "
        f"isolation={'ok' if iso_ok else 'breach'} "
        f"inspector={insp_tag} "
        f"laptop={lap_tag} "
        f"blind={blind_tag} "
        f"cleaner={cleaner_tag} "
        f"defense={'green' if defense_ok else 'halted'} "
        f"shield={'green' if shield_ok else 'halted'} "
        f"vault={vault_tag} "
        f"staging={staging_tag} "
        f"owner={owner_tag} "
        f"khattri_gate={'cleared' if vip_cleared else 'halted'} "
        f"air_gapped=true "
        f"publish_authorized=false "
        f"auto_upload=false"
    )


def format_vip_escort_line(report: dict[str, Any]) -> str:
    """Emit the owner-approved Khattri-Gate baton-passing escort alert line."""
    gate = report.get("security_posture", {}).get("khattri_vip_gate", {})
    consign = gate.get("consignments", {})
    ready_n = len(consign.get("ch1_ready_slots", []))
    pending_n = len(consign.get("ch1_pending_slots", []))
    if gate.get("cleared"):
        throttle_note = " throttled=true" if report.get("throttled") else ""
        return (
            f"[KHATTRI-GATE CLEARED] {VIP_ESCORT_CALLOUT} "
            f"(ch1_ready={ready_n} ch1_pending={pending_n} ch2={consign.get('ch2_active_episode')} publish_authorized=false{throttle_note})"
        )
    return "[KHATTRI-GATE HALTED] STOPPER ENGAGED — Consignment held at checkpost (publish_authorized=false)"


DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KHATTRI SOVEREIGN CORE v11 — Live Chain · Bridge · Channels</title>
<style>
  :root{--bg:#090b10;--card:#121622;--gold:#f4c453;--green:#2fe38c;--red:#ff5d73;--muted:#98a4bc;--txt:#f3f6fc;--line:#232b42}
  *{box-sizing:border-box;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
  body{margin:0;padding:24px;background:radial-gradient(circle at top,#181f33 0%,var(--bg) 60%);color:var(--txt)}
  .wrap{max-width:1100px;margin:0 auto}
  .hero{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border:1px solid #262f47;background:var(--card);padding:20px 24px;border-radius:16px}
  h1{margin:0;font-size:20px;color:var(--gold);letter-spacing:.4px}
  .sub{margin:4px 0 0;font-size:13px;color:var(--muted)}
  .badge{padding:8px 14px;border-radius:999px;font-weight:700;font-size:13px;background:#103526;color:var(--green);border:1px solid #247852}
  .badge.bad{background:#3a121b;color:var(--red);border-color:#8b273c}
  h2{font-size:12px;text-transform:uppercase;letter-spacing:1.1px;color:var(--gold);margin:22px 0 8px;font-weight:700}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
  .lbl{font-size:11px;text-transform:uppercase;letter-spacing:.7px;color:var(--muted)}
  .val{font-size:15px;font-weight:700;margin-top:6px;color:var(--txt);word-break:break-word}
  .ok{color:var(--green)} .warn{color:var(--gold)} .bad{color:var(--red)}
  .foot{margin-top:20px;font-size:12px;color:var(--muted);display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px}
  code{color:var(--gold)}
  .stamp{margin-top:10px;font-size:11px;color:var(--muted)}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div>
      <h1>KHATTRI SOVEREIGN CORE v11 — LIVE CHAIN · BRIDGE · CHANNELS</h1>
      <div class="sub">Single-Owner Exclusive Loyalty · Read-Only Outer Legal Shield · Zero Secrets Exposed</div>
      <div class="stamp">Schema v<span id="schema">11</span> · refreshed <span id="stamp">—</span></div>
    </div>
    <div id="gate" class="badge">CHECKING LIVE SHIELD...</div>
  </div>

  <h2>Safety — the four that must never flip</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Publish</div><div id="lock_publish" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Delete</div><div id="lock_delete" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Wipe</div><div id="lock_wipe" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Auto upload</div><div id="lock_upload" class="val ok">—</div></div>
  </div>

  <h2>Sovereign layers — live, real-measured (kit v11.11+)</h2>
  <div class="grid">
    <div class="card"><div class="lbl">L1 · File integrity</div><div id="sov_l1" class="val">—</div></div>
    <div class="card"><div class="lbl">L2 · VAJRA chain + TPM</div><div id="sov_l2" class="val">—</div></div>
    <div class="card"><div class="lbl">L3 · Thermal/power/storage</div><div id="sov_l3" class="val">—</div></div>
    <div class="card"><div class="lbl">L4 · 3-2-1-1-0 backup</div><div id="sov_l4" class="val">—</div></div>
    <div class="card"><div class="lbl">L5 · Secret firewall</div><div id="sov_l5" class="val">—</div></div>
    <div class="card"><div class="lbl">L6 · Atomic updater</div><div id="sov_l6" class="val">—</div></div>
    <div class="card"><div class="lbl">Health doctor</div><div id="sov_health" class="val">—</div></div>
    <div class="card"><div class="lbl">L7 · This command center</div><div id="sov_l7" class="val ok">—</div></div>
  </div>

  <h2>Trading Paper · read-only display (RULE 15 Zero-Mix)</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Paper status</div><div id="trade_state" class="val">—</div></div>
    <div class="card"><div class="lbl">Mode</div><div id="trade_mode" class="val">—</div></div>
    <div class="card"><div class="lbl">Updated</div><div id="trade_updated" class="val">—</div></div>
    <div class="card"><div class="lbl">Detail</div><div id="trade_detail" class="val">—</div></div>
  </div>

  <h2>CH1 — Unfortunately Human · queue right now</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Channel state</div><div id="ch1_state" class="val">—</div></div>
    <div class="card"><div class="lbl">Next slot</div><div id="ch1_next" class="val warn">—</div></div>
    <div class="card"><div class="lbl">Ready / blocked</div><div id="ch1_ready" class="val">—</div></div>
    <div class="card"><div class="lbl">Pinned assets</div><div id="ch1_assets" class="val">—</div></div>
  </div>

  <h2>CH2 — ToonBaaZi</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Channel state</div><div id="ch2_state" class="val">—</div></div>
    <div class="card"><div class="lbl">Active episode</div><div id="ch2_ep" class="val">—</div></div>
  </div>

  <h2>Bridge · TRINETRA · VAJRA</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Laptop bridge contract</div><div id="bridge" class="val">—</div></div>
    <div class="card"><div class="lbl">TRINETRA + VAJRA mesh</div><div id="vajra" class="val">—</div></div>
    <div class="card"><div class="lbl">Remote laptop access</div><div id="remote" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Wipe lock · key-finder hold</div><div id="vault_locks" class="val">—</div></div>
  </div>

  <h2>Blind Inspector v11.1</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Loop state</div><div id="blind_state" class="val">—</div></div>
    <div class="card"><div class="lbl">File content read</div><div id="blind_read" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Protected zones</div><div id="blind_zones" class="val">—</div></div>
    <div class="card"><div class="lbl">Owner signature</div><div id="blind_sig" class="val">—</div></div>
    <div class="card"><div class="lbl">Manifest verified</div><div id="blind_manifest" class="val">—</div></div>
  </div>

  <h2>Agent swarm</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Verified agents</div><div id="agents" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Creative / runtime split</div><div id="agents_split" class="val">—</div></div>
    <div class="card"><div class="lbl">Director triad</div><div id="triad" class="val">—</div></div>
    <div class="card"><div class="lbl">Voice QC squad</div><div id="voice_qc" class="val">—</div></div>
  </div>

  <h2>Cleaning · healing · shield · heartbeat</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Auto-cleaner</div><div id="cleaner" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Self-defense</div><div id="defense" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Auto-heal</div><div id="heal" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Outer legal shield</div><div id="legal" class="val ok">—</div></div>
    <div class="card"><div class="lbl">Heartbeat cycle</div><div id="cycle" class="val">—</div></div>
    <div class="card"><div class="lbl">Single-owner loyalty</div><div id="loyalty" class="val warn">—</div></div>
  </div>

  <h2>Kit v11.27 — Multi-Drive Pool · Alerts · CTR Rescue · Stage-1</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Pool drives</div><div id="pool_count" class="val">—</div></div>
    <div class="card"><div class="lbl">Alerts fired</div><div id="alert_count" class="val">—</div></div>
    <div class="card"><div class="lbl">CTR rescues needed</div><div id="ctr_rescues" class="val">—</div></div>
    <div class="card"><div class="lbl">Stage-1 feeders ok</div><div id="feeders_ok" class="val">—</div></div>
  </div>

  <div class="foot">
    <span>Local Vault (<code>My-Vault-01</code>): Owner-Only Offline · Remote Laptop Backdoor: <code>NONE</code></span>
    <span>API: <code>/inspector</code> · <code>/defense</code> · <code>/sovereign</code> · <code>/livez</code> · <code>/readyz</code></span>
  </div>
</div>
<script>
function set(id, text, cls){
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text;
  el.className = 'val' + (cls ? ' ' + cls : '');
}
function yes(v){ return v ? 'YES' : 'NO'; }
function yesCls(v, invert){ const good = invert ? !v : v; return good ? 'ok' : 'bad'; }
// Sovereign layers: green ONLY for positively-good states; anything
// unreported/pending is amber; halt/fail/tamper words are red. An unknown
// future state is amber, never green — honest by default.
function sovCls(s){
  s = String(s || 'not_reported');
  if (/(halt|fail|breach|broken|critical|tamper|unverified|rollback_requested)/.test(s)) return 'bad';
  if (/(not_reported|unknown|pending|watching|throttled|attention|degraded|partial|^reported$)/.test(s)) return 'warn';
  return 'ok';
}
function sovShow(id, layers, key){
  const l = (layers && layers[key]) || {};
  const st = l.state || 'not_reported';
  set(id, st + (l.detail ? ' · ' + l.detail : ''), sovCls(st));
}
async function refresh(){
  try{
    const r = await fetch('./inspector', {cache:'no-store'});
    const d = await r.json();

    const g = document.getElementById('gate');
    g.textContent = d.ok ? 'SOVEREIGN GREEN · ' + d.khattri_gate : 'SHIELD HALTED';
    g.className = 'badge' + (d.ok ? '' : ' bad');

    // Safety locks: read the booleans, do not print a fixed string.
    set('lock_publish', d.publish_authorized ? 'ON — BREACH' : 'OFF',
        yesCls(d.publish_authorized, true));
    set('lock_delete', d.delete_existing_videos ? 'ON — BREACH' : 'OFF',
        yesCls(d.delete_existing_videos, true));
    set('lock_wipe', d.wipe_authorized ? 'ON — BREACH' : 'OFF',
        yesCls(d.wipe_authorized, true));
    set('lock_upload', d.auto_upload_enabled ? 'ON — BREACH' : 'OFF',
        yesCls(d.auto_upload_enabled, true));

    const sov = d.sovereign_layers || {};
    const sovL = sov.layers || {};
    sovShow('sov_l1', sovL, 'integrity');
    sovShow('sov_l2', sovL, 'vajra_trust');
    sovShow('sov_l3', sovL, 'governor');
    sovShow('sov_l4', sovL, 'backup');
    sovShow('sov_l5', sovL, 'firewall');
    sovShow('sov_l6', sovL, 'updater');
    sovShow('sov_health', sovL, 'health');
    sovShow('sov_l7', sovL, 'command_center');

    // Trading Paper: read-only display only. UNKNOWN unless the blind
    // paper-trading process reported; never green on missing data.
    const tp = d.trading_paper || {};
    const tpState = tp.state || 'not_reported';
    set('trade_state',
        tpState === 'reported'
          ? (tp.paper_only ? 'REPORTED · paper mode' : 'REPORTED · NOT paper mode')
          : tpState.toUpperCase().replace(/_/g, ' '),
        tpState === 'reported' ? (tp.paper_only ? 'ok' : 'warn') : '');
    set('trade_mode', (tp.mode || 'UNKNOWN').toUpperCase());
    const tf = tp.fields || {};
    set('trade_updated',
        tf.updated_utc || tf.generated_utc || tf.timestamp || 'UNKNOWN');
    const tpKeys = Object.keys(tf).filter(k =>
      k !== 'mode' && k !== 'updated_utc' && k !== 'generated_utc' &&
      k !== 'timestamp').slice(0, 3);
    set('trade_detail',
        tpKeys.length ? tpKeys.map(k => k + '=' + tf[k]).join(' · ') : '—');

    set('ch1_state', d.ch1_state || 'unknown');
    set('ch1_next', d.ch1_queue_next_slot || 'none ready',
        d.ch1_queue_next_slot ? 'warn' : 'bad');
    set('ch1_ready', (d.ch1_queue_state || 'unknown') + ' · ' +
        (d.ch1_queue_ready || 0) + ' ready · ' +
        (d.ch1_queue_blocked || 0) + ' blocked of ' + (d.ch1_queue_total || 0),
        d.ch1_queue_state === 'QUEUE_PLAN_UNAVAILABLE' ? 'bad' :
          ((d.ch1_queue_blocked || 0) ? 'warn' : 'ok'));
    set('ch1_assets', (d.ch1_pinned_assets == null ? '—' : d.ch1_pinned_assets) + ' pinned');

    set('ch2_state', d.ch2_state || 'unknown');
    set('ch2_ep', d.ch2_episode || '—');

    set('bridge', d.bridge_contract_verified ? 'VERIFIED' : 'NOT VERIFIED',
        yesCls(d.bridge_contract_verified));
    set('vajra', d.trinetra_vajra_verified ? 'VERIFIED' : 'NOT VERIFIED',
        yesCls(d.trinetra_vajra_verified));
    set('remote', d.remote_laptop_access_available ? 'OPEN — BREACH' : 'NONE',
        yesCls(d.remote_laptop_access_available, true));
    set('vault_locks', (d.wipe_lock_intact ? 'wipe HOLD' : 'wipe OPEN') + ' · ' +
        (d.key_finder_hold_intact ? 'key-finder HOLD' : 'key-finder OPEN'),
        (d.wipe_lock_intact && d.key_finder_hold_intact) ? 'ok' : 'bad');

    set('blind_state', d.blind_inspector_state || 'unknown');
    set('blind_read', d.blind_zero_content_read ? 'ZERO READ' : 'READING — BREACH',
        yesCls(d.blind_zero_content_read));
    set('blind_zones', (d.blind_protected_zones || 0) + ' excluded');
    set('blind_sig', d.owner_signature_bound ? 'ED25519 BOUND' : 'not bound',
        d.owner_signature_bound ? 'ok' : 'warn');
    set('blind_manifest', d.manifest_verified ? 'VERIFIED' : 'awaiting',
        d.manifest_verified ? 'ok' : 'warn');

    set('agents', (d.verified_agents || 0) + ' verified');
    set('agents_split', (d.verified_creative_agents || 0) + ' creative · ' +
        (d.verified_runtime_agents || 0) + ' runtime');
    set('triad', d.director_triad_intact ? 'INTACT' : 'BROKEN',
        yesCls(d.director_triad_intact));
    set('voice_qc', d.voice_qc_squad_intact ? 'INTACT' : 'BROKEN',
        yesCls(d.voice_qc_squad_intact));

    set('cleaner', d.auto_cleaner_state || 'CLEAN', d.auto_cleaner_ok ? 'ok' : 'bad');
    set('defense', d.self_defense_state || 'ARMED', d.self_defense_ok ? 'ok' : 'bad');
    set('heal', 'recovered ' + (d.auto_heal_recovered_errors || 0) +
        ' · restarts ' + (d.auto_heal_http_restarts || 0));
    set('legal', d.legal_compliance_clean ? '100% CLEAN' : 'CHECK REQUIRED',
        d.legal_compliance_clean ? 'ok' : 'warn');
    set('cycle', 'Cycle #' + d.cycle + ' · schema v' + d.schema_version);
    set('loyalty', 'OWNER ONLY LOCKED', 'warn');

    // Kit v11.27: pool drives, alerts, CTR rescue, stage-1 feeders.
    set('pool_count', (d.pool_drive_count || 0) + ' drive' + ((d.pool_drive_count || 0) !== 1 ? 's' : ''));
    set('alert_count', (d.alert_hook && d.alert_hook.alert_count) || 0,
        (d.alert_hook && d.alert_hook.alert_count > 0) ? 'bad' : 'ok');
    set('ctr_rescues', (d.ctr_rescue && d.ctr_rescue.rescues_needed) || 0,
        (d.ctr_rescue && d.ctr_rescue.rescues_needed > 0) ? 'warn' : 'ok');
    const feeders = d.stage1_feeders || {};
    const feedersOk = Object.values(feeders).filter(f => f.ok).length;
    const feedersTotal = Object.keys(feeders).length;
    set('feeders_ok', feedersOk + '/' + feedersTotal,
        feedersOk === feedersTotal && feedersTotal > 0 ? 'ok' : 'warn');

    document.getElementById('schema').textContent = d.schema_version;
    document.getElementById('stamp').textContent = new Date().toLocaleTimeString();
  }catch(e){
    const g = document.getElementById('gate');
    g.textContent = 'INSPECTOR UNREACHABLE';
    g.className = 'badge bad';
  }
}
refresh(); setInterval(refresh, 5000);
</script>
</body>
</html>
"""


# Kit v11.39 phone bridge. A missing asset must still render a visible,
# fail-closed screen — never a black PWA splash. No secrets, no network calls.
PWA_FALLBACK_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>KHATTRI CORE — PWA BOOT</title></head>
<body style="margin:0;padding:24px;background:#050609;color:#f3f6fc;font:16px system-ui,sans-serif">
<div style="max-width:520px;margin:auto;border:1px solid #ffb74d;border-radius:14px;padding:18px">
<div style="color:#f4c453;font-weight:700">KHATTRI SOVEREIGN CORE</div>
<p style="color:#ffb74d">PWA assets missing — health UNKNOWN.</p>
<p>The worker is reachable, but the phone status files are missing or unconfirmed.
No status is claimed. Retry when the verified files are available.</p>
<p style="color:#98a4bc">Endpoint /inspector stays read-only. publish_authorized=false.</p>
</div></body></html>
"""
PWA_ICON_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
)


def _read_pwa_file(path: Path, limit: int) -> bytes:
    """Read only a small plain file on the selected local route, without repair."""
    def route() -> tuple:
        stamps = []
        for parent in reversed(path.parents):
            info = parent.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_ino <= 0
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("pwa_route_not_plain")
            stamps.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(stamps)

    def identity(info: os.stat_result) -> tuple:
        if (not stat.S_ISREG(info.st_mode) or info.st_ino <= 0 or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not 0 < info.st_size <= limit):
            raise ValueError("pwa_file_not_plain_or_bounded")
        # Path and descriptor ctime can differ on Windows. Compare their
        # shared fields, and check ctime separately within each view below.
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)

    parents = route()
    before = path.lstat()
    stamp = identity(before)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as handle:
        opened = os.fstat(handle.fileno())
        if identity(opened) != stamp or route() != parents:
            raise ValueError("pwa_file_changed")
        data = handle.read(opened.st_size + 1)
        after = os.fstat(handle.fileno())
        if identity(after) != stamp or after.st_ctime_ns != opened.st_ctime_ns:
            raise ValueError("pwa_file_changed")
    path_now = path.lstat()
    if (len(data) != before.st_size or identity(path_now) != stamp
            or path_now.st_ctime_ns != before.st_ctime_ns or route() != parents):
        raise ValueError("pwa_file_changed")
    return data


def _pwa_manifest_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("pwa_manifest_duplicate_field")
    return result


def _read_pwa_assets(root: Path | None) -> dict[str, bytes] | None:
    # Mode is tied to the running code, not to the presence of a loose file.
    # A packaged worker never borrows from repo, kit root, runtime or a peer.
    if root is None or root != ROOT:
        return None
    folder = root / PWA_SUBDIR if _PACKAGED_WORKER else root
    try:
        if _PACKAGED_WORKER:
            manifest_path = root.parent / "VERSION.json"
            raw = _read_pwa_file(manifest_path, 65_536)
            doc = json.loads(raw, object_pairs_hook=_pwa_manifest_object)
            if (not isinstance(doc, dict) or doc.get("schema") != "KHATTRI_KIT_VERSION_MANIFEST_V1"
                    or doc.get("publish_authorized") is not False or not isinstance(doc.get("files"), dict)
                    or not isinstance(doc.get("expected_files"), list)):
                return None
        assets = {}
        for name in PWA_ASSET_NAMES:
            if _PACKAGED_WORKER:
                rel = f"app/{PWA_SUBDIR}/{name}"
                row = doc["files"].get(rel)
                if rel not in doc["expected_files"] or not isinstance(row, dict) or row.get("present") is not True:
                    return None
            data = _read_pwa_file(folder / name, PWA_ASSET_LIMIT_BYTES)
            if _PACKAGED_WORKER and (type(row.get("bytes")) is not int or row["bytes"] != len(data)
                                     or row.get("sha256") != hashlib.sha256(data).hexdigest()):
                return None
            assets[name] = data
        if _PACKAGED_WORKER and _read_pwa_file(manifest_path, 65_536) != raw:
            return None
        return assets
    except (OSError, ValueError, RecursionError):
        return None


def _read_pwa_asset(root: Path | None, name: str) -> bytes | None:
    if name not in PWA_ASSET_NAMES:
        return None
    return (_read_pwa_assets(root) or {}).get(name)


def _phone_asset_state(root: Path | None) -> str:
    if _read_pwa_assets(root) is None:
        return "PWA_ASSET_MISSING_FALLBACK_VISIBLE"
    return "PWA_READY" if _PACKAGED_WORKER else "PWA_SOURCE_AVAILABLE"


def _current_pwa_report(state_ref: dict[str, Any]) -> dict[str, Any] | None:
    """Use only the current worker cycle's fresh in-memory report."""
    live = state_ref.get("live_readiness")
    cycle = state_ref.get("cycle")
    if (not isinstance(live, dict) or live.get("schema") != "KHATTRI_LIVE_READINESS_V1"
            or type(cycle) is not int or cycle < 1
            or type(live.get("cycle")) is not int or live["cycle"] != cycle):
        return None
    stamp = live.get("generated_utc")
    if not isinstance(stamp, str) or not _PWA_REPORT_UTC.fullmatch(stamp):
        return None
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    age = (datetime.now(timezone.utc) - at).total_seconds()
    return live if 0 <= age <= PWA_REPORT_MAX_AGE_SECONDS else None


def _pwa_payload(state_ref: dict[str, Any]) -> bytes:
    live = _current_pwa_report(state_ref)
    if live is not None:
        return json.dumps(live, sort_keys=True).encode("utf-8")
    unknown = {
        "schema": "KHATTRI_LIVE_READINESS_V1",
        "generated_utc": None,
        "health": "UNKNOWN",
        "laptop_live": None,
        "phone_bridge_ok": None,
        "cycle_ok": False,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "wipe_authorized": False,
        "owner_signature_bound": False,
        "network_calls": 0,
        "uploads_performed": 0,
    }
    return json.dumps(unknown, sort_keys=True).encode("utf-8")


def _start_health_server(host: str, port: int, state_ref: dict[str, Any], lock: Lock,
                         pwa_dir: Path | None = None) -> HTTPServer:
    if host not in ALLOWED_HEALTH_HOSTS:
        raise ValueError("health host must be 127.0.0.1 or 0.0.0.0")
    if not (1 <= port <= 65535):
        raise ValueError("health port out of bounds")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_hardened(self, code: int, ctype: str, body: bytes, *, extra_headers: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; base-uri 'none'",
            )
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(body)

        def _reject_write_method(self) -> None:
            self._send_hardened(
                405,
                "application/json",
                b'{"error":"method_not_allowed","read_only":true,"publish_authorized":false}\n',
                extra_headers={"Allow": "GET, HEAD"},
            )

        def do_POST(self) -> None:  # noqa: N802
            self._reject_write_method()

        def do_PUT(self) -> None:  # noqa: N802
            self._reject_write_method()

        def do_DELETE(self) -> None:  # noqa: N802
            self._reject_write_method()

        def do_PATCH(self) -> None:  # noqa: N802
            self._reject_write_method()

        def do_HEAD(self) -> None:  # noqa: N802
            if len(self.path) > MAX_HTTP_PATH_LEN or ".." in self.path:
                self._send_hardened(404, "application/json", b"")
                return
            if self.path == "/manifest.json":
                if _read_pwa_asset(pwa_dir, "manifest.json") is None:
                    self._send_hardened(503, "application/json", b"")
                else:
                    self._send_hardened(200, "application/manifest+json", b"")
            elif self.path in ("/", "/index.html", "/livez", "/readyz", "/inspector", "/defense", "/sovereign", "/one-roof") or self.path in PWA_ROUTES:
                self._send_hardened(200, "application/json", b"")
            else:
                self._send_hardened(404, "application/json", b"")

        def do_GET(self) -> None:  # noqa: N802
            if len(self.path) > MAX_HTTP_PATH_LEN or ".." in self.path:
                self._send_hardened(404, "application/json", b'{"error":"not_found"}\n')
                return
            ctype = "application/json"
            if self.path in ("/", "/index.html"):
                body = DASHBOARD_HTML.encode("utf-8")
                ctype = "text/html; charset=utf-8"
                code = 200
            elif self.path in ("/phone", "/live", "/live-status.html"):
                raw = _read_pwa_asset(pwa_dir, "live-status.html")
                body = raw if raw is not None else PWA_FALLBACK_HTML.encode("utf-8")
                ctype = "text/html; charset=utf-8"
                code = 200
            elif self.path == "/manifest.json":
                raw = _read_pwa_asset(pwa_dir, "manifest.json")
                if raw is not None:
                    body, ctype, code = raw, "application/manifest+json", 200
                else:
                    body, code = b'{"error":"pwa_assets_unavailable"}\n', 503
            elif self.path == "/live-readiness.json":
                with lock:
                    body = _pwa_payload(state_ref)
                ctype = "application/json"
                code = 200
            elif self.path == "/apple-touch-icon.png":
                body = PWA_ICON_PNG
                ctype = "image/png"
                code = 200
            elif self.path == "/favicon.ico":
                body = b""
                ctype = "image/x-icon"
                code = 204
            elif self.path == "/livez":
                body = b'{"live":true,"worker":"ch1_ch2_readiness","schema_version":11,"publish_authorized":false}\n'
                code = 200
            elif self.path == "/readyz":
                with lock:
                    ready = bool(state_ref.get("ok"))
                body = (
                    b'{"ready":true,"schema_version":11,"publish_authorized":false}\n'
                    if ready
                    else b'{"ready":false,"schema_version":11,"publish_authorized":false}\n'
                )
                code = 200 if ready else 503
            elif self.path == "/defense":
                with lock:
                    def_snap = {
                        "schema_version": 11,
                        "single_owner_loyalty": SINGLE_OWNER_LOYALTY_MODE,
                        "live": True,
                        "ok": bool(state_ref.get("ok")),
                        "cycle": int(state_ref.get("cycle", 0)),
                        "auto_cleaner_ok": bool(state_ref.get("auto_cleaner_ok", True)),
                        "auto_cleaner_state": str(state_ref.get("auto_cleaner_state", "STARTING")),
                        "swept_temp_files": int(state_ref.get("swept_temp_files", 0)),
                        "ledger_rotated": bool(state_ref.get("ledger_rotated", False)),
                        "permanent_delete_owner_data": False,
                        "self_defense_ok": bool(state_ref.get("self_defense_ok", True)),
                        "self_defense_state": str(state_ref.get("self_defense_state", "STARTING")),
                        "code_integrity_verified": bool(state_ref.get("code_integrity_verified", True)),
                        "ledger_chain_verified": bool(state_ref.get("ledger_chain_verified", True)),
                        "http_read_only_hardened": True,
                        "auto_heal_state": "AUTO_HEAL_WATCHDOG_ARMED",
                        "auto_heal_recovered_errors": int(state_ref.get("auto_heal_recovered_errors", 0)),
                        "auto_heal_http_restarts": int(state_ref.get("auto_heal_http_restarts", 0)),
                        "owner_signature_bound": bool(state_ref.get("owner_signature_bound", False)),
                        "sacred_exclusion_zones_count": len(BLIND_FORBIDDEN_ZONES),
                        "publish_authorized": False,
                        "delete_existing_videos": False,
                        "wipe_authorized": False,
                    }
                body = (json.dumps(def_snap, sort_keys=True) + "\n").encode("utf-8")
                code = 200 if def_snap["ok"] else 503
            elif self.path == "/inspector":
                phone_asset_state = _phone_asset_state(pwa_dir)
                with lock:
                    snap = {
                        "schema_version": 11,
                        "kingdom_mode": "SOVEREIGN_OWNER_CENTERED_OUTER_SHIELD",
                        "single_owner_loyalty": SINGLE_OWNER_LOYALTY_MODE,
                        "owner_friction_mode": "ZERO_FALSE_BLOCKS_OWNER_AT_CENTER",
                        "live": True,
                        "ok": bool(state_ref.get("ok")),
                        "cycle": int(state_ref.get("cycle", 0)),
                        "inspector_state": str(state_ref.get("inspector_state", "STARTING")),
                        "verified_agents": int(state_ref.get("verified_agents", 0)),
                        "verified_creative_agents": int(state_ref.get("verified_creative_agents", 0)),
                        "verified_runtime_agents": int(state_ref.get("verified_runtime_agents", 0)),
                        "chief_director_triad": sorted(REQUIRED_CHIEF_DIRECTOR_TRIAD),
                        "director_triad_intact": bool(state_ref.get("director_triad_intact", False)),
                        "voice_qc_squad_intact": bool(state_ref.get("voice_qc_squad_intact", False)),
                        "strict_voice_qc_verified": bool(state_ref.get("strict_voice_qc_verified", False)),
                        "laptop_sovereign_state": str(state_ref.get("laptop_sovereign_state", "STARTING")),
                        "key_finder_hold_intact": bool(state_ref.get("key_finder_hold_intact", False)),
                        "wipe_lock_intact": bool(state_ref.get("wipe_lock_intact", False)),
                        "blind_inspector_state": str(state_ref.get("blind_inspector_state", "STARTING")),
                        "zero_content_read_enforced": True,
                        "owner_signature_bound": bool(state_ref.get("owner_signature_bound", False)),
                        "owner_identity_state": str(state_ref.get("owner_identity_state", "STARTING")),
                        "manifest_verified": bool(state_ref.get("manifest_verified", False)),
                        "perimeter_shield_state": str(state_ref.get("perimeter_shield_state", "STARTING")),
                        "legal_compliance_clean": bool(state_ref.get("legal_compliance_clean", False)),
                        "auto_cleaner_ok": bool(state_ref.get("auto_cleaner_ok", True)),
                        "auto_cleaner_state": str(state_ref.get("auto_cleaner_state", "AUTO_CLEANER_MONITOR_CLEAN")),
                        "self_defense_ok": bool(state_ref.get("self_defense_ok", True)),
                        "self_defense_state": str(state_ref.get("self_defense_state", "SELF_DEFENSE_ARMED_GREEN")),
                        "auto_heal_recovered_errors": int(state_ref.get("auto_heal_recovered_errors", 0)),
                        "auto_heal_http_restarts": int(state_ref.get("auto_heal_http_restarts", 0)),
                        "sacred_exclusion_zones_count": len(BLIND_FORBIDDEN_ZONES),
                        "delete_existing_videos": False,
                        "wipe_authorized": False,
                        "dead_man_advisory_window_hours": DEAD_MAN_ADVISORY_WINDOW_HOURS,
                        "remote_laptop_access_available": False,
                        "active_pillars": list(ACTIVE_PILLARS),
                        "deferred_pillars_blocked": list(EXCLUDED_PILLARS),
                        "owner_final_clip_gate": True,
                        "khattri_gate": str(state_ref.get("khattri_gate", "HALTED")),
                        "publish_authorized": False,
                        "auto_upload_enabled": False,
                        # --- live detail the old twelve tiles could not show ---
                        "bridge_contract_verified": bool(
                            state_ref.get("bridge_contract_verified", False)),
                        "trinetra_vajra_verified": bool(
                            state_ref.get("trinetra_vajra_verified", False)),
                        # Local asset consistency only, not live bridge proof.
                        "phone_pwa_state": phone_asset_state,
                        "phone_pwa_url": "/phone",
                        "phone_readiness_source": ("worker_cycle" if _current_pwa_report(state_ref) is not None
                                                   else "fail_closed_unknown"),
                        "blind_zero_content_read": bool(
                            state_ref.get("blind_zero_content_read", True)),
                        "blind_mode_enforced": bool(
                            state_ref.get("blind_mode_enforced", True)),
                        "blind_protected_zones": int(
                            state_ref.get("blind_protected_zones", 0)),
                        "ch1_state": state_ref.get("ch1_state"),
                        "ch1_queue_state": state_ref.get("ch1_queue_state", "unknown"),
                        "ch1_pinned_assets": state_ref.get("ch1_pinned_assets"),
                        "ch2_state": state_ref.get("ch2_state"),
                        "ch2_episode": state_ref.get("ch2_episode"),
                        "ch1_queue_next_slot": state_ref.get("ch1_queue_next_slot"),
                        "ch1_queue_ready": int(state_ref.get("ch1_queue_ready", 0) or 0),
                        "ch1_queue_blocked": int(state_ref.get("ch1_queue_blocked", 0) or 0),
                        "ch1_queue_total": int(state_ref.get("ch1_queue_total", 0) or 0),
                        "sovereign_layers": state_ref.get("sovereign_layers", {}),
                        "trading_paper": state_ref.get("trading_paper", {}),
                        "one_roof": state_ref.get("one_roof", {}),
                    }
                body = (json.dumps(snap, sort_keys=True) + "\n").encode("utf-8")
                code = 200 if snap["ok"] else 503
            elif self.path == "/one-roof":
                with lock:
                    roof = state_ref.get("one_roof")
                    payload = {
                        "schema": ONE_ROOF_PROBE_SCHEMA,
                        "schema_version": 11,
                        "live": True,
                        "ok": bool(state_ref.get("ok")),
                        "cycle": int(state_ref.get("cycle", 0)),
                        "one_roof": (roof if isinstance(roof, dict) else {
                            "schema": ONE_ROOF_PROBE_SCHEMA,
                            "ok": False,
                            "state": "NOT_REPORTED",
                        }),
                        "publish_authorized": False,
                        "trading_unlocked": False,
                        "uploads_performed": 0,
                        "review_only": True,
                    }
                body = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
                code = 200
            elif self.path == "/sovereign":
                # Unified sovereign command center (kit v11.11+): the 7
                # infrastructure layers quoted fresh every worker cycle.
                # Read-only; unreported layers stay "not_reported", never green.
                with lock:
                    layers = state_ref.get("sovereign_layers", {})
                    sov = {
                        "schema_version": 11,
                        "live": True,
                        "ok": bool(state_ref.get("ok")),
                        "cycle": int(state_ref.get("cycle", 0)),
                        "layers": (layers.get("layers", {}) if isinstance(layers, dict) else {}),
                        "unreported": (layers.get("unreported", []) if isinstance(layers, dict) else []),
                        "generated_utc": (layers.get("generated_utc") if isinstance(layers, dict) else None),
                        "publish_authorized": False,
                        "uploads_performed": 0,
                        "review_only": True,
                    }
                body = (json.dumps(sov, sort_keys=True) + "\n").encode("utf-8")
                code = 200
            else:
                body = b'{"error":"not_found"}\n'
                code = 404
            self._send_hardened(code, ctype, body)

    class ExclusiveWindowsHTTPServer(HTTPServer):
        allow_reuse_address = False
        allow_reuse_port = False

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    server_class = ExclusiveWindowsHTTPServer if os.name == "nt" else HTTPServer
    server = server_class((host, port), Handler)
    srv_thread = Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    server._khattri_thread = srv_thread  # type: ignore[attr-defined]
    return server


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Air-gapped CH1+CH2 readiness monitor (local runtime writes only; no cloud publishing)")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root path")
    parser.add_argument("--once", action="store_true", help="Run a single cycle and exit")
    parser.add_argument("--summary-only", action="store_true", help="Emit scanner-safe 1-line summary")
    parser.add_argument("--publisher-readiness", action="store_true",
                        help="Standalone declared-input check; no monitor, credentials, tasks or network")
    parser.add_argument("--interval", type=int, default=300, help="Seconds between cycles (60-3600)")
    parser.add_argument("--max-cycles", type=int, default=0, help="0 = continuous 24/7 loop")
    parser.add_argument("--health-host", default="127.0.0.1", help="Health bind host (127.0.0.1 or 0.0.0.0)")
    parser.add_argument("--health-port", type=int, default=0, help="Optional loopback health server port")
    parser.add_argument("--vault-path", type=Path, default=None, help="Optional outside-repo autopilot.secret_vault file to monitor read-only")
    parser.add_argument("--ledger-path", type=Path, default=None, help="Optional outside-repo hash-chained JSONL audit ledger path")
    parser.add_argument("--staging-dir", type=Path, default=None, help="Optional outside-repo staging directory for 0-byte/duplicate/secret SHA-256 audit")
    parser.add_argument("--runtime-dir", type=Path, default=None, help="Optional outside-repo runtime directory for heartbeat, alerts, and Stage-1 feeders")
    parser.add_argument("--owner-pubkey", type=Path, default=None, help="Optional outside-repo Ed25519 owner public key PEM")
    parser.add_argument("--owner-attestation", type=Path, default=None, help="Optional outside-repo signed owner attestation JSON")
    parser.add_argument("--owner-signature", type=Path, default=None, help="Optional outside-repo Ed25519 detached signature file")
    parser.add_argument("--require-owner-signature", action="store_true", help="Fail closed unless valid Ed25519 owner signature is verified")
    parser.add_argument("--voice-qc-path", type=Path, default=None, help="Optional outside-repo CH2 strict voice anti-similarity & emotion direction JSON")
    parser.add_argument("--blind-manifest-path", type=Path, default=None, help="Optional outside-repo metadata-only blind laptop folder manifest JSON")
    parser.add_argument("--clean-dir", type=Path, default=None, help="Optional outside-repo disposable runtime scratch dir for safe non-destructive temp/cache cleaning")
    parser.add_argument("--clean-max-age-seconds", type=int, default=3600, help="Minimum file age in seconds before disposable scratch temp sweep (default 3600)")
    parser.add_argument("--heartbeat-path", type=Path, default=None, help="Optional outside-repo atomic JSON heartbeat path for 24/7 external watchdogs")
    parser.add_argument("--live-dir", type=Path, default=None, help="Optional outside-repo dir for live-readiness.json + live-status.html (PWA) mirror")
    parser.add_argument("--open-browser", action="store_true", help="Open local loopback dashboard in default browser when health-host is 127.0.0.1")
    parser.add_argument("--vip-escort", action="store_true", help="Emit Khattri-Gate VIP baton-passing escort alert line")
    return parser.parse_args(argv)


def _open_local_dashboard_if_safe(host: str, port: int, open_browser: bool) -> bool:
    """Open strictly loopback http://127.0.0.1:<port>/ only when explicitly requested."""
    if not open_browser or host != "127.0.0.1" or not (1 <= port <= 65535):
        return False
    try:
        return bool(webbrowser.open(f"http://127.0.0.1:{port}/"))
    except OSError:
        return False


# ===========================================================================
# CLOUD AUTO-PUBLISHER READINESS MODULE  (isolation: RULE 15 Zero-Mix)
#
# WHAT THIS IS: dry-run checks of declared credential input names, scope labels
# and ledger paths. These declarations do not prove isolation of real secrets,
# media or accounts. The module describes a planned upload but cannot execute it.
#
# WHAT THIS IS NOT: a working uploader, and never a claim that one is running.
# There is no live OAuth client here, no googleapiclient, no network call, and
# no code path that reaches a publishing endpoint. `publish_authorized` stays
# false in every pillar, and flipping it is not possible from this module --
# `plan_publish` refuses by construction, not by a flag it could flip itself.
#
# The honest boundary: this closes the "structure is missing" gap. It does NOT
# close the "cloud is not deployed" gap, which needs Owner hosting, real OAuth
# credentials and a deliberate reviewed activation.
# ===========================================================================

PUBLISHER_PILLAR_PREFIXES = {
    "CH1": "YT_",
    "CH2": "YT_",
    "INSTAGRAM": "META_",
    "FACEBOOK": "META_FB_",
}
# RULE 15: dry-run input names only. CH2 does not inherit CH1's client
# descriptor or token, and Instagram cannot use Facebook's names.
PUBLISHER_REQUIRED_CREDENTIALS = {
    "CH1": ("YT_CREDENTIALS", "YT_TOKENS_MAIN", "EXPECTED_CHANNEL_ID"),
    "CH2": ("YT_CREDENTIALS_CH2", "YT_TOKENS_CH2", "EXPECTED_CHANNEL_ID_CH2"),
    "INSTAGRAM": ("META_ACCESS_TOKEN", "META_IG_USER_ID"),
    "FACEBOOK": ("META_FB_ACCESS_TOKEN", "META_FB_PAGE_ID"),
}
PUBLISHER_PILLARS = tuple(PUBLISHER_REQUIRED_CREDENTIALS)
# Logical names for a separately approved managed store. These are not paths,
# proof of provisioning, or instructions to put credentials in environment variables.
PUBLISHER_VAULT_NAMESPACES = {
    "CH2": "publisher/ch2",
    "INSTAGRAM": "publisher/instagram",
    "FACEBOOK": "publisher/facebook",
}
# Proposed capability names, not proof of an actual least-privilege grant.
# Some providers bundle operations in one scope (e.g. pages_manage_posts).
# This dry-run worker implements no writes, edits or deletions.
PUBLISHER_SCOPES = {
    "CH1": ("https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly"),
    "CH2": ("https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly"),
    "INSTAGRAM": ("instagram_content_publish", "instagram_basic"),
    "FACEBOOK": ("pages_manage_posts", "pages_read_engagement"),
}
PUBLISHER_FORBIDDEN_SCOPE_TOKENS = (
    "force-ssl.delete", "youtube.force-ssl", ".delete", "manage_pages_bulk",
    "business_management", "ads_management", "instagram_manage_messages",
)
# A credential file must never live inside the Git tree, and never be a .pem.
PUBLISHER_SECRET_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".kdbx"})
PUBLISHER_MAX_PLAN_BYTES = 262_144


class PublisherRefused(Exception):
    """Raised whenever a publish attempt is not permitted. Always fail closed."""


def _required_managed_vault_namespace(pillar: str) -> str | None:
    if pillar in ("CH2", "INSTAGRAM", "FACEBOOK"):
        return f"publisher/{pillar.lower()}"
    # The legacy CH1 private-vault loader is not a managed binding.
    return None


def publisher_isolation_report() -> dict[str, Any]:
    """Check declared names and labels, not real account/credential separation."""
    credential_overlaps: list[str] = []
    scope_overlaps: list[str] = []
    names = list(PUBLISHER_PILLARS)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            shared = ({key.casefold() for key in PUBLISHER_REQUIRED_CREDENTIALS[left]}
                      & {key.casefold() for key in PUBLISHER_REQUIRED_CREDENTIALS[right]})
            if shared:
                credential_overlaps.append(f"{left}/{right} share input names {sorted(shared)}")
            if (left, right) == ("CH1", "CH2"):
                # These two accounts use the same YouTube API capability names.
                # That does not justify sharing a client binding, token or target.
                continue
            shared_scopes = set(PUBLISHER_SCOPES[left]) & set(PUBLISHER_SCOPES[right])
            if shared_scopes:
                scope_overlaps.append(f"{left}/{right} share scopes {sorted(shared_scopes)}")
    # A namespace must be the one for this pillar, not merely well-formed
    # and different from the other declarations.
    invalid_vault_namespaces = sorted(
        pillar for pillar in names
        if PUBLISHER_VAULT_NAMESPACES.get(pillar) != _required_managed_vault_namespace(pillar)
    )
    vaults = {namespace.strip().casefold() for namespace in PUBLISHER_VAULT_NAMESPACES.values()
              if isinstance(namespace, str)}
    distinct_vaults = len(vaults) == len(PUBLISHER_VAULT_NAMESPACES)
    isolated_vaults = not invalid_vault_namespaces and distinct_vaults
    isolated_ledgers = len({publisher_ledger_path(Path("."), p) for p in names}) == len(names)
    overlaps = credential_overlaps + scope_overlaps
    overlaps.extend(f"{pillar} managed vault namespace missing or invalid" for pillar in invalid_vault_namespaces)
    if not distinct_vaults:
        overlaps.append("managed vault namespace collision or invalid type")
    if not isolated_ledgers:
        overlaps.append("publisher ledger path collision")
    return {
        "ok": not overlaps,
        "pillars": names,
        "isolated_credentials": not credential_overlaps,
        "isolated_scopes": not scope_overlaps,
        "isolated_ledgers": isolated_ledgers,
        "isolated_vault_namespaces": isolated_vaults,
        "invalid_vault_namespaces": invalid_vault_namespaces,
        "check_scope": "declared_names_only",
        "live_bindings_verified": False,
        "overlaps": overlaps,
    }


def publisher_scope_audit(pillar: str) -> list[str]:
    """Return every scope problem for one pillar. Destructive scopes are refused."""
    problems: list[str] = []
    if pillar not in PUBLISHER_SCOPES:
        return [f"unknown pillar: {pillar}"]
    for scope in PUBLISHER_SCOPES[pillar]:
        lowered = scope.lower()
        for bad in PUBLISHER_FORBIDDEN_SCOPE_TOKENS:
            if bad.lower() in lowered:
                problems.append(f"{pillar} requests a destructive scope: {scope}")
    return problems


def publisher_credential_readiness(pillar: str, env: dict[str, str] | None = None,
                                   root: Path | None = None) -> dict[str, Any]:
    """Check input names only; no vault, secret value or account access.

    Iterating keys rather than looking them up avoids accessing env values.
    Names can be empty, stale or belong to the wrong account. Neither their
    presence nor a local vault permission probe verifies a publish identity.
    """
    required = PUBLISHER_REQUIRED_CREDENTIALS.get(pillar)
    if required is None:
        return {"pillar": pillar, "ready": False, "missing": ["unknown pillar"],
                "values_read": False}
    names = set(os.environ if env is None else env)
    missing = [name for name in required if name not in names]
    # Report the expected label, never an unvalidated declaration.
    vault_namespace = _required_managed_vault_namespace(pillar)
    return {
        "pillar": pillar,
        "ready": False,
        "missing": missing,
        "required": list(required),
        "environment_names_complete": not missing,
        "required_vault_namespace": vault_namespace,
        "vault_binding_verified": False,
        "account_binding_verified": False,
        "values_read": False,
        "secret_printed": False,
    }


def publisher_ledger_path(root: Path, pillar: str) -> Path:
    """One append-only ledger per pillar. Never a shared file."""
    if pillar not in PUBLISHER_REQUIRED_CREDENTIALS:
        raise PublisherRefused(f"unknown pillar: {pillar}")
    return Path(root) / "state" / "publisher" / f"{pillar.lower()}-ledger.jsonl"


def _publisher_file_ok(path: Path, root: Path) -> tuple[bool, str]:
    """A master must exist, be a real file, and stay outside the Git tree."""
    try:
        resolved = Path(path).resolve()
        resolved.relative_to(Path(root).resolve())
        inside_repo = True
    except (OSError, ValueError):
        resolved = Path(path)
        inside_repo = False
    if inside_repo:
        return False, "asset lives inside the Git tree; masters are not committed"
    if not resolved.is_file():
        return False, "asset file not present"
    if resolved.suffix.lower() in PUBLISHER_SECRET_SUFFIXES:
        return False, "asset looks like private key material (RULE 10)"
    if resolved.stat().st_size > 512 * 1024 * 1024:
        return False, "asset larger than the accepted master size"
    return True, ""


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def plan_publish(pillar: str, slot: dict[str, Any], *, root: Path = ROOT,
                 allowlist: tuple[str, ...] | None = None,
                 env: dict[str, str] | None = None) -> dict[str, Any]:
    """Compute the exact upload that would happen, and refuse to perform it.

    The return value is a plan, never an action. `performed` is always False and
    `publish_authorized` is always False -- there is no argument to this function
    that makes it upload anything.
    """
    if pillar not in PUBLISHER_REQUIRED_CREDENTIALS:
        raise PublisherRefused(f"unknown pillar: {pillar}")
    if not isinstance(slot, dict):
        raise PublisherRefused("slot must be an object")

    refusals = publisher_scope_audit(pillar)
    if not publisher_isolation_report()["ok"]:
        refusals.append("declared pillar isolation check failed")

    title = slot.get("primary_title")
    if not isinstance(title, str) or not title.strip():
        refusals.append("slot has no primary title")
    backup = slot.get("backup_title")
    if not isinstance(backup, str) or not backup.strip():
        refusals.append("slot has no backup title (RULE 16)")

    expected_digest = slot.get("sha256")
    if not _well_formed_digest(expected_digest):
        refusals.append("slot has no valid master digest")

    asset_path = slot.get("asset_path")
    computed_digest = None
    if not isinstance(asset_path, str) or not asset_path.strip():
        refusals.append("slot has no local asset_path to upload from")
    else:
        ok, why = _publisher_file_ok(Path(asset_path), root)
        if not ok:
            refusals.append(why)
        else:
            computed_digest = _sha256_path(Path(asset_path))
            if expected_digest and computed_digest != expected_digest:
                refusals.append("asset digest does not match the declared digest")

    if allowlist is not None and pillar not in allowlist:
        refusals.append(f"pillar {pillar} is not in the activation allowlist")

    credentials = publisher_credential_readiness(pillar, env=env, root=root)
    if credentials["missing"]:
        refusals.append("credential input names not supplied: " + ", ".join(credentials["missing"]))
    if not credentials["account_binding_verified"]:
        refusals.append("provider account binding not verified")
    if credentials["required_vault_namespace"] is not None and not credentials["vault_binding_verified"]:
        refusals.append("pillar-specific managed vault binding not verified")

    # RULE 15: the slot must belong to the pillar being planned. Without this a
    # CH1 master could be handed to the CH2 planner and uploaded under the
    # Toonbaazi channel -- the exact cross-pillar reuse the air gap forbids.
    slot_pillar = slot.get("pillar")
    if slot_pillar is not None and slot_pillar != pillar:
        refusals.append(
            f"slot belongs to {slot_pillar}, not {pillar} (RULE 15 zero-mix)")

    # RULE 11: CH1 is English only, no dubbing, no translated captions.
    # IG and FB are en-US too and are held to the same language lock; CH2 is the
    # only pillar that may carry Hindi, and it may never be dubbed.
    if pillar == "CH1":
        if slot.get("language") not in (None, "en-US"):
            refusals.append("CH1 language must stay en-US (RULE 11)")
        if slot.get("dubbing") is True:
            refusals.append("CH1 dubbing must stay false (RULE 11)")
    elif pillar in ("INSTAGRAM", "FACEBOOK"):
        if slot.get("language") not in (None, "en-US"):
            refusals.append(f"{pillar} language must stay en-US (RULE 11)")
        if slot.get("dubbing") is True:
            refusals.append(f"{pillar} dubbing must stay false (RULE 11)")
    elif pillar == "CH2":
        if slot.get("dubbing") is True:
            refusals.append("CH2 dubbing must stay false (RULE 11)")

    # A slot scheduled for the past must not be planned: firing a stale slot
    # would publish behind the Owner's back rather than at the approved time.
    scheduled = _parse_slot_datetime(slot)
    if scheduled is None:
        refusals.append("slot publish time is missing or unparseable")
    elif scheduled < datetime.now(timezone.utc):
        refusals.append("slot publish time is already in the past")

    plan = {
        "schema": "CLOUD_PUBLISHER_DRY_RUN_PLAN_V1",
        "pillar": pillar,
        "slot_id": slot.get("slot_id"),
        "title": title,
        "backup_title": backup,
        "publish_time_utc": slot.get("publish_time_utc"),
        "declared_sha256": expected_digest,
        "computed_sha256": computed_digest,
        "scopes": list(PUBLISHER_SCOPES[pillar]),
        "credentials_ready": credentials["ready"],
        "environment_names_complete": credentials["environment_names_complete"],
        "missing_credentials": credentials["missing"],
        "required_vault_namespace": credentials["required_vault_namespace"],
        "vault_binding_verified": credentials["vault_binding_verified"],
        "account_binding_verified": credentials["account_binding_verified"],
        "ledger_path": str(publisher_ledger_path(root, pillar)),
        "refusals": refusals,
        "executable": False,
        "performed": False,
        "publish_authorized": False,
        "owner_offline_publish_authorized": False,
        "network_attempted": False,
        "deletion_performed": False,
        "truth": ("dry-run plan only; no upload, network, credential-value read or vault access. "
                  "A live publisher needs verified per-pillar account binding, "
                  "applicable Owner approval and a reviewed activation this module cannot perform."),
    }
    encoded = json.dumps(plan, ensure_ascii=False).encode("utf-8")
    if len(encoded) > PUBLISHER_MAX_PLAN_BYTES:
        raise PublisherRefused("plan exceeds the bounded size")
    return plan


def _well_formed_digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


_SLOT_ISO_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _parse_slot_datetime(slot: dict[str, Any]) -> datetime | None:
    """Normalize explicit instants to UTC; never infer a missing offset."""
    instant = None
    for field in ("publish_at", "publish_time_iso"):
        if field not in slot:
            continue
        value = slot[field]
        if (not isinstance(value, str) or not _SLOT_ISO_RE.fullmatch(value)
                or value.endswith("-00:00")):
            return None
        try:
            iso = value[:-1] + "+00:00" if value.endswith("Z") else value
            utc = datetime.fromisoformat(iso).astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return None
        if instant is not None and instant != utc:
            return None
        instant = utc

    if "publish_date" not in slot and "publish_time_utc" not in slot:
        return instant
    day, clock = slot.get("publish_date"), slot.get("publish_time_utc")
    if (not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)
            or not isinstance(clock, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock)):
        return None
    try:
        utc = datetime.fromisoformat(f"{day}T{clock}+00:00")
    except ValueError:
        return None
    return utc if instant is None or instant == utc else None


# ---------------------------------------------------------------------------
# RULE 12 offline CH1 render + queue advancer
# ---------------------------------------------------------------------------
# Everything below is a PLAN. Nothing here spawns ffmpeg, opens an audio device,
# writes a media file, reads a credential or reaches a network. The engine's job
# is to decide, deterministically and reproducibly, which pre-staged slot may go
# next and exactly what command would produce it -- then refuse to run it until
# an Owner GO exists. A renderer that quietly started encoding on the 24/7 laptop
# would be a deploy, which is precisely what the locks forbid.

class RenderRefused(Exception):
    """Raised when a render or queue advance would breach a lock. Fail closed."""


QUEUE_SLOT_STATES_READY = frozenset({
    "LOCKED_V4_MASTER_READY_OWNER_STUDIO_UPLOAD",
})
# A slot whose state still says RIGHTS_QC_PENDING is never advanceable, even
# when every digest and byte size checks out. `LOCKED_PREVIEW_READY_RIGHTS_QC_
# PENDING` used to sit in the ready set above, and that single membership made
# this module report 6/6 slots ready for a batch where three of them carry
# "NOT CLEARED FOR RELEASE" in the rights review. Bytes matching is not rights
# clearance, so the state is now the only thing that grants readiness.
# A slot may only advance when every one of these is provably true.
QUEUE_REQUIRED_CLEARANCES = (
    "asset_present",
    "hash_matches_declared",
    "language_english_only",
    "dubbing_false",
    "backup_title_present",
    "thumbnail_present",
    "publish_date_not_passed",
)


def _publish_date_passed(publish_date: Any, today: Any) -> bool:
    """True only when both dates are real ISO days and the slot day is behind.

    A missing or malformed date is not treated as "passed": an unreadable
    calendar is unknown, and unknown never advances. Keeping that distinction
    here means the caller reports "no date" rather than a silent pass.
    """
    if not isinstance(publish_date, str) or not isinstance(today, str):
        return False
    try:
        return datetime.fromisoformat(publish_date) < datetime.fromisoformat(today)
    except ValueError:
        return False


def rule12_render_spec(slot: dict[str, Any]) -> dict[str, Any]:
    """Return the exact ffmpeg/Kokoro invocation for one slot, or refuse.

    The spec is data so a test can assert on it without running anything. A
    mismatch against RULE 12 is a refusal, never a correction: silently coercing
    a voice or a sample rate would produce a master that nothing pins.
    """
    if not isinstance(slot, dict):
        raise RenderRefused("slot must be an object")
    problems: list[str] = []

    language = slot.get("language")
    if language not in (None, RULE12_VOICE["language"]):
        problems.append("CH1 is English only, no dubbing (RULE 11)")
    if slot.get("dubbing") is True:
        problems.append("CH1 dubbing must stay false (RULE 11)")

    voice = slot.get("voice")
    if voice is not None and voice != RULE12_VOICE["voice"]:
        problems.append(f"voice must stay {RULE12_VOICE['voice']} (RULE 12)")

    for key in ("speed", "pitch_ratio"):
        declared = slot.get(key)
        if declared is not None and declared != RULE12_VOICE[key]:
            problems.append(f"{key} must stay {RULE12_VOICE[key]} (RULE 12)")

    if problems:
        raise RenderRefused("; ".join(problems))

    filename = slot.get("filename")
    if not isinstance(filename, str) or not filename.strip().lower().endswith(".mp4"):
        raise RenderRefused("slot has no .mp4 filename to render")

    if not isinstance(slot.get("sha256"), str) or not re.fullmatch(
            r"[a-f0-9]{64}", slot["sha256"]):
        raise RenderRefused("slot carries no valid master digest; nothing to pin")

    return {
        "schema": "CH1_RULE12_RENDER_SPEC_V1",
        "slot_id": slot.get("slot_id"),
        "output_filename": filename,
        "declared_sha256": slot["sha256"],
        "voice": dict(RULE12_VOICE),
        # The two commands a real run would issue. Quoted as data, never executed.
        "kokoro_command": (
            f"kokoro --voice {RULE12_VOICE['voice']} "
            f"--speed {RULE12_VOICE['speed']} --language {RULE12_VOICE['language']} "
            f"--sample-rate {RULE12_VOICE['sample_rate_hz']} "
            f"--output {slot.get('slot_id')}.wav"
        ),
        "ffmpeg_command": (
            f"ffmpeg -y -i {slot.get('slot_id')}.wav -i visuals.mp4 "
            f"-c:v copy -c:a aac -ar {RULE12_VOICE['sample_rate_hz']} "
            f"-af loudnorm=I={RULE12_VOICE['loudness_lufs']}:TP=-1.5:LRA=11 "
            f"{filename}"
        ),
        "loudness_target_lufs": RULE12_VOICE["loudness_lufs"],
        "required_tools": list(RULE12_REQUIRED_TOOLS),
        "executable": False,
        "executed": False,
        "network_attempted": False,
        "paid_api_used": False,
        "truth": ("deterministic offline spec only; running it needs a local "
                  "ffmpeg and an Owner GO, neither of which this module supplies"),
    }


def _tool_available(name: str) -> bool:
    """Report whether a tool is on PATH. Never runs it, never installs it."""
    return shutil.which(name) is not None


def render_readiness_report(slot: dict[str, Any] | None = None, *,
                            root: Path = ROOT) -> dict[str, Any]:
    """Combine the RULE 12 spec with a local tool check. Always not-executable."""
    report: dict[str, Any] = {
        "schema": "CH1_RENDER_READINESS_V1",
        "tools_required": list(RULE12_REQUIRED_TOOLS),
        "tools_present": {t: _tool_available(t) for t in RULE12_REQUIRED_TOOLS},
        "toolchain_present": all(_tool_available(t) for t in RULE12_REQUIRED_TOOLS),
        "offline_only": True,
        "paid_api_required": False,
        "executable": False,
        "executed": False,
        "render_performed": False,
        "truth": ("offline-first: Kokoro and ffmpeg run locally with no paid API. "
                  "A missing tool is reported as absent, never downloaded."),
    }
    if slot is not None:
        try:
            report["spec"] = rule12_render_spec(slot)
            report["slot_refused_reason"] = None
        except RenderRefused as exc:
            report["spec"] = None
            report["slot_refused_reason"] = str(exc)
    return report


def queue_advance_plan(*, root: Path = ROOT,
                       today: str | None = None) -> dict[str, Any]:
    """Decide which pre-staged CH1 slot may advance next, and why others may not.

    Deterministic and side-effect free: the same checkout always yields the same
    plan. A slot advances only when every clearance in QUEUE_REQUIRED_CLEARANCES
    is provably true. Anything unknown is a refusal, because a queue that
    advances on doubt is how an unverified master reaches the uploader kit.

    `today` is an ISO date string so a test can pin the calendar. It defaults to
    the real UTC date, which is why the plan is only deterministic per day.
    """
    schedule_path = Path(root) / CH1_LAUNCH_SCHEDULE_REL
    try:
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RenderRefused("CH1 schedule is unreadable") from exc

    slots = schedule.get("slots")
    if not isinstance(slots, list) or not slots:
        raise RenderRefused("CH1 schedule carries no slots")

    if today is None:
        today = datetime.now(timezone.utc).date().isoformat()

    # Two independent record classes, both real. The six owner-selected preview
    # assets live in a hash-pinned file (ch1_continuity.load_pins asserts its
    # exact bytes and key set), so the three V4 masters are recorded on the
    # slot's own queue document instead: same slot, checked a second time
    # against the Drive object. A slot is cross-checked against whichever class
    # carries its filename.
    assets = {}
    try:
        selected = json.loads(
            (Path(root) / CH1_ASSETS_REL).read_text(encoding="utf-8"))
        for asset in selected.get("assets", []):
            if isinstance(asset, dict) and asset.get("name"):
                assets[asset["name"]] = asset
    except (OSError, ValueError):
        # No asset registry means nothing can be verified, so nothing advances.
        assets = {}
    # V4 masters: the second record. Kept separate so a missing verification
    # block can never be confused with a verified one.
    try:
        for record in (schedule.get("v4_master_drive_verification") or {}).get(
                "records", []):
            if isinstance(record, dict) and record.get("filename"):
                assets.setdefault(record["filename"], record)
    except AttributeError:
        pass

    evaluated: list[dict[str, Any]] = []
    next_slot = None
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        blocked: list[str] = []
        filename = slot.get("filename")
        state = slot.get("asset_status")

        if state not in QUEUE_SLOT_STATES_READY:
            blocked.append(f"asset state {state!r} is not a ready state")
        if not isinstance(filename, str) or not filename:
            blocked.append("no filename")
        else:
            asset = assets.get(filename)
            if asset is None:
                # A v4 master has a hash but no selected-asset record yet. That
                # is a real, honest gap: the digest cannot be cross-checked
                # against a second independent record, so the slot waits.
                blocked.append("no selected-asset record to cross-check the digest")
            elif asset.get("sha256") != slot.get("sha256"):
                blocked.append("registry digest disagrees with the slot")
            else:
                # Only compare byte size when the slot actually declares one;
                # several slots pin a digest and no size.
                if "bytes" in slot and asset.get("bytes") != slot.get("bytes"):
                    blocked.append("registry byte size disagrees with the slot")
        if not slot.get("v3_thumbnail"):
            blocked.append("no v3 thumbnail recorded")
        if not slot.get("backup_title"):
            blocked.append("no backup title (RULE 16)")
        if slot.get("language") not in (None, "en-US"):
            blocked.append("not English only (RULE 11)")
        if slot.get("dubbing") is True:
            blocked.append("dubbing enabled (RULE 11)")
        # A slot whose day is already behind cannot be scheduled truthfully.
        # The batch-1 calendar (18/20/22 Nov) went stale while the rights review
        # was open, and a plan that still reported "advanceable" for a passed day
        # would send the uploader kit after a timestamp that no longer exists.
        publish_date = slot.get("publish_date_utc")
        if publish_date is None:
            blocked.append("no publish date recorded for the slot")
        elif _publish_date_passed(publish_date, today):
            blocked.append(
                f"publish date {publish_date} has already passed; a new date is "
                "needed before this slot can be scheduled")

        ready = not blocked
        row = {
            "slot_id": slot.get("slot_id"),
            "state": state,
            "publish_time_utc": slot.get("publish_time_utc"),
            "publish_date_utc": publish_date,
            "advanceable": ready,
            "blockers": blocked,
        }
        evaluated.append(row)
        if ready and next_slot is None:
            next_slot = slot

    spec = None
    if next_slot is not None:
        try:
            spec = rule12_render_spec(next_slot)
        except RenderRefused as exc:
            spec = None
            for row in evaluated:
                if row["slot_id"] == next_slot.get("slot_id"):
                    row["advanceable"] = False
                    row["blockers"].append(f"render spec refused: {exc}")
            next_slot = None

    return {
        "schema": "CH1_QUEUE_ADVANCE_PLAN_V1",
        "slots_evaluated": len(evaluated),
        "slots_ready": sum(1 for r in evaluated if r["advanceable"]),
        "next_slot_id": None if next_slot is None else next_slot.get("slot_id"),
        "next_render_spec": spec,
        "slots": evaluated,
        # The queue advances a *plan*. Publishing stays a separate, Owner step.
        "advanced": False,
        "publish_authorized": False,
        "upload_performed": False,
        "delete_performed": False,
        "truth": ("advancing here means the next verified slot is chosen and its "
                  "render spec is ready. Nothing is rendered, uploaded or deleted, "
                  "and live YouTube publish stays locked until the Owner runs the "
                  "Legal Uploader Kit or says GO."),
    }


def safe_queue_advance_plan(*, root: Path = ROOT) -> dict[str, Any]:
    """Return a degraded queue receipt instead of letting bad schedule data stop the worker."""
    try:
        return queue_advance_plan(root=root)
    except Exception as exc:  # noqa: BLE001 - malformed config must not kill the monitor
        return {
            "schema": "CH1_QUEUE_ADVANCE_PLAN_V1",
            "state": "QUEUE_PLAN_UNAVAILABLE",
            "slots_evaluated": 0,
            "slots_ready": 0,
            "next_slot_id": None,
            "next_render_spec": None,
            "advanced": False,
            "publish_authorized": False,
            "upload_performed": False,
            "delete_performed": False,
            "error_type": type(exc).__name__,
        }


def publisher_readiness_report(root: Path = ROOT,
                               env: dict[str, str] | None = None) -> dict[str, Any]:
    """One report across all four pillars. Never claims anything is live."""
    isolation = publisher_isolation_report()
    pillars: dict[str, Any] = {}
    for pillar in PUBLISHER_PILLARS:
        credentials = publisher_credential_readiness(pillar, env=env, root=root)
        pillars[pillar] = {
            "structure_built": True,
            "credentials_present": None,  # Values and usability were not observed.
            "environment_names_complete": credentials["environment_names_complete"],
            "missing_environment_names": credentials["missing"],
            "missing_credentials": credentials["missing"],  # Legacy alias: names only.
            "required_vault_namespace": credentials["required_vault_namespace"],
            "vault_binding_verified": credentials["vault_binding_verified"],
            "account_binding_verified": credentials["account_binding_verified"],
            "scopes_clean": not publisher_scope_audit(pillar),
            "publish_authorized": False,
            "auto_upload_enabled": False,
            "scheduler_active": False,
            "owner_offline_publish_authorized": False,
            "live_deployed": False,
        }
    return {
        "schema": "CLOUD_PUBLISHER_READINESS_V1",
        "ok": isolation["ok"] and all(
            p["scopes_clean"] for p in pillars.values()),
        "state": "STRUCTURE_BUILT_DRY_RUN_ONLY_NOT_DEPLOYED",
        "ready_to_publish": False,
        "pillars": pillars,
        "isolation": isolation,
        "upload_performed": False,
        "network_used": False,
        "deletion_performed": False,
        "publish_authorized": False,
        "owner_offline_publish_authorized": False,
        "cloud_deployed": False,
        "honest_gap": ("ok covers declared structure and scopes only; live publishing "
                       "requires verified account-bound credentials and applicable "
                       "Owner approval through a separately reviewed executor"),
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    argv = sys.argv[1:] if argv is None else argv
    args = parse_args(argv)
    if args.publisher_readiness:
        # Never silently accept a runtime/source/credential argument in this
        # read-only mode. Return before setup, trading status or sidecar code.
        if argv != ["--publisher-readiness"]:
            print("PUBLISHER_READINESS_REFUSED reason=standalone_mode_required", file=sys.stderr)
            return 2
        report = publisher_readiness_report()
        print(json.dumps({**report, "runtime_started": False}, sort_keys=True))
        return 0 if report["ok"] else 1
    worker_file = Path(__file__).resolve()
    parts = tuple(part.casefold() for part in worker_file.parts)
    alias = parts[-3:] == ("app", "scripts", "laptop_24x7_worker.py")
    managed_windows = os.name == "nt" and (alias or parts[-4:] == ("app", "deployment", "ch1_ch2_worker", "worker.py"))
    if managed_windows:
        scripts_dir = worker_file.parent if alias else worker_file.parents[2] / "scripts"
        from runpy import run_path

        try:
            allowed = run_path(str(scripts_dir / "boot_preflight.py"))["in_owned_job"]("worker")
        except (OSError, KeyError, RuntimeError, SyntaxError):
            allowed = False
        if not allowed:
            return 2
    if not (MIN_INTERVAL_SECONDS <= args.interval <= MAX_INTERVAL_SECONDS):
        print(f"Interval must be between {MIN_INTERVAL_SECONDS} and {MAX_INTERVAL_SECONDS} seconds.", file=sys.stderr)
        return 1
    if args.max_cycles < 0:
        print("max-cycles must be >= 0.", file=sys.stderr)
        return 1
    if args.clean_max_age_seconds < 0:
        print("clean-max-age-seconds must be >= 0.", file=sys.stderr)
        return 1

    root = args.root.resolve()
    ledger_path: Path | None = None
    if args.ledger_path is not None:
        try:
            ledger_path = _ensure_outside_repo(args.ledger_path, root)
        except ValueError as exc:
            print(f"Invalid --ledger-path: {exc}", file=sys.stderr)
            return 1

    clean_dir: Path | None = None
    if args.clean_dir is not None:
        try:
            clean_dir = _validate_safe_clean_dir(args.clean_dir, root)
        except ValueError as exc:
            print(f"Invalid --clean-dir: {exc}", file=sys.stderr)
            return 1

    heartbeat_path: Path | None = None
    if args.heartbeat_path is not None:
        try:
            heartbeat_path = _ensure_outside_repo(args.heartbeat_path, root)
        except ValueError as exc:
            print(f"Invalid --heartbeat-path: {exc}", file=sys.stderr)
            return 1

    if managed_windows:
        marker = _security_halt_marker_path(ledger_path)
        if (ledger_path is None or kill_switch_active(root) or (marker is not None and os.path.lexists(marker))
                or os.path.lexists(Path(ledger_path).with_name(ROLLBACK_REQUESTED_NAME))):
            print("CH1_CH2_WORKER_STOPPED reason=owner_or_security_halt", flush=True)
            return 2

    # Preflight the two runtime sinks BEFORE the loop starts. If either is not
    # writable (permission-denied, read-only drive, missing parent, invalid path),
    # say so loudly with the exact path and an actionable hint, instead of letting
    # the loop die later or the heartbeat vanish silently.
    preflight_failures: list[str] = []
    for label, target in (("heartbeat", heartbeat_path), ("ledger", ledger_path)):
        if target is None:
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            probe = target.parent / f".{target.name}.preflight.tmp"
            probe.write_text("probe", encoding="utf-8")
            probe.unlink()
            print(f"CH1_CH2_WORKER_PREFLIGHT_OK sink={label} path={target}", flush=True)
        except OSError as exc:
            preflight_failures.append(f"{label}={target} err={type(exc).__name__}")
            print(
                f"CH1_CH2_WORKER_PREFLIGHT_FAILED sink={label} path={target} "
                f"err={type(exc).__name__} "
                f"hint=choose_a_writable_folder_that_is_not_read_only",
                flush=True,
            )
    if preflight_failures and args.once:
        return 1

    # Kit v11.11+: a FOREIGN guardian's halt (integrity guard, unknown) is
    # honored — refuse to start through it. Own previous-life halts stay
    # clearable because the first cycle re-detects a live tamper at once.
    if should_honor_halt_at_boot(ledger_path):
        print(
            "CH1_CH2_WORKER_STOPPED reason=foreign_security_halt_honored "
            f"halt_reason={peek_security_halt_reason(ledger_path)}",
            flush=True,
        )
        return 2
    if not managed_windows and clear_security_halt_marker(ledger_path):
        # A stale marker from a previous halt was only cleared because the worker is
        # actually starting again; a fresh tamper rewrites it before exiting.
        print(
            f"CH1_CH2_WORKER_SECURITY_HALT_MARKER_CLEARED path={_security_halt_marker_path(ledger_path)}",
            flush=True,
        )

    # Crash-safe updater watchdog (kit v11.11+): first boot on swapped code
    # must prove the kit healthy or request a rollback. Outside a real kit
    # layout this is always not_applicable (repo/CI/dev runs unaffected).
    boot_decision, boot_detail = evaluate_boot_probe(ledger_path)
    if boot_decision == "failed":
        write_rollback_requested_marker(ledger_path, boot_detail)
        print(
            "CH1_CH2_WORKER_STOPPED reason=boot_probe_failed_rollback_requested "
            f"detail={boot_detail}",
            flush=True,
        )
        return 2
    if boot_decision == "healthy":
        clear_update_health_required(ledger_path)
        kit_root = _resolve_kit_root_from_ledger(ledger_path)
        live_manifest = _read_bounded_json(kit_root / "VERSION.json", limit=65536) if kit_root else None
        write_update_health_confirmed(ledger_path, str((live_manifest or {}).get("version", "?")))
        print(f"CH1_CH2_WORKER_BOOT_PROBE_OK detail={boot_detail}", flush=True)

    # Status only: the supervisor, not this worker, owns the process generation.
    try:
        sidecar_epoch = ensure_sidecar_epoch(ledger_path)
    except Exception:  # noqa: BLE001 - epoch must never break boot
        sidecar_epoch = {"schema": SIDECAR_EPOCH_SCHEMA, "state": "epoch_error",
                         "version": None, "written": False}
    phone_kit_version = (sidecar_epoch.get("version") if _PACKAGED_WORKER and root == ROOT
                         and _resolve_kit_root_from_ledger(ledger_path) == root.parent else None)
    print(f"CH1_CH2_WORKER_SIDECAR_EPOCH state={sidecar_epoch.get('state')} "
          f"version={sidecar_epoch.get('version')}", flush=True)

    stop_signal = {"requested": False}

    def _on_signal(signum: int, frame: Any) -> None:
        stop_signal["requested"] = True

    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, _on_signal)
        except (OSError, ValueError):
            pass
    if hasattr(signal, "SIGINT"):
        try:
            signal.signal(signal.SIGINT, _on_signal)
        except (OSError, ValueError):
            pass

    state_ref: dict[str, Any] = {"ok": False}
    auto_heal_stats: dict[str, int] = {
        "recovered_errors": 0,
        "consecutive_errors": 0,
        "http_restarts": 0,
    }
    lock = Lock()
    server: HTTPServer | None = None
    if args.health_port > 0:
        server = _start_health_server(args.health_host, args.health_port, state_ref, lock,
                                      pwa_dir=root)
        _open_local_dashboard_if_safe(args.health_host, args.health_port, args.open_browser)

    # Kit v11.19+: supervision boot clock (fresh sidecars need boot grace).
    worker_boot_utc = datetime.now(timezone.utc)
    supervisor_receipt: dict[str, Any] = {"schema": SUPERVISE_SCHEMA,
                                          "state": "boot_grace",
                                          "sidecars": {},
                                          "respawns_total": 0}
    try:
        cycle = 0
        throttled_prev = False
        while True:
            dead_man = evaluate_dead_man_switch(root)
            if kill_switch_active(root) or dead_man["triggered"] or stop_signal["requested"]:
                if ledger_path is not None:
                    try:
                        append_ledger_entry(
                            ledger_path,
                            {"kind": "dead_man_or_kill_switch", "reasons": dead_man["reasons"], "publish_authorized": False},
                            root=root,
                        )
                    except LedgerIntegrityError:
                        write_security_halt_marker(ledger_path, "ledger_integrity_tamper_detected")
                        print("CH1_CH2_WORKER_STOPPED reason=ledger_integrity_tamper_detected", flush=True)
                        return 2
                if not kill_switch_active(root) and not stop_signal["requested"]:
                    # The dead-man switch fired with no file/env kill switch the Owner
                    # set - i.e. an unauthorised hook or drift, not an Owner pause and
                    # not an interrupted window. That is a security halt: mark it.
                    write_security_halt_marker(ledger_path, "dead_man_switch_env_hook")
                print("CH1_CH2_WORKER_STOPPED reason=dead_man_switch_or_kill_switch", flush=True)
                return 2

            # The V1 owner drains the entire old generation. Only it may
            # consume the restart signal after a checked boot.
            if (os.path.lexists(Path(ledger_path).with_name(UPDATE_RESTART_MARKER_NAME))
                    if managed_windows else clear_update_restart_marker(ledger_path)):
                print("CH1_CH2_WORKER_RESTART_FOR_UPDATE reason=auto_updater_applied", flush=True)
                return 2

            # Thermal throttle (kit v11.10+): the guard's flag stretches this
            # worker's cycle interval x4 and skips the heavy staging audit.
            # Logged only on transitions; resumes automatically when clear.
            throttled_now = _throttle_active(ledger_path)
            if throttled_now != throttled_prev:
                print(f"CH1_CH2_WORKER_THROTTLE state={'on' if throttled_now else 'off'} "
                      f"reason=thermal_guard_flag", flush=True)
            throttled_prev = throttled_now

            # Auto-Heal HTTP Dashboard Watchdog
            if server is not None:
                srv_thread = getattr(server, "_khattri_thread", None)
                if srv_thread is not None and not srv_thread.is_alive():
                    try:
                        server.server_close()
                    except OSError:
                        pass
                    server = _start_health_server(args.health_host, args.health_port, state_ref, lock,
                                                  pwa_dir=root)
                    auto_heal_stats["http_restarts"] += 1

            cycle += 1
            try:
                report = evaluate_once(
                    root,
                    cycle=cycle,
                    vault_path=args.vault_path,
                    staging_dir=args.staging_dir,
                    runtime_dir=args.runtime_dir,
                    owner_pubkey_path=args.owner_pubkey,
                    owner_attestation_path=args.owner_attestation,
                    owner_signature_path=args.owner_signature,
                    require_owner_signature=args.require_owner_signature,
                    voice_qc_path=args.voice_qc_path,
                    blind_manifest_path=args.blind_manifest_path,
                    ledger_path=ledger_path,
                    clean_dir=clean_dir,
                    clean_max_age_seconds=args.clean_max_age_seconds,
                    auto_heal_stats=auto_heal_stats,
                    throttled=throttled_now,
                )
                auto_heal_stats["consecutive_errors"] = 0
            except LedgerIntegrityError:
                write_security_halt_marker(ledger_path, "ledger_integrity_tamper_detected")
                print("CH1_CH2_WORKER_STOPPED reason=ledger_integrity_tamper_detected", flush=True)
                return 2
            except (OSError, RuntimeError, ValueError) as exc:
                with lock:
                    state_ref.pop("live_readiness", None)
                if args.once:
                    print(f"CH1_CH2_WORKER_ERROR reason={type(exc).__name__}", file=sys.stderr)
                    return 1
                auto_heal_stats["recovered_errors"] += 1
                auto_heal_stats["consecutive_errors"] += 1
                if auto_heal_stats["consecutive_errors"] > MAX_CONSECUTIVE_HEAL_RETRIES:
                    print("CH1_CH2_WORKER_STOPPED reason=auto_heal_retry_budget_exhausted", flush=True)
                    return 1
                backoff = min(30, 2 ** auto_heal_stats["consecutive_errors"])
                print(
                    f"CH1_CH2_WORKER_AUTO_HEAL cycle={cycle} recovered={auto_heal_stats['recovered_errors']} "
                    f"backoff={backoff}s err={type(exc).__name__}",
                    flush=True,
                )
                for _ in range(backoff):
                    if kill_switch_active(root) or stop_signal["requested"]:
                        print("CH1_CH2_WORKER_STOPPED reason=dead_man_switch_or_kill_switch", flush=True)
                        return 2
                    time.sleep(1)
                continue

            if ledger_path is not None:
                try:
                    posture = report["security_posture"]
                    append_ledger_entry(
                        ledger_path,
                        {
                            "kind": "readiness_cycle",
                            "cycle": cycle,
                            "ok": report["ok"],
                            "contract_isolation": posture["contract_isolation"]["state"],
                            "vault_state": posture["secret_vault"]["state"],
                            "staging_state": posture["staging_assets"]["state"],
                            "owner_identity": posture["owner_identity"]["state"],
                            "agent_inspector": posture["agent_inspector"]["state"],
                            "auto_cleaner": posture["auto_cleaner"]["state"],
                            "self_defense": posture["self_defense"]["state"],
                            "khattri_gate": posture["khattri_vip_gate"]["state"],
                            "publish_authorized": False,
                        },
                        root=root,
                    )
                except LedgerIntegrityError:
                    write_security_halt_marker(ledger_path, "ledger_integrity_tamper_detected")
                    print("CH1_CH2_WORKER_STOPPED reason=ledger_integrity_tamper_detected", flush=True)
                    return 2
                except OSError as exc:
                    # A locked, full, removed or permission-denied runtime path (common on
                    # an external drive) must not kill the 24/7 loop. Integrity errors above
                    # still stop the worker; a transient write failure does not.
                    auto_heal_stats["ledger_write_errors"] = (
                        auto_heal_stats.get("ledger_write_errors", 0) + 1)
                    print(
                        f"CH1_CH2_WORKER_LEDGER_WRITE_SKIPPED cycle={cycle} "
                        f"err={type(exc).__name__} count={auto_heal_stats['ledger_write_errors']}",
                        flush=True,
                    )

            posture = report["security_posture"]
            insp = posture["agent_inspector"]
            lap = posture["laptop_sovereign"]
            blind = posture["kingdom_blind_inspector"]
            shield = posture["perimeter_shield"]
            oid = posture["owner_identity"]
            cleaner = posture["auto_cleaner"]
            defense = posture["self_defense"]

            with lock:
                state_ref["ok"] = report["ok"]
                state_ref["cycle"] = cycle
                state_ref["inspector_state"] = insp["state"]
                state_ref["verified_agents"] = insp["verified_agents"]
                state_ref["verified_creative_agents"] = insp["verified_creative_agents"]
                state_ref["verified_runtime_agents"] = insp["verified_runtime_agents"]
                state_ref["director_triad_intact"] = insp["director_triad_intact"]
                state_ref["voice_qc_squad_intact"] = insp["voice_qc_squad_intact"]
                state_ref["strict_voice_qc_verified"] = insp["strict_voice_qc_verified"]
                state_ref["laptop_sovereign_state"] = lap["state"]
                state_ref["key_finder_hold_intact"] = lap["key_finder_hold_intact"]
                state_ref["wipe_lock_intact"] = lap["wipe_lock_intact"]
                state_ref["blind_inspector_state"] = blind["state"]
                state_ref["owner_signature_bound"] = blind["owner_signature_bound"]
                state_ref["owner_identity_state"] = oid["state"]
                state_ref["manifest_verified"] = blind["manifest_verified"]
                state_ref["perimeter_shield_state"] = shield["state"]
                state_ref["legal_compliance_clean"] = shield["legal_compliance_clean"]
                state_ref["auto_cleaner_ok"] = cleaner["ok"]
                state_ref["auto_cleaner_state"] = cleaner["state"]
                state_ref["swept_temp_files"] = cleaner["swept_temp_files"]
                state_ref["ledger_rotated"] = cleaner["ledger_rotated"]
                state_ref["self_defense_ok"] = defense["ok"]
                state_ref["self_defense_state"] = defense["state"]
                state_ref["code_integrity_verified"] = defense["code_integrity_verified"]
                state_ref["ledger_chain_verified"] = defense["ledger_chain_verified"]
                state_ref["auto_heal_recovered_errors"] = auto_heal_stats["recovered_errors"]
                state_ref["auto_heal_http_restarts"] = auto_heal_stats["http_restarts"]
                state_ref["khattri_gate"] = posture["khattri_vip_gate"]["state"]
                # The dashboard used to show twelve tiles and none of them could
                # say whether the bridge, the blind loop or either channel was
                # actually current. These come from probes that already ran in
                # this same cycle, plus one queue read; nothing new is computed.
                state_ref["bridge_contract_verified"] = bool(
                    lap.get("bridge_contract_verified"))
                state_ref["trinetra_vajra_verified"] = bool(
                    lap.get("trinetra_vajra_verified"))
                state_ref["blind_zero_content_read"] = bool(
                    blind.get("zero_content_read_enforced"))
                state_ref["blind_mode_enforced"] = bool(
                    blind.get("blind_mode_enforced"))
                state_ref["blind_protected_zones"] = len(
                    blind.get("protected_zones_excluded") or ())
                queue = safe_queue_advance_plan(root=root)
                state_ref["ch1_queue_state"] = queue.get("state", "available")
                state_ref["ch1_queue_next_slot"] = queue["next_slot_id"]
                state_ref["ch1_queue_ready"] = queue["slots_ready"]
                state_ref["ch1_queue_total"] = queue["slots_evaluated"]
                state_ref["ch1_queue_blocked"] = (
                    queue["slots_evaluated"] - queue["slots_ready"])
                ch1 = report.get("ch1") or {}
                ch2 = report.get("ch2") or {}
                state_ref["ch1_state"] = ch1.get("state")
                state_ref["ch1_pinned_assets"] = ch1.get("pinned_assets")
                state_ref["ch2_state"] = ch2.get("state")
                state_ref["ch2_episode"] = ch2.get("episode")
                state_ref["one_roof"] = report.get("one_roof", {})
                # Sovereign command center (kit v11.11+): quote the 7 layer
                # sidecars fresh every cycle for /sovereign + the dashboard.
                # Read-only bounded sidecar reads; never raises, never claims.
                try:
                    state_ref["sovereign_layers"] = summarize_sovereign_layers(
                        ledger_path,
                        {
                            "ledger_chain_verified": defense["ledger_chain_verified"],
                            "ok": report["ok"],
                            "cycle": cycle,
                            "throttled": bool(report.get("throttled")),
                        },
                    )
                except Exception:  # noqa: BLE001 - summary must never break a cycle
                    state_ref["sovereign_layers"] = {
                        "schema": "khattri-worker-sovereign-layers-v1",
                        "layers": {},
                        "unreported": ["summary_failed"],
                        "review_only": True,
                    }

            # Kit v11.20+: quote the blind paper-trading status once per cycle
            # for /inspector + the dashboard card. Read-only bounded file
            # read; never raises, never influences the loop, never claims.
            try:
                state_ref["trading_paper"] = read_trading_paper_status()
            except Exception:  # noqa: BLE001 - quote must never break a cycle
                state_ref["trading_paper"] = _trading_paper_blank("report_invalid")

            # Kit v11.19+: per-cycle sidecar supervision (microseconds when
            # green). Never breaks a cycle: failures degrade the receipt only.
            try:
                supervisor_receipt = supervise_sidecars(
                    ledger_path, boot_utc=worker_boot_utc)
            except Exception:  # noqa: BLE001 - supervision never breaks a cycle
                supervisor_receipt = {"schema": SUPERVISE_SCHEMA,
                                      "state": "supervisor_error",
                                      "sidecars": {},
                                      "respawns_total": 0}

            if heartbeat_path is not None:
                try:
                    write_atomic_heartbeat(
                        heartbeat_path,
                        {
                            "schema_version": 11,
                            "pid": os.getpid(),
                            "cycle": cycle,
                            "ok": report["ok"],
                            "updated_at_utc": report["checked_at_utc"],
                            "single_owner_loyalty": SINGLE_OWNER_LOYALTY_MODE,
                            "khattri_gate": posture["khattri_vip_gate"]["state"],
                            "auto_cleaner": cleaner["state"],
                            "self_defense": defense["state"],
                            "auto_heal_recovered_errors": auto_heal_stats["recovered_errors"],
                            "owner_signature_bound": blind["owner_signature_bound"],
                            "publish_authorized": False,
                            "one_roof_state": (report.get("one_roof") or {}).get("state"),
                            "stage1_suite": (report.get("stage1_ops") or {}).get("stage1_suite"),
                            "e4d_legal_hook": (report.get("stage1_ops") or {}).get("e4d_legal_hook"),
                            "e4d_executor_result": (report.get("stage1_ops") or {}).get("e4d_executor_result"),
                            "sidecar_epoch": {
                                "state": str((sidecar_epoch or {}).get("state", "unknown")),
                                "version": (sidecar_epoch or {}).get("version"),
                                "spawned": {},
                            },
                            "supervisor": {
                                "state": str(supervisor_receipt.get("state", "unknown")),
                                "respawns_total": supervisor_receipt.get("respawns_total", 0),
                                "sidecars": supervisor_receipt.get("sidecars", {}),
                            },
                            "throttled": bool(report.get("throttled")),
                        },
                        root=root,
                    )
                except (ValueError, OSError) as exc:
                    # Never silent: a heartbeat that stops updating is the exact symptom
                    # that made cycle 83 look alive when it was not.
                    hb_errors = state_ref.get("heartbeat_errors", 0) + 1
                    state_ref["heartbeat_errors"] = hb_errors
                    print(
                        f"CH1_CH2_WORKER_HEARTBEAT_WRITE_FAILED cycle={cycle} "
                        f"err={type(exc).__name__} path={heartbeat_path} count={hb_errors}",
                        flush=True,
                    )

            # Kit v11.27: build in-memory live-readiness (honest, zero fake greens)
            # every cycle so /live-readiness.json and /phone stay current even in
            # container/VPS runs without --live-dir; write disk files only if requested.
            readiness = _build_live_readiness(report, cycle, root, kit_version=phone_kit_version)
            with lock:
                state_ref["live_readiness"] = readiness
            if args.live_dir is not None:
                try:
                    live_dir = _ensure_outside_repo(args.live_dir, root)
                    live_dir.mkdir(parents=True, exist_ok=True)
                    tmp = live_dir / ".live-readiness.json.tmp"
                    tmp.write_text(json.dumps(readiness, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                    tmp.replace(live_dir / "live-readiness.json")
                    if not managed_windows:  # The owned scheduler writes this file.
                        _write_system_manifest(root, live_dir)
                    # The existing local runtime preview may copy the reviewed
                    # HTML only. Neither this copy nor /phone proves delivery.
                    pwa_html = _read_pwa_asset(root, "live-status.html")
                    if pwa_html is not None:
                        html_tmp = live_dir / ".live-status.html.tmp"
                        html_tmp.write_bytes(pwa_html)
                        html_tmp.replace(live_dir / "live-status.html")
                except (ValueError, OSError) as exc:
                    print(f"CH1_CH2_WORKER_LIVE_READINESS_WRITE_FAILED cycle={cycle} err={type(exc).__name__}", flush=True)

            if args.summary_only:
                print(format_summary_line(report), flush=True)
            else:
                print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
            if args.vip_escort:
                print(format_vip_escort_line(report), flush=True)
            if args.once:
                return 0 if report["ok"] else 1
            if args.max_cycles > 0 and cycle >= args.max_cycles:
                return 0 if report["ok"] else 1
            # Throttled cycles sleep longer (x4, capped), checking the flag
            # path each second so recovery does not wait out the stretch.
            sleep_total = min(args.interval * (THROTTLE_INTERVAL_MULTIPLIER if throttled_now else 1),
                              THROTTLE_MAX_INTERVAL)
            for _ in range(max(int(sleep_total), 1)):
                if kill_switch_active(root) or evaluate_dead_man_switch(root)["triggered"] or stop_signal["requested"]:
                    if not kill_switch_active(root) and not stop_signal["requested"]:
                        write_security_halt_marker(ledger_path, "dead_man_switch_env_hook")
                    print("CH1_CH2_WORKER_STOPPED reason=dead_man_switch_or_kill_switch", flush=True)
                    return 2
                # Kit v11.11+: a guardian's halt landing mid-run (integrity
                # guard found unrecoverable tamper) stops the loop at once.
                # The marker stays for the Owner; nothing restarts through it.
                if should_honor_halt_at_boot(ledger_path):
                    print(
                        "CH1_CH2_WORKER_STOPPED reason=foreign_security_halt_honored "
                        f"halt_reason={peek_security_halt_reason(ledger_path)}",
                        flush=True,
                    )
                    return 2
                time.sleep(1)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
