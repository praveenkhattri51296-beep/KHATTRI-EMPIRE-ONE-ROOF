"""System suite runner — one command for all laptop self-checks.

Runs the kit system layers in a safe order and records a per-module verdict
in ``runtime/system-suite.json`` for ``nightly_status.py`` (Owner review):

    1. integrity_guard — pinned-hash check; records drift and requests
                         stopped recovery, never restores code here
    2. thermal_guard   — sample load/heat/power, maintain THROTTLE.flag,
                         enforce 128 MB scratch hygiene
    3. tpm_readiness   — read-only TPM presence + TPM 2.0 signals + Ed25519
                         blind-ceremony verify-only probe
    4. backup_verify   — local backup consistency and bound V1 feed checks;
                         no restore, backup code execution or fallback
    5. secret_firewall — --self-test proves all 5 detection layers
    6. health_doctor   — whole-kit verdict over everything above
    7. audit seal      — appends a ``system_suite_run`` hash-chain receipt

Every step is optional and every failure is recorded, never fatal: a missing
input or a crashing module yields ``pending``/``error`` with a named reason,
and the suite still runs the remaining steps. Changes nothing live, publishes
nothing, zero network. Backup and health share the bound local release check;
an explicit sync path cannot replace the saved binding.

Exit code is always 0 when the summary is written (truth lives in ``state``:
``ok`` / ``partial`` / ``pending``); 1 only when the summary itself cannot
be written.

Usage (Owner laptop):
    python -I -B app/scripts/system_suite.py  (bound local V1 feed, if available)
"""
from __future__ import annotations

import json
import math
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_SYSTEM_SUITE_V1"
REPORT_NAME = "system-suite.json"


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _read_json(path: Path, limit: int = 1024 * 1024) -> tuple[object, str]:
    # Keep this standalone kit reader local; no new loader/import authority.
    if type(limit) is not int or not 0 < limit <= 1024 * 1024:
        return None, "unreadable"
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
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_float=finite, parse_constant=reject_constant), "ok"
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, RecursionError):
        return None, "unreadable"


def _run_module(scripts_dir: Path, name: str, args: list[str],
                timeout: int = 300) -> tuple[int, str]:
    import subprocess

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
    # Exit codes plus refreshed structured reports determine the verdict.
    # Keep the diagnostic field without buffering arbitrary/private child logs.
    return proc.returncode, "output withheld"


def _report_stamp(path: Path) -> tuple | None:
    """Local change observation only, not producer authentication."""
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            return None
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    except OSError:
        return None


def _step(scripts_dir: Path, runtime: Path, module: str, name: str,
          args: list[str], report_name: str, ok_states: set) -> dict:
    verdict: dict = {"module": module, "state": "pending",
                     "reason": "not_run_yet"}
    report_path = runtime / report_name
    before = _report_stamp(report_path)
    code, tail = _run_module(scripts_dir, name, args)
    verdict["exit_code"] = code
    verdict["tail"] = tail
    refreshed = _report_stamp(report_path)
    doc, state = _read_json(report_path)
    if refreshed is None or refreshed == before or _report_stamp(report_path) != refreshed:
        verdict["state"] = "error"
        verdict["reason"] = "module_report_not_refreshed"
        return verdict
    if code not in (0, 2) or state != "ok" or not isinstance(doc, dict):
        verdict["state"] = "error"
        verdict["reason"] = "module_failed_or_report_unreadable"
        return verdict
    inner = str(doc.get("state") or doc.get("readiness") or "unknown")
    verdict["report_state"] = inner
    # Exit 2 means attention or a refused role, never a successful check.
    # A leftover green report cannot override that child outcome.
    verdict["state"] = "ok" if code == 0 and inner in ok_states else "partial"
    verdict.pop("reason", None)
    return verdict


def build_summary(kit_root: Path, runtime: Path, sync_dir: Path | None) -> dict:
    scripts_dir = kit_root / "app" / "scripts"
    rt = ["--kit-root", str(kit_root), "--runtime", str(runtime)]
    sync_args = ["--sync-dir", str(sync_dir)] if sync_dir else []
    modules = {
        "integrity_guard": _step(scripts_dir, runtime, "integrity_guard",
                                 "integrity_guard.py", [*rt, "--once"],
                                 "integrity-guard.json", {"verified", "recovered"}),
        "thermal_guard": _step(scripts_dir, runtime, "thermal_guard",
                               "thermal_guard.py", [*rt, "--once"],
                               "thermal-guard.json", {"normal"}),
        "tpm_readiness": _step(scripts_dir, runtime, "tpm_readiness",
                               "tpm_readiness.py", rt,
                               "tpm-readiness.json", {"ready", "not_observed"}),
        "backup_verify": _step(scripts_dir, runtime, "backup_verify",
                               "backup_verify.py", [*rt, *sync_args],
                               "backup-verify.json", {"local_checks_passed"}),
        "secret_firewall": _step(scripts_dir, runtime, "secret_firewall",
                                 "secret_firewall.py", [*rt, "--self-test"],
                                 "secret-firewall.json", {"blocking"}),
        "health_doctor": _step(scripts_dir, runtime, "health_doctor",
                               "health_doctor.py", [*rt, *sync_args],
                               "health.json", {"healthy"}),
    }
    # Seal the run in the audit chain (best effort; recorded either way).
    code, tail = _run_module(
        scripts_dir, "audit_receipts.py",
        ["--kit-root", str(kit_root), "--runtime", str(runtime),
         "--append", "system_suite_run",
         "--detail", ",".join(f"{k}={v['state']}" for k, v in modules.items())[:200]])
    modules["audit_seal"] = {"module": "audit_receipts", "exit_code": code,
                             "tail": tail,
                             "state": "ok" if code == 0 else "error"}
    states = {m["state"] for m in modules.values()}
    if states <= {"ok"}:
        state = "ok"
    elif "ok" in states or "partial" in states:
        state = "partial"
    else:
        state = "pending"
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": state,
        "modules": modules,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Run all kit system checks and summarize.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--sync-dir", default=None, help="Optional exact match against the already-bound V1 core feed")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/system-suite.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)
    sync_text = clean_path_arg(args.sync_dir)
    sync_dir = Path(sync_text).expanduser() if sync_text else None

    summary = build_summary(kit_root, runtime, sync_dir)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"SYSTEM_SUITE_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    states = ", ".join(f"{k}={v['state']}" for k, v in summary["modules"].items())
    print(f"SYSTEM_SUITE_OK state={summary['state']} {states} network_calls=0 path={_diag_path(out)}",
          flush=True)
    return 0




CRASH_LOG_NAME = "system-suite-crash.log"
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
        print(f"SYSTEM_SUITE_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
