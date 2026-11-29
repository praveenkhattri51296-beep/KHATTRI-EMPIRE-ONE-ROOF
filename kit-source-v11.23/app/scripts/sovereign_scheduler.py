#!/usr/bin/env python3
"""Sovereign scheduler: one sidecar that runs the periodic guard jobs.

Every --tick seconds it runs each due job in-process (importlib, no spawn):

  integrity  integrity_guard.py --once      (default every 900s)
  thermal    thermal_guard.py               (default every 300s)
  suite      system_suite.py                (default every 3600s)
  backup     backup_verify.py               (default every 21600s)
  stage1     stage1_suite.py                (default every 3600s)
  e4d        e4d_probe.py                   (default every 3600s)
  storage    storage_pool.py                (default every 86400s)

Truth rules this module will not break:

* It never invents a result. A job that fails, crashes, or cannot load is
  recorded with its real rc / error type, never as ok.
* An integrity halt (rc 2) is reported as ``halted_waiting_for_human`` and
  the scheduler keeps reporting; it never clears a halt and never stops
  the other jobs over it.
* No network, no Drive API, no upload. It writes local report files only
  (each job writes its own) plus ``runtime/scheduler-status.json``. It doesn't
  auto-discover a sync path for jobs; backup and health use the existing bound
  V1 feed check when they run.
* It never dies silently: a failed tick is retried next tick, and any
  escaping death leaves ``runtime/scheduler-crash.log`` (one line, no
  traceback, no secrets).

Usage:
    python -I -B app/scripts/sovereign_scheduler.py --watch --kit-root . --runtime runtime
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_SCHEDULER_STATUS_V1"
REPORT_NAME = "scheduler-status.json"
CRASH_LOG_NAME = "scheduler-crash.log"
CRASH_SCHEMA = "KHATTRI_SIDECAR_CRASH_V1"


def clean_path_arg(raw: object) -> str:
    """Tolerate the Windows cmd backslash-quote artifact."""
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _load_job_module(scripts_dir: Path, filename: str):
    path = scripts_dir / filename
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"job module missing: {filename}")
    spec = importlib.util.spec_from_file_location(f"_sched_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"job module unloadable: {filename}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not callable(getattr(mod, "main", None)):
        raise ImportError(f"job module has no main(): {filename}")
    return mod


def _run_job(mod, argv: list[str]) -> tuple[int, str | None]:
    """Run one job main in-process. Returns (rc, error_type_or_None)."""
    try:
        rc = mod.main(argv)
    except KeyboardInterrupt:
        raise
    except SystemExit as exc:
        code = exc.code
        rc = code if type(code) is int else 1
        return rc, "SystemExit"
    except BaseException as exc:  # noqa: BLE001 - one job must not kill the tick
        return 1, type(exc).__name__
    # Job entry points use integer exit codes, not truth-value predicates.
    # In particular False must not be mistaken for successful integer zero.
    if type(rc) is not int:
        return 1, f"bad_return:{type(rc).__name__}"
    return rc, None


def _write_json_atomic(path: Path, payload: dict) -> None:
    # Never reopen a predictable leftover path: it may be linked to unrelated
    # data. Same-directory exclusive staging retains atomic replacement.
    raw = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + "-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _tick(jobs: dict, state: dict, *, kit_root: Path, runtime_dir: Path, scripts_dir: Path) -> list[str]:
    """Run every due job. Returns note lines. Never raises on job failure."""
    notes: list[str] = []
    # Schedule by elapsed time, not UTC wall time: clock steps must not freeze
    # prep or make the scheduler backfill. Receipts still use explicit UTC.
    base = ["--kit-root", str(kit_root), "--runtime", str(runtime_dir)]
    argv_for = {
        "integrity": ["--once", *base],
        "thermal": [*base],
        "suite": [*base],
        "backup": [*base],
        "stage1": [*base],
        "e4d": [*base],
        "storage": [*base],
    }
    for name, job in jobs.items():
        st = state[name]
        # Earlier jobs may be slow; evaluate this job at its actual turn.
        now = time.monotonic()
        if now < st["next_due"]:
            continue
        st["runs"] += 1
        st["last_run_utc"] = _utcnow()
        st["last_completed_utc"] = None
        try:
            mod = job.get("module")
            if mod is None:
                mod = _load_job_module(scripts_dir, job["file"])
                job["module"] = mod
            rc, err = _run_job(mod, argv_for[name])
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - load failure is a recorded fact
            rc, err = 1, type(exc).__name__
            job["module"] = None  # retry the load next time it is due
        # Fixed delay after completion, including failure: never immediately
        # retry a job whose duration exceeded its interval or backfill misses.
        st["next_due"] = time.monotonic() + job["every"]
        st["last_completed_utc"] = _utcnow()
        st["last_rc"] = rc
        st["last_error"] = err
        st["halted"] = bool(name == "integrity" and rc == 2)
        if err is None and rc == 0:
            notes.append(f"SCHEDULER_JOB_OK name={name} rc=0")
        else:
            notes.append(f"SCHEDULER_JOB_FAILED name={name} rc={rc} err={err or 'none'}"
                         + (" halted_waiting_for_human" if st["halted"] else ""))
    return notes


def _build_status(tick_count: int, jobs: dict, state: dict, kit_root: Path) -> dict:
    try:
        manifest = json.loads((kit_root / "VERSION.json").read_text(encoding="utf-8"))
        kit_version = str(manifest.get("version", "?"))
    except (OSError, ValueError):
        kit_version = "?"
    job_state = {}
    for name, job in jobs.items():
        st = state[name]
        job_state[name] = {
            "every_s": job["every"],
            "runs": st["runs"],
            "last_run_utc": st["last_run_utc"],
            "last_completed_utc": st.get("last_completed_utc"),
            "last_rc": st["last_rc"],
            "last_error": st["last_error"],
            "halted": st["halted"],
        }
    return {
        "schema": SCHEMA,
        "tick_utc": _utcnow(),
        "tick_count": tick_count,
        "kit_version": kit_version,
        "jobs": job_state,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    }


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Run the periodic sovereign guard jobs.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None, help="Status path (default <runtime>/scheduler-status.json)")
    ap.add_argument("--tick", type=int, default=60, help="Seconds between ticks in --watch mode")
    ap.add_argument("--every-integrity", type=int, default=900, help="Seconds between integrity passes")
    ap.add_argument("--every-thermal", type=int, default=300, help="Seconds between thermal samples")
    ap.add_argument("--every-suite", type=int, default=3600, help="Seconds between suite runs")
    ap.add_argument("--every-backup", type=int, default=21600, help="Seconds between backup checks")
    ap.add_argument("--every-stage1", type=int, default=3600, help="Seconds between Stage-1 suite runs")
    ap.add_argument("--every-e4d", type=int, default=3600, help="Seconds between E4(d) hook probes")
    ap.add_argument("--every-storage", type=int, default=86400, help="Seconds between storage pool passes")
    ap.add_argument("--once", action="store_true", help="Run every job once now and exit")
    ap.add_argument("--watch", action="store_true", help="Tick forever")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if os.name == "nt":
        from runpy import run_path

        try:
            allowed = run_path(str(Path(__file__).resolve().with_name("boot_preflight.py")))["in_owned_job"]("KHATTRI-SCHEDULER")
        except (OSError, KeyError, RuntimeError, SyntaxError):
            allowed = False
        if not allowed:
            return 2
    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime_dir = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime_dir.is_absolute():
        runtime_dir = kit_root / runtime_dir
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out
           else runtime_dir / REPORT_NAME)
    scripts_dir = kit_root / "app" / "scripts"
    jobs = {
        "integrity": {"file": "integrity_guard.py", "every": max(60, args.every_integrity),
                      "module": None},
        "thermal": {"file": "thermal_guard.py", "every": max(60, args.every_thermal),
                    "module": None},
        "suite": {"file": "system_suite.py", "every": max(60, args.every_suite), "module": None},
        "backup": {"file": "backup_verify.py", "every": max(60, args.every_backup), "module": None},
        "stage1": {"file": "stage1_suite.py", "every": max(60, args.every_stage1), "module": None},
        "e4d": {"file": "e4d_probe.py", "every": max(60, args.every_e4d), "module": None},
        "storage": {"file": "storage_pool.py", "every": max(60, args.every_storage), "module": None},
    }
    state = {name: {"runs": 0, "last_run_utc": None, "last_rc": None,
                    "last_error": None, "halted": False, "next_due": 0.0}
             for name in jobs}

    def one_tick(tick_count: int) -> bool:
        tick_ok = True
        try:
            notes = _tick(jobs, state, kit_root=kit_root, runtime_dir=runtime_dir, scripts_dir=scripts_dir)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - a tick must not kill the scheduler
            notes = [f"SCHEDULER_TICK_FAILED err={type(exc).__name__}"]
            tick_ok = False
        for line in notes:
            print(line, flush=True)
        try:
            runtime_dir.mkdir(parents=True, exist_ok=True)
            _write_json_atomic(out, _build_status(tick_count, jobs, state, kit_root))
            # The PWA and external agents consume this secret-free identity and
            # health snapshot; write atomically on every scheduler tick.
            manifest_mod = _load_job_module(scripts_dir, "system_manifest.py")
            manifest_mod.write_manifest(kit_root, runtime_dir)
        except Exception as exc:
            # Reporting/import faults must not kill unattended retries. Preserve
            # KeyboardInterrupt/SystemExit, and emit only the exception type.
            print(f"SCHEDULER_STATUS_WRITE_FAILED err={type(exc).__name__}", flush=True)
            return False
        return tick_ok

    if not args.watch or args.once:
        return 0 if one_tick(1) else 1

    print(f"SCHEDULER_WATCH_ACTIVE tick={max(30, args.tick)}s", flush=True)
    tick_count = 0
    while True:
        tick_count += 1
        try:
            one_tick(tick_count)
        except KeyboardInterrupt:
            print("SCHEDULER_WATCH_STOPPED reason=interrupt", flush=True)
            return 0
        try:
            time.sleep(max(30, args.tick))
        except KeyboardInterrupt:
            print("SCHEDULER_WATCH_STOPPED reason=interrupt", flush=True)
            return 0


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
        print(f"SCHEDULER_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1


if __name__ == "__main__":
    raise SystemExit(_guarded_main())
