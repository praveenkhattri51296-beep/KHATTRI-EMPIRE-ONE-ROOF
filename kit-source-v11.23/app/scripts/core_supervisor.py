#!/usr/bin/env python3
"""Core V1 continuous supervisor: canonical alias, auto-start, sidecars.

This closes the live gap where the updater status froze at ``mode=once``:
a manually applied kit left no continuous watcher, so no heartbeat,
scheduler, manifest or updater proof was refreshed on Drive.  The supervisor
is deliberately small and local-only:

  1. Repair the single canonical Windows root as a directory JUNCTION to the
     legacy installed root (never a second copy).  An empty stale directory is
     removed; a non-empty foreign directory is refused for a human.
  2. Re-register the user-level logon and 5-minute keep-alive tasks.
  3. Run the proven worker sidecar supervisor, which respawns the auto-updater
     in ``--watch`` mode plus mirror/scheduler/nightly when their proofs go
     stale.  STOP, PAUSE.flag, SECURITY-HALT.flag and rollback markers are
     observed and respected: no spawn through an Owner or security halt.
  4. Refresh SYSTEM-MANIFEST.json from the real status files (never invent
     values) and write ``core-supervisor-status.json`` for the Drive mirror.

Zero network calls.  No trading, no CH2, no publishing, no secret reads.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_CORE_SUPERVISOR_V1"

CANONICAL_ROOT = Path(r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1")
LEGACY_ROOT = Path(r"D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11")

STATUS_NAME = "core-supervisor-status.json"
STATE_NAME = "core-supervisor-state.json"
CRASH_NAME = "core-supervisor-crash.log"

LOGON_TASK = "KhattriSovereignCoreV11"
KEEPALIVE_TASK = "KhattriSovereignCoreV11-KeepAlive"
START_SCRIPT = "1-START-LIVE-24X7-CORE-V11.cmd"
KEEPALIVE_SCRIPT = "10-KEEPALIVE.cmd"

WORKER_RELS = (
    "app/scripts/laptop_24x7_worker.py",
    "app/deployment/ch1_ch2_worker/worker.py",
)


def clean_path_arg(raw: object) -> str:
    """Tolerate the cmd.exe backslash-quote artifact."""
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(path: Path, limit: int = 262_144) -> dict | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            return None
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _write_json_atomic(path: Path, payload: dict) -> bool:
    """Write a secret-free receipt atomically. Never raises."""
    try:
        if path.is_symlink():
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp",
                                        dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(payload, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, path)
            return True
        finally:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass
    except OSError:
        return False


def _command_runner(argv: list[str]) -> tuple[bool, str]:
    """Run one local Windows command with a bounded timeout; never shell=True."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, type(exc).__name__


def _default_runner(op: str, payload: object):
    """Delegate sidecar kill/spawn to the proven worker runner."""
    worker = _load_worker(CANONICAL_ROOT)
    return worker._default_sidecar_runner(op, payload)


def _load_worker(kit_root: Path):
    """Import the shipped worker copy from the kit (already SHA-pinned)."""
    kit_root = Path(clean_path_arg(kit_root)).expanduser()
    for rel in WORKER_RELS:
        path = kit_root / rel
        if path.is_symlink() or not path.is_file():
            continue
        spec = importlib.util.spec_from_file_location("_core_supervisor_worker", path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    raise FileNotFoundError("shipped_worker_missing")


def ensure_canonical_alias(canonical: Path | None = None,
                           legacy: Path | None = None, *,
                           runner=None, os_name: str | None = None) -> dict:
    """Make canonical root a junction to the installed kit; never copy files.

    Safe cases: canonical VERSION.json already present; canonical directory
    missing; canonical directory empty (a stale placeholder from a failed
    first start).  A non-empty canonical directory without VERSION.json is a
    human-inspection case and is refused, never overwritten.
    """
    canonical = Path(clean_path_arg(canonical or CANONICAL_ROOT)).expanduser()
    legacy = Path(clean_path_arg(legacy or LEGACY_ROOT)).expanduser()
    runner = runner or _command_runner
    platform = os.name if os_name is None else os_name
    result = {
        "canonical": str(canonical), "legacy": str(legacy),
        "state": "refused", "changed": False,
    }
    try:
        if (canonical / "VERSION.json").is_file():
            result["state"] = "canonical_present"
            return result
        if platform != "nt":
            result["state"] = "skipped_non_windows"
            return result
        if (legacy / "VERSION.json").is_file() is not True:
            result["state"] = "refused_legacy_missing"
            return result
        if canonical.exists() or canonical.is_symlink():
            if not canonical.is_dir():
                result["state"] = "refused_canonical_not_directory"
                return result
            try:
                if any(canonical.iterdir()):
                    result["state"] = "refused_canonical_nonempty"
                    return result
                canonical.rmdir()
            except OSError:
                result["state"] = "refused_canonical_unreadable"
                return result
        canonical.parent.mkdir(parents=True, exist_ok=True)
        ok, detail = runner(["cmd", "/c", "mklink", "/J",
                             str(canonical), str(legacy)])
        if ok and (canonical / "VERSION.json").is_file():
            result.update(state="junction_created", changed=True)
        else:
            result.update(state="refused_junction_failed",
                          detail=str(detail)[:96])
    except OSError as exc:
        result.update(state="refused_io_error", detail=type(exc).__name__)
    return result


def ensure_autostart(runner=None, os_name: str | None = None) -> dict:
    """Re-register the two user-level tasks; report each result honestly."""
    runner = runner or _command_runner
    platform = os.name if os_name is None else os_name
    out: dict = {"state": "skipped_non_windows", "tasks": {}}
    if platform != "nt":
        return out
    specs = (
        (LOGON_TASK, ["/SC", "ONLOGON"],
         CANONICAL_ROOT / START_SCRIPT),
        (KEEPALIVE_TASK, ["/SC", "MINUTE", "/MO", "5"],
         CANONICAL_ROOT / KEEPALIVE_SCRIPT),
    )
    out["state"] = "checked"
    for name, schedule, target in specs:
        if not target.is_file():
            out["tasks"][name] = "missing_target"
            continue
        tr = f'"{target}"'
        argv = (["schtasks", "/Create", "/TN", name, "/TR", tr]
                + list(schedule) + ["/RL", "LIMITED", "/F"])
        try:
            ok, detail = runner(argv)
        except OSError as exc:
            ok, detail = False, type(exc).__name__
        out["tasks"][name] = "registered" if ok else f"failed:{str(detail)[:64]}"
    return out


def halt_reason(kit_root: Path, runtime: Path) -> str | None:
    """Owner/security/rollback halts are observed, never overridden."""
    for path, token in (
        (kit_root / "app" / "STOP", "stop"),
        (kit_root / "app" / "PAUSE.flag", "pause"),
        (runtime / "SECURITY-HALT.flag", "security_halt"),
        (runtime / "ROLLBACK-REQUESTED.flag", "rollback_requested"),
    ):
        try:
            if path.is_symlink() or path.is_file():
                return token
        except OSError:
            continue
    return None


def run_once(kit_root: Path, runtime: Path, *, runner=None,
             sidecar_runner=None, platform: str | None = None,
             now: datetime | None = None) -> dict:
    """One supervisor pass: alias, tasks, sidecars, manifest, receipt."""
    kit_root = Path(clean_path_arg(kit_root)).expanduser()
    runtime = Path(clean_path_arg(runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    now = now or datetime.now(timezone.utc)
    alias = ensure_canonical_alias(runner=runner, os_name=platform)
    autostart = ensure_autostart(runner=runner, os_name=platform)
    if alias.get("state") in ("canonical_present", "junction_created"):
        effective_root = CANONICAL_ROOT
    else:
        effective_root = kit_root

    supervision: dict = {
        "schema": "KHATTRI_SIDECAR_SUPERVISOR_V1",
        "state": "skipped_no_kit", "sidecars": {}, "respawns_total": 0,
    }
    manifest_ok = False
    halted = halt_reason(effective_root, runtime)
    if (effective_root / "VERSION.json").is_file():
        try:
            worker = _load_worker(effective_root)
            sidecar_runner = sidecar_runner or worker._default_sidecar_runner
            supervision = worker.supervise_sidecars(
                runtime / "khattri_v11_ledger.jsonl",
                _runner=sidecar_runner, _platform=platform, _now=now)
        except Exception as exc:  # noqa: BLE001 - never crash the loop
            supervision = {
                "schema": "KHATTRI_SIDECAR_SUPERVISOR_V1",
                "state": "supervisor_error", "sidecars": {},
                "respawns_total": 0, "error_type": type(exc).__name__,
            }
        try:
            manifest_ok = bool(worker._write_system_manifest(effective_root, runtime))
        except Exception:  # noqa: BLE001 - manifest never breaks supervision
            manifest_ok = False

    receipt = {
        "schema": SCHEMA,
        "generated_utc": now.replace(microsecond=0).isoformat(),
        "loop": "watch",
        "canonical_root": str(CANONICAL_ROOT),
        "alias": alias,
        "autostart": autostart,
        "halt": halted,
        "manifest_written": manifest_ok,
        "supervisor_state": supervision.get("state"),
        "sidecars": supervision.get("sidecars", {}),
        "respawns_total": int(supervision.get("respawns_total", 0) or 0),
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "ch2_unlock": False,
        "real_money_access": False,
    }
    _write_json_atomic(runtime / STATUS_NAME, receipt)
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit-root", default=str(CANONICAL_ROOT))
    parser.add_argument("--runtime", default="runtime")
    parser.add_argument("--once", action="store_true",
                        help="One supervisor pass (used by the 5-minute task)")
    parser.add_argument("--watch", action="store_true",
                        help="Continuous loop; default when no mode is given")
    parser.add_argument("--interval", type=int, default=60,
                        help="Seconds between watch passes")
    parser.add_argument("--alias-only", action="store_true",
                        help="Only repair the canonical junction; no sidecars")
    parser.add_argument("--autostart-only", action="store_true",
                        help="Only re-register the user-level Windows tasks")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime

    if args.alias_only:
        alias = ensure_canonical_alias()
        print(f"CORE_SUPERVISOR_ALIAS state={alias.get('state')} "
              f"changed={str(alias.get('changed', False)).lower()}", flush=True)
        return 0 if alias.get("state") in ("canonical_present", "junction_created") else 2

    if args.autostart_only:
        autostart = ensure_autostart()
        summary = ",".join(f"{k}={v}" for k, v in autostart.get("tasks", {}).items())
        print(f"CORE_SUPERVISOR_AUTOSTART state={autostart.get('state')} {summary}", flush=True)
        return 0 if autostart.get("state") != "checked" or all(
            v == "registered" for v in autostart.get("tasks", {}).values()) else 2

    def one_pass() -> dict:
        receipt = run_once(kit_root, runtime)
        print(f"CORE_SUPERVISOR_PASS state={receipt['supervisor_state']} "
              f"alias={receipt['alias'].get('state')} "
              f"respawns={receipt['respawns_total']}", flush=True)
        return receipt

    if not args.watch or args.once:
        one_pass()
        return 0

    print(f"CORE_SUPERVISOR_WATCH_ACTIVE interval={max(15, args.interval)}s", flush=True)
    while True:
        one_pass()
        try:
            time.sleep(max(15, args.interval))
        except KeyboardInterrupt:
            print("CORE_SUPERVISOR_WATCH_STOPPED reason=interrupt", flush=True)
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
