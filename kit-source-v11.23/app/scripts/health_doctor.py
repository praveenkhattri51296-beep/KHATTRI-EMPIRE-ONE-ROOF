"""Offline health doctor — one verdict over the whole 24/7 kit.

Reads only what the kit already wrote (heartbeat, ledger, thermal, backup,
TPM and audit reports) plus two live probes (disk free, updater dry-run),
and writes ``runtime/health.json`` with ``state`` healthy / attention /
critical. Read-only: it changes nothing, restarts nothing, uploads nothing,
touches no network (the updater dry-run it shells out to is itself offline).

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
* update_pending    — runs auto_updater --once --dry-run against --sync-dir
                      (none_available / available_<ver> / sync_not_configured)

``critical`` means: worker heartbeat stale/missing, disk almost full, thermal
critical, or the audit chain broken. Everything else is ``attention`` at
most. A missing optional report is ``unknown``, never green, never critical.

Exit codes: 0 healthy, 2 needs attention (attention or critical — the state
field says which), 1 only when the report itself cannot be written.

Usage:
    python -I -B app/scripts/health_doctor.py --sync-dir "G:\\My Drive\\00-KHATTRI-LAPTOP-24X7-CORE-V11"
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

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
    try:
        if path.is_symlink() or not path.is_file():
            return None, "missing"
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "unreadable"
    return (doc if isinstance(doc, dict) else None), ("ok" if isinstance(doc, dict) else "not_object")


def _run_module(scripts_dir: Path, name: str, args: list[str], timeout: int = 120) -> tuple[int, str]:
    target = scripts_dir / name
    if target.is_symlink() or not target.is_file():
        return 127, "module_missing_in_kit"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(target), *args],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 126, f"module_launch_failed:{type(exc).__name__}"
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def _check_liveness(runtime: Path) -> dict:
    hb, state = _read_json(runtime / "heartbeat.json")
    if state != "ok":
        return {"state": "critical", "detail": f"heartbeat_{state}"}
    age = None
    try:
        stamp = datetime.fromisoformat(str((hb or {}).get("updated_at_utc")))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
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
        age = max(0.0, datetime.now(timezone.utc).timestamp() - path.stat().st_mtime)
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


def _check_update_pending(scripts_dir: Path, kit_root: Path, runtime: Path,
                          sync_dir: Path | None) -> dict:
    if sync_dir is None:
        return {"state": "unknown", "detail": "sync_not_configured"}
    code, tail = _run_module(
        scripts_dir, "auto_updater.py",
        ["--kit-root", str(kit_root), "--runtime", str(runtime),
         "--sync-dir", str(sync_dir), "--once", "--dry-run"], timeout=180)
    # Updater dry-run semantics: exit 0 + would_update = newer kit waiting;
    # exit 2 + UP_TO_DATE/NO_CANDIDATE = nothing to do. Parse the words, not
    # just the code, so "up to date" is never misread as inconclusive.
    if code == 127 or code == 126:
        return {"state": "attention", "detail": "updater_module_unavailable"}
    version = None
    for line in tail.splitlines():
        if "AUTO_UPDATE_CANDIDATE" in line and "version=" in line:
            version = line.split("version=", 1)[1].strip()[:32]
    if "would_update" in tail:
        return {"state": "attention", "detail": "update_available",
                "candidate": version}
    if "AUTO_UPDATE_UP_TO_DATE" in tail or "AUTO_UPDATE_NO_CANDIDATE" in tail:
        return {"state": "healthy", "detail": "no_update_available"}
    return {"state": "attention", "detail": "updater_dry_run_inconclusive"}


def build_report(kit_root: Path, runtime: Path, sync_dir: Path | None) -> dict:
    scripts_dir = kit_root / "app" / "scripts"
    checks = {
        "worker_liveness": _check_liveness(runtime),
        "ledger_growth": _check_ledger(runtime),
        "disk_free": _check_disk(),
        "thermal": _quote_report(runtime, "thermal-guard.json",
                                 {"normal"}, {"critical"}),
        "backup": _quote_report(runtime, "backup-verify.json",
                                {"verified", "verified_no_offline_attestation"}, set()),
        "tpm": _quote_report(runtime, "tpm-readiness.json", {"ready"}, set()),
        "integrity": _quote_report(runtime, "integrity-guard.json",
                                   {"verified", "recovered"}, {"halted"}),
        "firewall": _check_firewall(runtime),
        "audit_chain": _check_audit(scripts_dir, runtime),
        "update_pending": _check_update_pending(scripts_dir, kit_root, runtime, sync_dir),
    }
    states = {c["state"] for c in checks.values()}
    if "critical" in states:
        state = "critical"
    elif "attention" in states:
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
    ap.add_argument("--sync-dir", default=None, help="Synced Drive folder (update check)")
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
