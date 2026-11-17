#!/usr/bin/env python3
"""Air-gapped, publish-locked CH1 + CH2 24/7 background readiness worker.

This worker continuously verifies the read-only pipeline state of YouTube CH1
(Unfortunately Human) and YouTube CH2 (ToonBaaZi) without ever mixing their
configs/assets, without mutating files or cloud accounts, and with YouTube
publishing permanently locked off.

Exit codes:
  0 — completed requested cycle(s) cleanly (read-only checks passed)
  1 — fail-closed configuration/readiness error
  2 — cleanly stopped by kill switch (CONTROL_PLANE_STOP, STOP, or PAUSE.flag)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.secret_vault import VaultError, locked_status as vault_locked_status

CH1_ASSETS_REL = Path("config/ch1-selected-assets.json")
CH1_CONTROL_REL = Path("config/ch1-control-contract.json")
CH1_LAUNCH_SCHEDULE_REL = Path("config/ch1-youtube-launch-schedule.json")
CH2_SELECTION_REL = Path("toonbaazi/production/episodes/tb-s01e01/active-selection.json")
CH2_INTAKE_REL = Path("toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json")
CH2_RIGHTS_REL = Path("toonbaazi/production/rights-clearance-contract.json")

MIN_INTERVAL_SECONDS = 60
MAX_INTERVAL_SECONDS = 3600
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
    "YOUTUBE_DIRECT_PUSH",
    "BYPASS_OWNER_GATE",
    "ZERO_TOUCH_YOUTUBE_PUSH",
)
GENESIS_LEDGER_HASH = "0" * 64
VIP_ESCORT_CALLOUT = (
    "VIP VIP — Babu Ji Khattri Sahab ka VIP maal nikal raha hai, rasta do aur salute maaro!"
)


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
    parent_resolved = absolute.parent.resolve(strict=False)
    if parent_resolved == root_resolved or root_resolved in parent_resolved.parents:
        raise ValueError("runtime_path_must_be_outside_repo")
    return absolute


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
    """Append a tamper-evident SHA-256 hash-chained read-only audit record.

    Verifies full existing chain integrity before appending; refuses tampered ledgers
    or paths inside the repository tree.
    """
    target = _ensure_outside_repo(ledger_path, root) if root is not None else ledger_path
    if target.is_symlink():
        raise LedgerIntegrityError("refusing symlink ledger path")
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
    if schedule_path.exists() or schedule_path.is_symlink():
        try:
            sched_doc = _load_json(schedule_path)
            guard = sched_doc.get("lifetime_guardrails")
            channel = sched_doc.get("channel")
            vision = sched_doc.get("vision_and_retention_rules")
            if not isinstance(guard, dict) or guard.get("publish_authorized") is not False:
                failures.append("ch1_schedule_publish_lock_breached")
            if not isinstance(guard, dict) or guard.get("automated_direct_youtube_push_allowed") is not False:
                failures.append("ch1_schedule_direct_push_lock_breached")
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
        "publish_authorized": False,
        "auto_upload_enabled": False,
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


def evaluate_khattri_vip_gate(
    root: Path,
    ch1: dict[str, Any],
    ch2: dict[str, Any],
    enclave: dict[str, Any],
    vault: dict[str, Any],
    dead_man: dict[str, Any],
) -> dict[str, Any]:
    """Fail-closed VIP Escort Checkpost ('Khattri-Gate') for CH1 & CH2 consignments.

    Tracks staged/ready production packs (e.g., CH1 S01-S05/L01, CH2 tb-s01e01) and
    clears the escort baton ONLY when every read-only security guard is green and
    publish_authorized remains strictly False.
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
                if status.startswith("LOCKED_"):
                    ch1_ready_slots.append(sid)
                else:
                    ch1_pending_slots.append(sid)
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    all_guards_clear = bool(
        ch1.get("ok")
        and ch2.get("ok")
        and enclave.get("ok")
        and vault.get("ok")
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
            "enclave_leak_guard_ok": bool(enclave.get("ok")),
            "openssl_vault_ok": bool(vault.get("ok")),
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


def evaluate_once(
    root: Path = ROOT,
    cycle: int = 1,
    vault_path: Path | None = None,
) -> dict[str, Any]:
    """Run one air-gapped read-only CH1 + CH2 readiness cycle."""
    ch1 = probe_ch1(root)
    ch2 = probe_ch2(root)
    enclave = probe_hardware_enclave(root)
    vault = probe_secret_vault(vault_path, root)
    dead_man = evaluate_dead_man_switch(root)
    khattri_gate = evaluate_khattri_vip_gate(root, ch1, ch2, enclave, vault, dead_man)
    ok = bool(khattri_gate["cleared"])
    return {
        "schema_version": 4,
        "cycle": cycle,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": ok,
        "state": "READY_MONITORING_PUBLISH_LOCKED" if ok else "ATTENTION_REQUIRED",
        "air_gapped_ch1_ch2": True,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "zero_touch_youtube_push_enabled": False,
        "dangerous_offline_write_queueing": False,
        "cloud_mutation_enabled": False,
        "excluded_pillars": list(EXCLUDED_PILLARS),
        "security_posture": {
            "hardware_enclave": enclave,
            "secret_vault": vault,
            "dead_man_switch": dead_man,
            "khattri_vip_gate": khattri_gate,
        },
        "ch1": ch1,
        "ch2": ch2,
        "truth": (
            "Read-only CH1 and CH2 pipeline readiness monitor, native vault lock probe, and "
            "Khattri-Gate VIP escort checkpoint only. Does not decrypt secrets, render live "
            "uploads, mutate Drive/Dropbox, bypass owner green-signal locks, or publish to YouTube."
        ),
    }


def format_summary_line(report: dict[str, Any]) -> str:
    """Scanner-safe single-line status with zero raw hashes or private IDs."""
    vault_info = report.get("security_posture", {}).get("secret_vault", {})
    if not vault_info.get("configured"):
        vault_tag = "optional"
    elif vault_info.get("ok"):
        vault_tag = "verified"
    else:
        vault_tag = "failed"
    vip_cleared = bool(report.get("security_posture", {}).get("khattri_vip_gate", {}).get("cleared"))
    return (
        f"CH1_CH2_WORKER_{'OK' if report.get('ok') else 'ATTENTION'} "
        f"cycle={report.get('cycle')} "
        f"ch1_assets={report['ch1']['pinned_assets']} "
        f"ch2_rights={report['ch2']['rights_categories']} "
        f"vault={vault_tag} "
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
        return (
            f"[KHATTRI-GATE CLEARED] {VIP_ESCORT_CALLOUT} "
            f"(ch1_ready={ready_n} ch1_pending={pending_n} ch2={consign.get('ch2_active_episode')} publish_authorized=false)"
        )
    return "[KHATTRI-GATE HALTED] STOPPER ENGAGED — Consignment held at checkpost (publish_authorized=false)"


def _start_health_server(host: str, port: int, state_ref: dict[str, Any], lock: Lock) -> HTTPServer:
    if host not in ALLOWED_HEALTH_HOSTS:
        raise ValueError("health host must be 127.0.0.1 or 0.0.0.0")
    if not (1 <= port <= 65535):
        raise ValueError("health port out of bounds")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/livez":
                body = b'{"live":true,"worker":"ch1_ch2_readiness","publish_authorized":false}\n'
                code = 200
            elif self.path == "/readyz":
                with lock:
                    ready = bool(state_ref.get("ok"))
                body = (
                    b'{"ready":true,"publish_authorized":false}\n'
                    if ready
                    else b'{"ready":false,"publish_authorized":false}\n'
                )
                code = 200 if ready else 503
            else:
                body = b'{"error":"not_found"}\n'
                code = 404
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer((host, port), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Air-gapped read-only CH1+CH2 readiness worker")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root path")
    parser.add_argument("--once", action="store_true", help="Run a single cycle and exit")
    parser.add_argument("--summary-only", action="store_true", help="Emit scanner-safe 1-line summary")
    parser.add_argument("--interval", type=int, default=300, help="Seconds between cycles (60-3600)")
    parser.add_argument("--max-cycles", type=int, default=0, help="0 = continuous 24/7 loop")
    parser.add_argument("--health-host", default="127.0.0.1", help="Health bind host (127.0.0.1 or 0.0.0.0)")
    parser.add_argument("--health-port", type=int, default=0, help="Optional loopback health server port")
    parser.add_argument("--vault-path", type=Path, default=None, help="Optional outside-repo autopilot.secret_vault file to monitor read-only")
    parser.add_argument("--ledger-path", type=Path, default=None, help="Optional outside-repo hash-chained JSONL audit ledger path")
    parser.add_argument("--vip-escort", action="store_true", help="Emit Khattri-Gate VIP baton-passing escort alert line")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not (MIN_INTERVAL_SECONDS <= args.interval <= MAX_INTERVAL_SECONDS):
        print(f"Interval must be between {MIN_INTERVAL_SECONDS} and {MAX_INTERVAL_SECONDS} seconds.", file=sys.stderr)
        return 1
    if args.max_cycles < 0:
        print("max-cycles must be >= 0.", file=sys.stderr)
        return 1

    root = args.root.resolve()
    ledger_path: Path | None = None
    if args.ledger_path is not None:
        try:
            ledger_path = _ensure_outside_repo(args.ledger_path, root)
        except ValueError as exc:
            print(f"Invalid --ledger-path: {exc}", file=sys.stderr)
            return 1

    stop_signal = {"requested": False}

    def _on_signal(signum: int, frame: Any) -> None:
        stop_signal["requested"] = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    state_ref: dict[str, Any] = {"ok": False}
    lock = Lock()
    server: HTTPServer | None = None
    if args.health_port > 0:
        server = _start_health_server(args.health_host, args.health_port, state_ref, lock)

    try:
        cycle = 0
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
                        print("CH1_CH2_WORKER_STOPPED reason=ledger_integrity_tamper_detected", flush=True)
                        return 2
                print("CH1_CH2_WORKER_STOPPED reason=dead_man_switch_or_kill_switch", flush=True)
                return 2
            cycle += 1
            report = evaluate_once(root, cycle=cycle, vault_path=args.vault_path)
            if ledger_path is not None:
                try:
                    append_ledger_entry(
                        ledger_path,
                        {
                            "kind": "readiness_cycle",
                            "cycle": cycle,
                            "ok": report["ok"],
                            "vault_state": report["security_posture"]["secret_vault"]["state"],
                            "khattri_gate": report["security_posture"]["khattri_vip_gate"]["state"],
                            "publish_authorized": False,
                        },
                        root=root,
                    )
                except LedgerIntegrityError:
                    print("CH1_CH2_WORKER_STOPPED reason=ledger_integrity_tamper_detected", flush=True)
                    return 2
            with lock:
                state_ref["ok"] = report["ok"]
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
            for _ in range(args.interval):
                if kill_switch_active(root) or evaluate_dead_man_switch(root)["triggered"] or stop_signal["requested"]:
                    print("CH1_CH2_WORKER_STOPPED reason=dead_man_switch_or_kill_switch", flush=True)
                    return 2
                time.sleep(1)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
