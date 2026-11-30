"""One-glance nightly status for the v11 laptop kit.

Reads what the worker already wrote (`heartbeat.json`, `khattri_v11_ledger.jsonl`)
plus the schedule and the Stage-1 queue plan, and emits a single small JSON the
Owner can open from Drive on a phone.

Truth rules this module will not break:

* It never invents a status. A missing input reports `unknown`, never `ok`.
* `publish_authorized` is always reported as observed, never as hoped for.
* Stage 2 is reported as blocked with the exact reason, so a green Stage 1 can
  never be mistaken for "CH1 is about to upload".
* Status building uses no network. Optional milestone delivery uses the existing
  Telegram helper only with KHATTRI_TELEGRAM_MILESTONES=1; otherwise queue-only.
* v11.12+: a build failure writes an honest in-band error file and the
  --watch loop retries next pass instead of dying silently.
* v11.17+: `cloud_vs_laptop_24x7` states the exact laptop-vs-cloud truth:
  laptop liveness (heartbeat), Drive-mirror freshness (.mirror-status),
  the private-cloud pool report (storage-pool), and the scheduler job set
  actually running — so a stale loop can never hide behind fresh sidecars.

Usage:
    python -I -B app/scripts/nightly_status.py --runtime runtime --out runtime/nightly-status.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_NIGHTLY_STATUS_V1"

# Reason Stage 2 cannot flip tonight, in one honest line. Kept in code so the
# summary cannot drift from the truth even if a doc is edited.
STAGE2_BLOCKER = (
    "E4(a)-(c) gate-derived authority is merged in main, but Stage 2 still needs: "
    "(1) an unexpired Ed25519 Owner consent bound to the exact slot + asset hashes, "
    "(2) a private-vault OAuth session passing the scope firewall, "
    "(3) the E4(d) legal-uploader hook READY, and (4) a reviewed Phase 2 executor "
    "(the Phase 1 hook proves preconditions but never executes; the Phase 2 executor "
    "ships in kit v11.9+ but stays unproven — it fires only from the Owner's real "
    "terminal with consent + vault). Zero uploads done."
)

# Per-pillar Stage-2 owner lock files. Detection and reporting only: no uploader is
# wired in this kit, so a lock file NEVER causes a publish by itself. The Owner
# creates the file for one pillar after reviewing that pillar; until then the
# pillar stays PRE_STAGED_NOT_AUTHORIZED.
OWNER_FINAL_GO_FILES = {
    "ch2": "OWNER-FINAL-GO-CH2.flag",
    "instagram": "OWNER-FINAL-GO-INSTAGRAM.flag",
    "facebook": "OWNER-FINAL-GO-FACEBOOK.flag",
}

PAUSE_NAMES = ("PAUSE.flag", "STOP")
SECURITY_HALT_NAME = "SECURITY-HALT.flag"


def clean_path_arg(raw: object) -> str:
    """Same Windows quoting tolerance as kit_version.py (cmd backslash-quote artifact)."""
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def path_problem(raw: object) -> str | None:
    text = "" if raw is None else str(raw)
    for ch in text:
        if ch in ('"', "'"):
            return "embedded_quote"
        if ord(ch) < 32 or ch == "\x7f":
            return "control_character"
    return None


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'


def _security_halt(runtime_dir: Path) -> dict:
    """Read-only peek at the worker's security-halt marker (fixed tokens only)."""
    marker = runtime_dir / SECURITY_HALT_NAME
    state = {"marker_present": marker.is_file() or marker.is_symlink(), "reason": None}
    if not state["marker_present"]:
        return state
    try:
        doc = json.loads(marker.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("schema") == "KHATTRI_SECURITY_HALT_V1":
            reason = doc.get("reason")
            state["reason"] = reason if isinstance(reason, str) and len(reason) <= 64 else "unrecognised_token"
        else:
            state["reason"] = "unrecognised_schema"
    except (OSError, ValueError):
        state["reason"] = "unreadable"
    return state


def _owner_final_go(kit_root: Path) -> dict:
    app_dir = kit_root / "app"
    out = {}
    for pillar, name in OWNER_FINAL_GO_FILES.items():
        present = (app_dir / name).is_file()
        out[pillar] = {
            "lock_file": name,
            "lock_present": present,
            "state": "owner_go_recorded_report_only" if present else "waiting_for_owner_go",
            "effect": "report_only_no_uploader_wired",
        }
    return out


def _read_json(path: Path) -> tuple[dict | None, str]:
    if not path.is_file():
        return None, "missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError) as exc:
        return None, f"unreadable:{type(exc).__name__}"


# Kit v11.20+: read-only Trading Paper Status display, same containment as the
# worker quoter (RULE 15 Zero-Mix, trading_finance_access=false): one bounded
# read of the owner's separate paper-trading process output; never writes,
# never signals, never executes; sensitive-looking keys dropped; missing file
# is not_reported, garbage is report_invalid — never green. Standalone copy
# (this script must stay dependency-free); pinned by the same canned fixtures
# as the worker quoter so the two can never drift apart silently.
TRADING_PAPER_STATUS_PATH = "G:\\My Drive\\KHATTRI-BLIND-OUTPUT\\trading-status.json"
TRADING_PAPER_SCHEMA = "KHATTRI_TRADING_PAPER_STATUS_V1"
_TRADING_PAPER_SENSITIVE_SUBSTRINGS = (
    "key", "secret", "token", "password", "passwd", "private", "auth",
    "credential", "seed", "mnemonic", "signature", "signature", "passphrase")
_TRADING_PAPER_MAX_FIELD_CHARS = 128
_TRADING_PAPER_MAX_FIELDS = 24
_TRADING_PAPER_MAX_BYTES = 65536


def _trading_paper_blank(state: str) -> dict:
    return {"schema": TRADING_PAPER_SCHEMA, "state": state, "mode": None,
            "paper_only": False, "fields": {}, "reported": False}


def read_trading_paper_status(path_override=None) -> dict:
    """Quote the blind paper-trading status file. Pure display fact.

    Same contract as the worker quoter: reported / not_reported /
    report_invalid; at most 24 display-safe scalars; paper_only True only
    when the file explicitly says mode == "paper". Never raises.
    """
    try:
        path = Path(path_override if path_override is not None
                    else TRADING_PAPER_STATUS_PATH)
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
    fields = {}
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
    except Exception:
        return _trading_paper_blank("report_invalid")
    mode = fields.get("mode")
    mode = mode if isinstance(mode, str) and mode else None
    return {"schema": TRADING_PAPER_SCHEMA, "state": "reported", "mode": mode,
            "paper_only": mode == "paper", "fields": fields, "reported": True}


def _ledger_tail(path: Path, limit: int = 3) -> list[dict]:
    if not path.is_file():
        return []
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        return []
    out = []
    for ln in lines[-limit:]:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def _queue_plan(kit_root: Path) -> dict:
    """Best-effort Stage-1 queue plan from the worker module, never fatal."""
    app = kit_root / "app"
    worker_py = app / "deployment" / "ch1_ch2_worker" / "worker.py"
    if not worker_py.is_file():
        return {"available": False, "reason": "worker_module_absent"}
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_kit_worker", worker_py)
        if spec is None or spec.loader is None:
            return {"available": False, "reason": "worker_module_unloadable"}
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        plan = mod.queue_advance_plan(root=app)
        return {
            "available": True,
            "slots_evaluated": plan.get("slots_evaluated"),
            "slots_ready": plan.get("slots_ready"),
            "next_slot_id": plan.get("next_slot_id"),
            "schema": plan.get("schema"),
        }
    except Exception as exc:  # noqa: BLE001 - a status file must never crash a kit
        return {"available": False, "reason": f"queue_plan_failed:{type(exc).__name__}"}


MIRROR_FRESH_SECONDS = 600  # mirror passes every ~60s; 10x grace, then stale.


def _age_seconds(iso_text: object) -> int | None:
    """Best-effort age of an ISO-8601 UTC stamp. None when unparseable."""
    if not isinstance(iso_text, str) or not iso_text.strip():
        return None
    try:
        stamp = datetime.fromisoformat(iso_text.strip())
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    try:
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        # A future timestamp is invalid evidence, not a zero-age heartbeat.
        if age < 0:
            return None
        return int(age)
    except (OverflowError, ValueError):
        return None


def cloud_vs_laptop_24x7(runtime_dir: Path, *, liveness: str,
                         heartbeat_age_s: int | None) -> dict:
    """Exact laptop-vs-cloud 24/7 truth. Read-only, never raises, never invents.

    * laptop: quotes the heartbeat liveness computed by build_status.
    * cloud_mirror: quotes runtime/.mirror-status.json (last Drive pass).
    * private_cloud_pool: quotes runtime/storage-pool.json (multi-drive pool).
    * scheduler_jobs_seen: exact job names the RUNNING scheduler reports —
      exposes a stale scheduler (old job set on a new kit) honestly.
    Verdict vocabulary is fixed: laptop_{live,stale,unknown} +
    cloud_{mirrored,stale,unknown}. The pool is informational only.
    """
    try:
        mirror_doc, mirror_state = _read_json(runtime_dir / ".mirror-status.json")
    except Exception:
        mirror_doc, mirror_state = None, "unreadable"
    try:
        pool_doc, pool_state = _read_json(runtime_dir / "storage-pool.json")
    except Exception:
        pool_doc, pool_state = None, "unreadable"
    try:
        sched_doc, sched_state = _read_json(runtime_dir / "scheduler-status.json")
    except Exception:
        sched_doc, sched_state = None, "unreadable"

    mirror_doc = mirror_doc if isinstance(mirror_doc, dict) else {}
    pool_doc = pool_doc if isinstance(pool_doc, dict) else {}
    sched_doc = sched_doc if isinstance(sched_doc, dict) else {}

    last_pass = mirror_doc.get("last_pass_utc")
    last_pass_age = _age_seconds(last_pass)
    if mirror_state != "ok":
        cloud = "unknown"
    elif last_pass_age is None:
        cloud = "unknown"
    elif last_pass_age <= MIRROR_FRESH_SECONDS:
        cloud = "mirrored"
    else:
        cloud = "stale"

    lap = ("live" if liveness == "fresh"
           else "stale" if liveness == "stale" else "unknown")

    jobs = sched_doc.get("jobs")
    jobs_seen = sorted(str(k) for k in jobs.keys()) if isinstance(jobs, dict) else []
    drives = pool_doc.get("drives")
    retention = pool_doc.get("retention") if isinstance(pool_doc.get("retention"), dict) else {}
    routing = pool_doc.get("routing") if isinstance(pool_doc.get("routing"), dict) else {}

    return {
        "laptop": {
            "liveness": liveness,
            "heartbeat_age_seconds": heartbeat_age_s,
        },
        "cloud_mirror": {
            "report_state": mirror_state,
            "last_pass_utc": last_pass if isinstance(last_pass, str) else None,
            "last_pass_age_seconds": last_pass_age,
            "copied": mirror_doc.get("copied"),
            "unchanged": mirror_doc.get("unchanged"),
            "absent": mirror_doc.get("absent"),
            "failed": mirror_doc.get("failed"),
            "firewall_blocked": mirror_doc.get("firewall_blocked"),
            "secrets_copied": mirror_doc.get("secrets_copied"),
        },
        "private_cloud_pool": {
            "report_state": pool_state,  # receipt readability is not capacity health
            "mode": pool_doc.get("mode"),
            "capacity_state": pool_doc.get("state") if pool_doc.get("mode") == "capacity_only" else None,
            "generated_utc": pool_doc.get("generated_utc") if isinstance(pool_doc.get("generated_utc"), str) else None,
            "drives_seen": len(drives) if isinstance(drives, list) else None,
            "freest_pool_drive": pool_doc.get("freest_pool_drive"),
            "cold_target": pool_doc.get("cold_target"),
            "retention_compressed": retention.get("compressed"),
            "retention_deduped": retention.get("deduped"),
            "routing_moved": routing.get("moved"),
        },
        "scheduler": {
            "report_state": sched_state,
            "tick_utc": sched_doc.get("tick_utc") if isinstance(sched_doc.get("tick_utc"), str) else None,
            "jobs_seen": jobs_seen,
        },
        "verdict": f"laptop_{lap}_cloud_{cloud}",
    }


def _telegram_observation(runtime: Path) -> dict:
    # Same packaged implementation as the owned sender; no credentials/network.
    from runpy import run_path
    try:
        doc, state = _read_json(runtime / 'telegram-milestones.json')
        observe = run_path(str(Path(__file__).resolve().with_name('telegram_status_notifier.py')))['milestone_observation']
        return observe(doc if state == 'ok' else None)
    except (OSError, ValueError, KeyError, RuntimeError, SyntaxError):
        return {'schema': 'KHATTRI_TELEGRAM_OBSERVATION_V1', 'state': 'unavailable',
                'scope': 'stored_outbox_only', 'destination_matched_response_observed': False,
                'device_delivery_verified': False, 'network_calls': 0}


def build_status(kit_root: Path, runtime_dir: Path) -> dict:
    hb, hb_state = _read_json(runtime_dir / "heartbeat.json")
    ver, ver_state = _read_json(kit_root / "VERSION.json")

    hb_age_s = _age_seconds(hb.get("updated_at_utc")) if hb else None

    # Heartbeat liveness: 60s interval, so >3 intervals of silence is not fine.
    if hb_state != "ok":
        live = "unknown"
    elif hb_age_s is None:
        live = "unknown"
    elif hb_age_s <= 180:
        live = "fresh"
    else:
        live = "stale"

    queue = _queue_plan(kit_root)
    tail = _ledger_tail(runtime_dir / "khattri_v11_ledger.jsonl")

    app_dir = kit_root / "app"
    pause_files = [n for n in PAUSE_NAMES if (app_dir / n).exists() or (app_dir / n).is_symlink()]
    owner_pause = bool(pause_files)
    halt = _security_halt(runtime_dir)
    final_go = _owner_final_go(kit_root)
    suite_doc, suite_state = _read_json(runtime_dir / "stage1-suite.json")
    hook_doc, hook_state = _read_json(runtime_dir / "legal-uploader-hook.json")
    result_doc, result_state = _read_json(runtime_dir / "legal-uploader-result.json")
    # Kit v11.10+: laptop system layers (thermal, TPM, backup, health, audit).
    sys_doc, sys_state = _read_json(runtime_dir / "system-suite.json")
    health_doc, health_state = _read_json(runtime_dir / "health.json")
    thermal_doc, thermal_state = _read_json(runtime_dir / "thermal-guard.json")
    throttle_flag = (runtime_dir / "THROTTLE.flag").is_file() or (runtime_dir / "THROTTLE.flag").is_symlink()

    ch1_ready = queue.get("slots_ready") if queue.get("available") else None
    ch1_total = queue.get("slots_evaluated") if queue.get("available") else None
    stage1_ch1 = {
        "pillar": "CH1",
        "state": ("ready" if isinstance(ch1_ready, int) and ch1_total and ch1_ready >= ch1_total
                  else "partial" if isinstance(ch1_ready, int) else "unknown"),
        "slots_ready": ch1_ready,
        "slots_evaluated": ch1_total,
        "rule11_english_only": True,
    }
    # CH2 / IG / FB: without a suite report there is still no wired prep to
    # claim, so the honest default stays "not wired". When stage1-suite.json
    # exists, each pillar quotes its suite module verdict (report-only).
    suite_modules = (suite_doc or {}).get("modules") if suite_state == "ok" else None
    igfb_verdict = (suite_modules or {}).get("igfb_prep") if isinstance(suite_modules, dict) else None
    igfb_state = (igfb_verdict or {}).get("state") if isinstance(igfb_verdict, dict) else None
    ch2_verdict = (suite_modules or {}).get("ch2_prep") if isinstance(suite_modules, dict) else None
    ch2_state = (ch2_verdict or {}).get("state") if isinstance(ch2_verdict, dict) else None
    ch2_checklist = (ch2_verdict or {}).get("checklist_state") if isinstance(ch2_verdict, dict) else None
    igfb_detail = {
        "ok": "igfb_prep specs written by the Stage-1 suite (report-only, needs OWNER-FINAL-GO flag for Stage 2)",
        "partial": "igfb_prep prepared some topics; see runtime/stage1-suite.json errors",
        "pending": "igfb_prep waiting on Owner runtime/stage1-topics.json",
        "error": "igfb_prep errored; see runtime/stage1-suite.json",
    }.get(igfb_state or "", "prep exists in-repo only as plans; this kit ships no evaluator - not reported green")
    ch2_detail = {
        "ok": f"ch2_prep checklist {ch2_checklist} on tb-s01e01 boards (report-only, needs OWNER-FINAL-GO flag for Stage 2)",
        "partial": "ch2_prep ran with warnings; see runtime/stage1-suite.json",
        "pending": "ch2_prep waiting on episode boards",
        "error": "ch2_prep errored; see runtime/stage1-suite.json",
    }.get(ch2_state or "", "no CH2 prep verdict in the suite report - not reported green")
    stage1_other = [
        {"pillar": "CH2",
         "state": ("pre_go_prepared_report_only" if ch2_state == "ok"
                   else "pre_staged_not_wired_in_kit" if ch2_state is None
                   else f"ch2_prep_{ch2_state}"),
         "detail": ch2_detail},
        {"pillar": "Instagram",
         "state": ("pre_go_prepared_report_only" if igfb_state == "ok"
                   else "pre_staged_not_wired_in_kit" if igfb_state is None
                   else f"igfb_prep_{igfb_state}"),
         "detail": igfb_detail},
        {"pillar": "Facebook",
         "state": ("pre_go_prepared_report_only" if igfb_state == "ok"
                   else "pre_staged_not_wired_in_kit" if igfb_state is None
                   else f"igfb_prep_{igfb_state}"),
         "detail": igfb_detail},
    ]
    stage1_state = "paused" if owner_pause else ("prep_running" if live == "fresh" else "prep_not_proven")

    return {
        "telegram_milestones": _telegram_observation(runtime_dir),
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "kit": {
            "version": (ver or {}).get("version") if ver_state == "ok" else None,
            "main_commit": (ver or {}).get("main_commit") if ver_state == "ok" else None,
            "manifest_state": ver_state,
        },
        "worker": {
            "heartbeat_state": hb_state,
            "liveness": live,
            "heartbeat_age_seconds": hb_age_s,
            "cycle": (hb or {}).get("cycle"),
            "pid": (hb or {}).get("pid"),
            "ok": (hb or {}).get("ok"),
            "publish_authorized": (hb or {}).get("publish_authorized"),
            "gate": (hb or {}).get("khattri_gate"),
            "self_defense": (hb or {}).get("self_defense"),
            "auto_cleaner": (hb or {}).get("auto_cleaner"),
            "throttled": (hb or {}).get("throttled"),
            "throttle_flag_present": throttle_flag,
        },
        "system": {
            "suite_report_state": sys_state,
            "suite_state": (sys_doc or {}).get("state") if sys_state == "ok" else None,
            "suite_modules": (
                {str(k): (v or {}).get("state")
                 for k, v in ((sys_doc or {}).get("modules") or {}).items()}
                if sys_state == "ok" and isinstance((sys_doc or {}).get("modules"), dict) else {}
            ),
            "health_state": (health_doc or {}).get("state") if health_state == "ok" else None,
            "thermal_state": (thermal_doc or {}).get("state") if thermal_state == "ok" else None,
        },
        "stage1": {
            "state": stage1_state,
            "owner_pause": owner_pause,
            "pause_files_present": pause_files,
            "security_halt": halt,
            "pillars": [stage1_ch1, *stage1_other],
            "suite": {
                "report_state": suite_state,
                "suite_state": (suite_doc or {}).get("state") if suite_state == "ok" else None,
                "generated_utc": (suite_doc or {}).get("generated_utc") if suite_state == "ok" else None,
                "modules": (
                    {str(k): (v or {}).get("state") for k, v in suite_modules.items()}
                    if isinstance(suite_modules, dict) else {}
                ),
            },
            "queue": queue,
            "ledger_entries_seen": len(tail),
            "last_ledger_kind": (tail[-1].get("event", {}) or {}).get("kind") if tail else None,
        },
        "stage2": {
            "state": "blocked",
            "ch1": {
                "policy": "standing GO by RULE 9/33 (Owner order 2026-11-20), 100% pure English only (RULE 11)",
                "state": "standing_go_consent_and_executor_blocked",
                "blocker": STAGE2_BLOCKER,
                "e4d_hook": {
                    "report_state": hook_state,
                    "hook_state": (hook_doc or {}).get("state") if hook_state == "ok" else None,
                    "slot_id": (hook_doc or {}).get("slot_id") if hook_state == "ok" else None,
                    "upload_authorized": bool((hook_doc or {}).get("upload_authorized")) if hook_state == "ok" else False,
                    "upload_executed": bool((hook_doc or {}).get("upload_executed")) if hook_state == "ok" else False,
                },
                "e4d_executor_result": {
                    "report_state": result_state,
                    "video_id": (result_doc or {}).get("video_id") if result_state == "ok" else None,
                    "slot_id": (result_doc or {}).get("slot_id") if result_state == "ok" else None,
                    "uploaded_utc": (result_doc or {}).get("uploaded_utc") if result_state == "ok" else None,
                    "privacy": (result_doc or {}).get("privacy") if result_state == "ok" else None,
                },
                "next_actions": [
                    "Owner signs a per-slot Ed25519 consent bound to the locked asset hashes",
                    "Owner completes the private-vault OAuth session (upload + readonly scopes only)",
                    "Owner runs the E4(d) legal-uploader hook until it reports READY",
                    "Owner runs the Phase 2 executor from a real terminal when a slot is READY (0 uploads until then)",
                ],
            },
            "ch2": final_go["ch2"],
            "instagram": final_go["instagram"],
            "facebook": final_go["facebook"],
            "owner_final_go_rule": "CH2/IG/FB push only after the Owner creates the per-pillar OWNER-FINAL-GO-*.flag; detection is report-only, nothing uploads either way",
            "uploads_performed": 0,
        },
        "cloud_vs_laptop_24x7": cloud_vs_laptop_24x7(
            runtime_dir, liveness=live, heartbeat_age_s=hb_age_s,
        ),
        "trading_paper_status": read_trading_paper_status(),
        "locks": {
            "wipe": False,
            "trading_finance_access": False,
            "pem_in_kit": 0,
            "ch1_english_only": True,
            "zero_mix": True,
        },
        "network_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write a one-glance nightly kit status.")
    ap.add_argument("--kit-root", default=".", help="Kit root (contains VERSION.json)")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder with heartbeat + ledger")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/nightly-status.json)")
    ap.add_argument("--watch", action="store_true", help="Refresh forever")
    ap.add_argument("--interval", type=int, default=60, help="Seconds between refreshes")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if os.name == "nt":
        from runpy import run_path

        try:
            allowed = run_path(str(Path(__file__).resolve().with_name("boot_preflight.py")))["in_owned_job"]("KHATTRI-NIGHTLY-STATUS")
        except (OSError, KeyError, RuntimeError, SyntaxError):
            allowed = False
        if not allowed:
            return 2

    for label, raw in (("kit-root", args.kit_root), ("runtime", args.runtime), ("out", args.out)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"NIGHTLY_STATUS_REFUSED reason={problem} arg={label} value={raw!r}", flush=True)
                return 2
    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    out = Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / "nightly-status.json"

    if args.watch:
        import time
        print(f"NIGHTLY_STATUS_WATCH_ACTIVE interval={args.interval}s out={_diag_path(out)}", flush=True)
        while True:
            rc = _write_once(kit_root, runtime, out)
            if rc != 0:
                return rc
            try:
                time.sleep(max(10, args.interval))
            except KeyboardInterrupt:
                print("NIGHTLY_STATUS_WATCH_STOPPED reason=interrupt", flush=True)
                return 0

    return _write_once(kit_root, runtime, out)


def _error_status(where: str, exc: BaseException) -> dict:
    """Honest error-shape file: the writer failed, and says so in-band."""
    return {
        "schema": SCHEMA,
        "status": "error",
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "error": {"where": where, "type": type(exc).__name__},
        "kit": {"version": None, "main_commit": None, "manifest_state": "unknown"},
        "worker": {"heartbeat_state": "unknown", "liveness": "unknown"},
        "stage1": {"state": "unknown"},
        "stage2": {"state": "blocked", "uploads_performed": 0},
        "locks": {"wipe": False, "trading_finance_access": False},
        "network_calls": 0,
    }


def _write_status(out: Path, status: dict) -> None:
    """Atomic local status replacement; never follow a scratch or output link."""
    out = out.absolute()
    def route_identity():
        result = []
        for parent in reversed(out.parents):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('unsafe status route')
            result.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(result)
    def fingerprint(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    def target_identity():
        try:
            info = out.lstat()
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            raise OSError('unsafe status target')
        return fingerprint(info)
    route, original = route_identity(), target_identity()
    encoded = (json.dumps(status, indent=2, sort_keys=True, allow_nan=False) + '\n').encode('utf-8')
    fd, name = tempfile.mkstemp(prefix='.nightly-status-', suffix='.tmp', dir=out.parent)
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
        with os.fdopen(fd, 'wb') as stream:
            created = os.fstat(stream.fileno())
            stream.write(encoded);stream.flush();os.fsync(stream.fileno())
            completed = fingerprint(os.fstat(stream.fileno()))
        if (not owned() or fingerprint(scratch.lstat()) != completed
                or target_identity() != original):
            raise OSError('status changed before replacement')
        os.replace(scratch, out)
        if route_identity() != route or fingerprint(out.lstat())[:6] != completed[:6]:
            raise OSError('status changed after replacement')
    finally:
        if owned():
            scratch.unlink(missing_ok=True)


def _write_once(kit_root: Path, runtime: Path, out: Path) -> int:
    try:
        status = build_status(kit_root, runtime)
    except Exception as exc:  # noqa: BLE001 - a status writer must never die silently
        print(f"NIGHTLY_STATUS_BUILD_FAILED err={type(exc).__name__}", flush=True)
        status = _error_status("build_status", exc)
    try:
        # Refuse linked existing ancestors before mkdir can create anything
        # through them. Missing plain runtime directories remain supported.
        for parent in (*reversed(runtime.absolute().parents), runtime.absolute()):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('unsafe runtime route')
        runtime.mkdir(parents=True, exist_ok=True)
        _write_status(out, status)
    except (OSError, ValueError) as exc:
        print(f"NIGHTLY_STATUS_WRITE_FAILED err={type(exc).__name__} path={_diag_path(out)}", flush=True)
        return 1

    # Same owned nightly sidecar, not a new sender daemon or supervisor delay.
    # Queue-only by default; delivery requires explicit host environment opt-in.
    try:
        from runpy import run_path
        notifier = run_path(str(Path(__file__).resolve().with_name("telegram_status_notifier.py")))
        outcome = notifier["milestone_tick"](runtime)
        if outcome in ("hold", "unknown"):
            print("TELEGRAM_MILESTONE_HOLD reason=" + outcome, flush=True)
    except Exception:
        print("TELEGRAM_MILESTONE_HOLD reason=local_hook_failed", flush=True)

    # Separate, independently-gated 5-channel (CH1/CH2/CH3/Instagram/Facebook)
    # readiness snapshot. Distinct env var from the CH1 upload-milestone hook
    # above on purpose: this is a different message with a different purpose
    # (owner's "how far along is everything" check-in), not a CH1 publish
    # event. Opt-in only, same as the hook above; never fatal to this writer.
    if os.environ.get("KHATTRI_CHANNEL_READINESS_NOTIFY") == "1":
        try:
            # channel_readiness_notifier.py imports its sibling
            # telegram_status_notifier.py as a top-level module (not via
            # run_path), so its own script directory must be on sys.path for
            # that import to resolve; restore sys.path afterward either way.
            scripts_dir = str(Path(__file__).resolve().parent)
            _path_added = scripts_dir not in sys.path
            if _path_added:
                sys.path.insert(0, scripts_dir)
            try:
                import importlib.util as _ilu
                _spec = _ilu.spec_from_file_location(
                    "channel_readiness_notifier",
                    Path(__file__).resolve().with_name("channel_readiness_notifier.py"),
                )
                readiness = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(readiness)
            finally:
                if _path_added:
                    try:
                        sys.path.remove(scripts_dir)
                    except ValueError:
                        pass
            repo_root = readiness.REPO_ROOT
            env_path = repo_root / ".env"
            sent, _msg = readiness.notify_channels_once(repo_root, env_path)
            print("CHANNEL_READINESS_NOTIFY_" + ("SENT" if sent else "HELD"), flush=True)
        except Exception:
            print("CHANNEL_READINESS_NOTIFY_HOLD reason=local_hook_failed", flush=True)

    # Defensive summary: the error-shape file lacks full-shape keys, and a
    # summary print must never be what kills the writer.
    w = status.get("worker", {}) if isinstance(status, dict) else {}
    kit = status.get("kit", {}) if isinstance(status, dict) else {}
    s1 = status.get("stage1", {}) if isinstance(status, dict) else {}
    s2 = status.get("stage2", {}) if isinstance(status, dict) else {}
    print(
        f"NIGHTLY_STATUS_OK path={out} kit={kit.get('version')} "
        f"liveness={w.get('liveness')} cycle={w.get('cycle')} "
        f"stage1={s1.get('state')} owner_pause={s1.get('owner_pause')} "
        f"stage2={s2.get('state')} "
        f"publish_authorized={w.get('publish_authorized')} uploads=0",
        flush=True,
    )
    return 0




CRASH_LOG_NAME = "nightly-status-crash.log"
CRASH_SCHEMA = "KHATTRI_SIDECAR_CRASH_V1"


def _crash_runtime_dir(argv=None):
    """Best-effort runtime dir from --runtime (default: ./runtime)."""
    args = list(sys.argv[1:] if argv is None else argv)
    for i, arg in enumerate(args):
        if arg == "--runtime" and i + 1 < len(args):
            try:
                return Path(args[i + 1]).expanduser()
            except Exception:
                break
    return Path("runtime")


def _write_crash_log(crash_name, exc, argv=None):
    """One-line crash receipt. Never raises, never prints secrets."""
    try:
        args = [str(a) for a in (sys.argv[1:] if argv is None else argv)][-4:]
        payload = {
            "schema": CRASH_SCHEMA,
            "sidecar": crash_name,
            "utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "error_type": type(exc).__name__,
            "argv_tail": args,
        }
        runtime_dir = _crash_runtime_dir(argv)
        runtime_dir.mkdir(parents=True, exist_ok=True)
        tmp = runtime_dir / (crash_name + ".tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(runtime_dir / crash_name)
    except Exception:
        pass


def _guarded_main(argv=None, _main=None):
    """Run main(); any escaping death becomes a crash receipt, never silence."""
    target = _main if _main is not None else main
    try:
        return target() if argv is None else target(argv)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:  # noqa: BLE001 - death must leave a receipt
        print(f"NIGHTLY_STATUS_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
