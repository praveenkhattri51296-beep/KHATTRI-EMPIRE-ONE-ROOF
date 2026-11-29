"""Offline health doctor — one verdict over the whole 24/7 kit.

Reads kit reports, checks disk free and compares the already-bound local
release. Writes ``runtime/health.json`` with ``state`` healthy / attention /
critical. No restart, upload, updater launch or network call.

Checks:
* worker_liveness   — heartbeat.json age (fresh <=180s / stale / missing)
* ledger_growth     — khattri_v11_ledger.jsonl exists + non-empty + recent
* disk_free         — home-drive free % (critical <5%, attention <10%)
* thermal           — quotes runtime/thermal-guard.json (unknown when absent)
* backup            — quotes runtime/backup-verify.json (unknown when absent)
* tpm               — quotes runtime/tpm-readiness.json (unknown when absent)
* integrity         — quotes runtime/integrity-guard.json (halted = critical)
* firewall          — quotes runtime/secret-firewall.json self-test verdict
* audit_chain       — runs audit_receipts --verify (ok / broken / no_ledger)
* update_pending    — checks the current bound local V1 release through the
                      backup verifier; cannot select or approve an update

``critical`` means: worker heartbeat stale/missing, disk almost full, thermal
critical, or the audit chain broken. Everything else is ``attention`` at
most. A missing optional report is ``unknown``, never green, never critical.

Exit codes: 0 healthy, 2 needs attention (attention or critical — the state
field says which), 1 only when the report itself cannot be written.

Usage:
    python -I -B app/scripts/health_doctor.py  (bound local V1 feed, if available)
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from runpy import run_path

SCHEMA = "KHATTRI_HEALTH_V1"
REPORT_NAME = "health.json"
HEARTBEAT_FRESH_S = 180


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _read_json(path: Path) -> tuple[dict | None, str]:
    # Reports are local observations, not authenticated producer evidence.
    limit = 1024 * 1024
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("ambiguous_report")
            result[key] = value
        return result
    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("nonfinite_report")
        return number
    def reject_constant(_value):
        raise ValueError("nonfinite_report")
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            return None, "missing"
        if info.st_size > limit:
            return None, "oversized"
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
                return None, "unreadable"
            raw = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
        if len(raw) > limit:
            return None, "oversized"
        fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_nlink")
        current = path.lstat()
        if (len(raw) != info.st_size
                or any(getattr(info, key) != getattr(after, key) for key in fields)
                or any(getattr(info, key) != getattr(current, key) for key in fields)):
            return None, "unreadable"
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                         parse_float=finite, parse_constant=reject_constant)
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, RecursionError):
        return None, "unreadable"
    return (doc if isinstance(doc, dict) else None), ("ok" if isinstance(doc, dict) else "not_object")


def _run_module(scripts_dir: Path, name: str, args: list[str], timeout: int = 120) -> tuple[int, str]:
    target = scripts_dir / name
    if target.is_symlink() or not target.is_file():
        return 127, "module_missing_in_kit"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(target), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 126, f"module_launch_failed:{type(exc).__name__}"
    # The only caller uses the exit code for chain verification. Do not
    # buffer arbitrary/private child output that is never consumed.
    return proc.returncode, "output withheld"


def _check_liveness(runtime: Path) -> dict:
    hb, state = _read_json(runtime / "heartbeat.json")
    if state != "ok":
        return {"state": "critical", "detail": f"heartbeat_{state}"}
    age = None
    try:
        raw_stamp = (hb or {}).get("updated_at_utc")
        if not isinstance(raw_stamp, str) or raw_stamp.endswith(("-00:00", "-0000", "-00")):
            raise ValueError("heartbeat_timezone_unknown")
        # fromisoformat normalizes invalid offset minutes/seconds. Refuse
        # those components before parsing, retaining valid compact ISO forms.
        offset = re.search(r'[+-]([0-9]{2})(?::?([0-9]{2}))?(?::?([0-9]{2})(?:\.[0-9]{1,6})?)?$', raw_stamp)
        if offset and (int(offset[1]) > 23 or int(offset[2] or '0') > 59
                       or int(offset[3] or '0') > 59):
            raise ValueError("heartbeat_timezone_invalid")
        stamp = datetime.fromisoformat(raw_stamp)
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError("heartbeat_timezone_missing")
        delta = (datetime.now(timezone.utc) - stamp).total_seconds()
        if delta < 0:
            return {"state": "attention", "detail": "heartbeat_timestamp_in_future"}
        age = int(delta)
    except (ValueError, TypeError, OverflowError):
        pass
    if age is None:
        return {"state": "attention", "detail": "heartbeat_timestamp_unparseable"}
    if age <= HEARTBEAT_FRESH_S:
        return {"state": "healthy", "age_seconds": age, "cycle": (hb or {}).get("cycle")}
    return {"state": "critical", "detail": "heartbeat_stale", "age_seconds": age}


def _check_ledger(runtime: Path) -> dict:
    path = runtime / "khattri_v11_ledger.jsonl"
    try:
        if path.is_symlink() or not path.is_file():
            return {"state": "attention", "detail": "ledger_missing"}
        size = path.stat().st_size
        age = datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
        if age < 0:
            return {"state": "attention", "detail": "ledger_timestamp_in_future"}
    except OSError:
        return {"state": "attention", "detail": "ledger_unreadable"}
    if size <= 0:
        return {"state": "attention", "detail": "ledger_empty"}
    return {"state": "healthy" if age <= 3600 else "attention",
            "bytes": size, "age_seconds": int(age)}


def _check_disk() -> dict:
    try:
        usage = shutil.disk_usage(str(Path.home()))
        free_pct = 100.0 * usage.free / usage.total if usage.total else 0.0
    except OSError:
        return {"state": "unknown", "detail": "disk_usage_unavailable"}
    if free_pct < 5.0:
        return {"state": "critical", "free_percent": round(free_pct, 1)}
    if free_pct < 10.0:
        return {"state": "attention", "free_percent": round(free_pct, 1)}
    return {"state": "healthy", "free_percent": round(free_pct, 1)}


def _quote_report(runtime: Path, name: str, ok_states: set, bad_states: set) -> dict:
    doc, state = _read_json(runtime / name)
    if state != "ok":
        return {"state": "unknown", "detail": f"{name}_{state}"}
    inner = str(doc.get("state") or doc.get("readiness") or "unknown")
    if inner in ok_states:
        return {"state": "healthy", "report_state": inner}
    if inner in bad_states:
        return {"state": "critical", "report_state": inner}
    return {"state": "attention", "report_state": inner}


def _check_firewall(runtime: Path) -> dict:
    doc, state = _read_json(runtime / "secret-firewall.json")
    if state != "ok":
        return {"state": "unknown", "detail": "secret-firewall_not_reported"}
    inner = str((doc or {}).get("state") or "unknown")
    selftest = str((doc or {}).get("selftest") or "unknown")
    if inner == "blocking" and selftest == "passed":
        return {"state": "healthy", "report_state": inner,
                "lifetime_blocks": (doc or {}).get("lifetime_blocks", 0)}
    if inner == "selftest_failed":
        return {"state": "critical", "report_state": inner}
    return {"state": "attention", "report_state": inner, "selftest": selftest}


def _check_audit(scripts_dir: Path, runtime: Path) -> dict:
    if not (runtime / "system-audit.jsonl").is_file():
        return {"state": "unknown", "detail": "no_ledger_yet"}
    code, _tail = _run_module(scripts_dir, "audit_receipts.py",
                              ["--runtime", str(runtime), "--verify"])
    if code == 0:
        return {"state": "healthy", "detail": "chain_ok"}
    if code == 2:
        return {"state": "critical", "detail": "chain_broken"}
    return {"state": "attention", "detail": "audit_verify_inconclusive"}


def _check_update_pending(kit_root: Path, runtime: Path, sync_dir: Path | None) -> dict:
    # The legacy updater dry run now refuses by design. Reuse the same local
    # release comparison as backup, not the retired discovery/apply CLI.
    try:
        sibling = Path(__file__).resolve(strict=True).with_name("backup_verify.py")
        info = sibling.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError("unavailable_backup_verifier")
        check = run_path(str(sibling))["_check_drive_sync"](kit_root, runtime, sync_dir)
        state, detail = ("healthy" if check["state"] == "verified" else "unknown"), check["detail"]
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError, SyntaxError):
        state, detail = "unknown", "bound_v1_observation_unavailable"
    return {"state": state, "detail": detail, "scope": "bound_local_release_only",
            "pending_update_verified": False}


def build_report(kit_root: Path, runtime: Path, sync_dir: Path | None) -> dict:
    scripts_dir = kit_root / "app" / "scripts"
    checks = {
        "worker_liveness": _check_liveness(runtime),
        "ledger_growth": _check_ledger(runtime),
        "disk_free": _check_disk(),
        "thermal": _quote_report(runtime, "thermal-guard.json",
                                 {"normal"}, {"critical"}),
        "backup": _quote_report(runtime, "backup-verify.json", {"local_checks_passed"}, set()),
        "tpm": _quote_report(runtime, "tpm-readiness.json", {"ready"}, set()),
        "integrity": _quote_report(runtime, "integrity-guard.json",
                                   {"verified", "recovered"}, {"halted"}),
        "firewall": _check_firewall(runtime),
        "audit_chain": _check_audit(scripts_dir, runtime),
        "update_pending": _check_update_pending(kit_root, runtime, sync_dir),
    }
    states = {c["state"] for c in checks.values()}
    if "critical" in states:
        state = "critical"
    elif states != {"healthy"}:
        state = "attention"
    else:
        state = "healthy"
    return {
        "schema": SCHEMA,
        "checked_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": state,
        "checks": checks,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Offline health doctor (read-only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--sync-dir", default=None, help="Optional exact match against the already-bound V1 core feed")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/health.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)
    sync_text = clean_path_arg(args.sync_dir)
    sync_dir = Path(sync_text).expanduser() if sync_text else None

    report = build_report(kit_root, runtime, sync_dir)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"HEALTH_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    states = ", ".join(f"{k}={v['state']}" for k, v in report["checks"].items())
    print(f"HEALTH_OK state={report['state']} {states} network_calls=0 path={_diag_path(out)}",
          flush=True)
    return 0 if report["state"] == "healthy" else 2




CRASH_LOG_NAME = "health-doctor-crash.log"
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
        print(f"HEALTH_DOCTOR_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
