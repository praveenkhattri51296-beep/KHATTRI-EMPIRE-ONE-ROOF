"""System suite runner — one command for all laptop self-checks.

Runs the kit system layers in a safe order and records a per-module verdict
in ``runtime/system-suite.json`` for ``nightly_status.py`` (Owner review):

    1. integrity_guard — pinned-hash verify + auto-recovery (runs FIRST so
                         every later step runs on proven code)
    2. thermal_guard   — sample load/heat/power, maintain THROTTLE.flag,
                         enforce 128 MB scratch hygiene
    3. tpm_readiness   — read-only TPM presence + TPM 2.0 signals + Ed25519
                         blind-ceremony verify-only probe
    4. backup_verify   — 3-2-1-1-0 legs + temp-sandbox restore rehearsal
                         (needs --sync-dir for the Drive leg, else that leg
                         reports not_configured)
    5. secret_firewall — --self-test proves all 5 detection layers
    6. health_doctor   — whole-kit verdict over everything above
    7. audit seal      — appends a ``system_suite_run`` hash-chain receipt

Every step is optional and every failure is recorded, never fatal: a missing
input or a crashing module yields ``pending``/``error`` with a named reason,
and the suite still runs the remaining steps. Changes nothing live, publishes
nothing, zero network (all steps are offline; the health doctor's updater
dry-run is itself a local read).

Exit code is always 0 when the summary is written (truth lives in ``state``:
``ok`` / ``partial`` / ``pending``); 1 only when the summary itself cannot
be written.

Usage (Owner laptop):
    python -I -B app/scripts/system_suite.py --sync-dir "G:\\My Drive\\00-KHATTRI-LAPTOP-24X7-CORE-V11"
"""
from __future__ import annotations

import json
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
    try:
        if path.is_symlink() or not path.is_file():
            return None, "missing"
        if path.stat().st_size > limit:
            return None, "oversized"
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError):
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
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 126, f"module_launch_failed:{type(exc).__name__}"
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
    return proc.returncode, (tail[-1][:300] if tail else "")


def _step(scripts_dir: Path, runtime: Path, module: str, name: str,
          args: list[str], report_name: str, ok_states: set) -> dict:
    verdict: dict = {"module": module, "state": "pending",
                     "reason": "not_run_yet"}
    code, tail = _run_module(scripts_dir, name, args)
    verdict["exit_code"] = code
    verdict["tail"] = tail
    doc, state = _read_json(runtime / report_name)
    if code not in (0, 2) or state != "ok" or not isinstance(doc, dict):
        verdict["state"] = "error"
        verdict["reason"] = "module_failed_or_report_unreadable"
        return verdict
    inner = str(doc.get("state") or doc.get("readiness") or "unknown")
    verdict["report_state"] = inner
    verdict["state"] = "ok" if inner in ok_states else "partial"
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
                               "backup-verify.json",
                               {"verified", "verified_no_offline_attestation"}),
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
    ap.add_argument("--sync-dir", default=None, help="Synced Drive folder")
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
