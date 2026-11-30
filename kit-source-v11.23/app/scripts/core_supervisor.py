#!/usr/bin/env python3
"""The existing V1 Windows runner and its only process-tree owner.

Manual Start and both existing tasks enter here. --watch and the explicit
--setup-and-watch installer mode start the
worker and existing five sidecars; --once and --alias-only observe. Updates,
Task Scheduler registration and provider proof are not inferred from a running
process. No detached shell, PID-based termination or alternate install.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

SCHEMA = "KHATTRI_CORE_SUPERVISOR_V1"
CANONICAL_ROOT = Path(r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1")
LEGACY_ROOT = Path(r"D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11")
STATUS_NAME = "core-supervisor-status.json"
LOGON_TASK = "KhattriSovereignCoreV11"
KEEPALIVE_TASK = "KhattriSovereignCoreV11-KeepAlive"
START_SCRIPT = "1-START-LIVE-24X7-CORE-V11.cmd"
KEEPALIVE_SCRIPT = "10-KEEPALIVE.cmd"
WORKER_RELS = ("app/scripts/laptop_24x7_worker.py", "app/deployment/ch1_ch2_worker/worker.py")
RESTART_MARKER = "RESTART-FOR-UPDATE.flag"
PORT = 8090
TICK_SECONDS = 2
WORKER_PROGRESS_TIMEOUT = 600  # Includes a thermal-throttled cycle and startup grace.
SIDECAR_PROGRESS_TIMEOUT = 900  # Don't interrupt a slow but legitimate scheduled tick.
TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _plain(path: Path, kind) -> bool:
    try:
        info = path.lstat()
        return kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
    except OSError:
        return False


def _plain_file(path: Path) -> bool:
    return _plain(path, stat.S_ISREG)


def _load(path: Path, name: str):
    if not _plain_file(path):
        raise OSError(f"{name}_unavailable")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise OSError(f"{name}_unavailable")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_worker(kit: Path):
    """Require both worker payloads from the same build; never fall back.

    This checks local generation consistency, not a release signature or
    independent proof that the pinned release is installed.
    """
    manifest_path = kit / "VERSION.json"
    manifest_bytes = _read_report_bytes(manifest_path)
    manifest = _decode_report(manifest_bytes)
    expected = manifest.get("worker_sha256")
    if (manifest.get("builder") != "tools/build_laptop_kit.py"
            or not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)):
        return None
    sources = []
    for rel in WORKER_RELS:
        path = kit / rel
        raw = _read_report_bytes(path, limit=2 * 1024 * 1024)
        if not raw or hashlib.sha256(raw).hexdigest() != expected:
            return None
        sources.append((path, raw))
    # A later import-by-path would reopen unverified bytes. Recheck observations
    # then compile ONLY the already verified buffer, with the real filename for
    # existing worker-relative contracts. This is consistency, not approval.
    if _read_report_bytes(manifest_path) != manifest_bytes:
        return None
    if any(_read_report_bytes(path, limit=2 * 1024 * 1024) != raw for path, raw in sources):
        return None
    path, raw = sources[0]
    try:
        code = compile(raw, str(path), "exec")
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        # Matching hashes establish generation consistency, not executable
        # Python. Refuse malformed packages before creating/importing a module.
        return None
    spec = importlib.util.spec_from_loader("_supervisor_worker", loader=None, origin=str(path))
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    exec(code, mod.__dict__)
    return mod


def _present(path: Path) -> bool:
    # Broken links, directories and unreadable flags must not bypass a halt.
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def halt_reason(kit: Path, runtime: Path) -> str | None:
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        return "stop_env"
    for name, token in (("STOP", "stop"), ("PAUSE", "pause"), ("PAUSE.flag", "pause"),
                        ("SECURITY-HALT", "security_halt"), ("SECURITY-HALT.flag", "security_halt"),
                        ("ROLLBACK-REQUESTED", "rollback_requested"), ("ROLLBACK-REQUESTED.flag", "rollback_requested"),
                        ("UPDATE-HEALTH-REQUIRED.json", "update_health_unreconciled"),
                        ("CUTOVER-JOURNAL.json", "cutover_recovery_required"),
                        (RESTART_MARKER, "kit_restart_required")):
        for folder in (kit, kit / "app", runtime):
            try:
                if _present(folder / name):
                    return token
            except OSError:
                return "halt_state_unreadable"
    return None


def _receipt(runtime: Path, state: str, jobs: dict, respawns: int, reason=None) -> None:
    """Local, handle-based diagnostics, not a provider or uptime attestation."""
    if not _plain(runtime, stat.S_ISDIR):
        return
    runtime = runtime.absolute()
    target = runtime / STATUS_NAME
    def fingerprint(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    def route_identity():
        result = []
        for parent in (*reversed(runtime.parents), runtime):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise OSError("unsafe receipt route")
            result.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(result)
    def target_identity():
        try:
            info = target.lstat()
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise OSError("unsafe receipt target")
        return fingerprint(info)
    try:
        route = route_identity()
        try:
            original = target_identity()
        except OSError:
            print("V1_STATUS_HOLD reason=status_target_not_plain", flush=True)
            return
        fd, name = tempfile.mkstemp(prefix=".core-supervisor-", suffix=".tmp", dir=runtime)
        scratch, created = Path(name), None
        def owned():
            try:
                info = scratch.lstat()
                return (created is not None and route_identity() == route
                        and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and not getattr(info, "st_file_attributes", 0) & 0x400
                        and os.path.samestat(info, created))
            except OSError:
                return False
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                created = os.fstat(stream.fileno())
                json.dump({
                    "schema": SCHEMA, "generated_utc": _utc(), "loop": "watch",
                    "supervisor_state": state, "reason": reason,
                    "sidecars": {role: {"state": "owned_running", "pid": job.pid}
                                 for role, job in jobs.items() if job.poll() is None},
                    "respawns_total": respawns, "publish_authorized": False,
                    "uploads_performed": 0, "ch2_unlock": False, "real_money_access": False,
                    "trading_finance_access": False, "network_calls": 0,
                }, stream, sort_keys=True, allow_nan=False)
                stream.write("\n");stream.flush();os.fsync(stream.fileno())
                completed = fingerprint(os.fstat(stream.fileno()))
            if not owned() or fingerprint(scratch.lstat()) != completed or target_identity() != original:
                raise OSError("receipt changed before replacement")
            os.replace(scratch, target)
            if route_identity() != route or fingerprint(target.lstat())[:6] != completed[:6]:
                raise OSError("receipt changed after replacement")
        finally:
            if owned():
                scratch.unlink(missing_ok=True)
    except (OSError, ValueError):
        # Status failures never launch processes or weaken an existing halt.
        print("V1_STATUS_HOLD reason=status_write_failed", flush=True)


def _script_argv(kit: Path, rel: str, tail) -> list[str]:
    script = kit / rel
    if not _plain_file(script) or not all(_plain(p, stat.S_ISDIR) for p in script.parents):
        raise OSError("script_route_unconfirmed")
    # Windows venv redirectors introduce an extra launcher PID, not the PID
    # writing heartbeat. Use the already installed CPython interpreter itself.
    exe = sys.executable
    if os.name == "nt":
        exe = getattr(sys, "_base_executable", None) or exe
    return [exe, "-I", "-B", str(script), *tail]


def _worker_argv(kit: Path, runtime: Path, worker_rel: str) -> list[str]:
    tail = ["--root", str(kit / "app"), "--interval", "60", "--summary-only", "--vip-escort",
            "--health-host", "0.0.0.0", "--health-port", str(PORT),
            "--ledger-path", str(runtime / "khattri_v11_ledger.jsonl"),
            "--heartbeat-path", str(runtime / "heartbeat.json"), "--live-dir", str(runtime)]
    # Reuse only this install's existing public attestation bundle. No scan,
    # copied heartbeat, signature migration, or credential access.
    output = kit / "KHATTRI-BLIND-OUTPUT"
    public = output / "SAFE-UPLOAD-TO-DRIVE"
    bundle = (("--owner-pubkey", "owner-pub.pem"), ("--owner-attestation", "owner-attestation.json"),
              ("--owner-signature", "owner-attestation.sig"), ("--blind-manifest-path", "blind-manifest.json"))
    if (_plain(output, stat.S_ISDIR) and _plain(public, stat.S_ISDIR)
            and all(_plain_file(public / name) for _flag, name in bundle)):
        for flag, name in bundle:
            tail.extend((flag, str(public / name)))
        tail.append("--require-owner-signature")
    return _script_argv(kit, worker_rel, tail)


def _unique_report_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous_report_field")
        result[key] = value
    return result


def _read_report_bytes(path: Path, *, limit=262_144) -> bytes:
    """Bounded stable local observation, never a lease for later operations."""
    def fingerprint(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def route_identity():
        result = []
        for parent in reversed(path.parents):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise OSError("report_route_unsafe")
            result.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(result)

    try:
        path = path.absolute()
        route = route_identity()
        named = path.lstat()
        if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                or getattr(named, "st_file_attributes", 0) & 0x400
                or not 0 < named.st_size <= limit):
            return b""
        flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            # Windows path/fd ctime representations can differ. Compare ctime
            # only within each observation domain, not across path and handle.
            if fingerprint(opened)[:6] != fingerprint(named)[:6]:
                return b""
            raw = stream.read(limit + 1)
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(opened):
                return b""
        if (len(raw) != named.st_size or len(raw) > limit
                or fingerprint(path.lstat()) != fingerprint(named) or route_identity() != route):
            return b""
        return raw
    except (OSError, ValueError):
        return b""


def _report_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite_progress_field")
    return number


def _decode_report(raw: bytes) -> dict:
    try:
        if raw:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_report_fields,
                             parse_float=_report_number, parse_constant=_report_number)
            if isinstance(doc, dict):
                return doc
    except (ValueError, UnicodeError, RecursionError):
        pass
    return {}


def _read_report(path: Path) -> dict:
    return _decode_report(_read_report_bytes(path))


def _utc_stamp(raw):
    if not isinstance(raw, str) or len(raw) > 64 or not raw.endswith(("Z", "+00:00")):
        return None
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return stamp if stamp.utcoffset() == timedelta(0) else None
    except (ValueError, OverflowError):
        return None


def _heartbeat(path: Path):
    doc = _read_report(path)
    stamp = _utc_stamp(doc.get("updated_at_utc"))
    if stamp is not None and type(doc.get("pid")) is int and type(doc.get("cycle")) is int and doc["cycle"] > 0:
        return doc["pid"], doc["cycle"], stamp
    return None


def _manifest_id(kit: Path) -> str:
    raw = _read_report_bytes(kit / "VERSION.json")
    if not raw:
        raise OSError("version_unavailable")
    return hashlib.sha256(raw).hexdigest()


def _drop(jobs: dict, role: str) -> None:
    job = jobs[role]
    try:
        job.drain()
    finally:
        job.close()  # KILL_ON_JOB_CLOSE still applies on a drain error.
        del jobs[role]


def _drain_all(jobs: dict) -> None:
    failed = False
    for role in reversed(tuple(jobs)):
        try:
            _drop(jobs, role)
        except OSError:
            failed = True
    if failed:
        raise OSError("owned_tree_cleanup_unconfirmed")


def _run_checked_job(spawn, role, argv, kit, still_allowed, *, timeout, sleep, clock):
    # Argument/preflight reads can observe a STOP after their caller's check.
    # Refuse even an instant job rather than relying only on the polling loop.
    if not still_allowed():
        return 2
    jobs = {role: spawn(role, argv, kit.parent)}
    try:
        deadline = clock() + timeout
        while (code := jobs[role].poll()) is None:
            if not still_allowed() or clock() >= deadline:
                return 2
            sleep(0.25)
        return code if still_allowed() else 2
    finally:
        _drain_all(jobs)


def _watch(kit, runtime, worker, boot, preflight, route_current, *,
           clock=time.monotonic, sleep=time.sleep, status=_receipt) -> int:
    jobs = {}
    delays, due = {}, {}
    respawns = 0
    worker_rel = Path(worker.__file__).resolve().relative_to(kit).as_posix()
    sidecars = worker._active_sidecar_table(kit)
    proof_paths = {role: (runtime / name, field) for role, name, field, *_ in worker._active_supervise_table(kit)}
    proofs = {}
    before = _manifest_id(kit)

    def proof_sample(role):
        path, field = proof_paths[role]
        doc = _read_report(path)
        if role == "KHATTRI-DRIVE-MIRROR" and doc.get("schema") == "KHATTRI_V1_BRIDGE_WATCH_V1":
            field = "watcher_utc"  # Retrying without a handoff is still progress.
        return _utc_stamp(doc.get(field))

    def sidecar_stalled(role, now):
        if role not in proof_paths:
            return False
        stamp = proof_sample(role)
        previous, at = proofs[role]
        # Replayed/backward report times are not forward progress. Otherwise
        # alternating two stale receipts could suppress stall recovery forever.
        if stamp is not None and (previous is None or stamp > previous):
            proofs[role] = stamp, now
            return False
        return now - at >= SIDECAR_PROGRESS_TIMEOUT

    def allowed():
        return route_current() and not halt_reason(kit, runtime)

    def boot_integrity():
        return _run_checked_job(boot.OwnedJob, "integrity", _script_argv(
            kit, "app/scripts/integrity_guard.py", ["--once", "--kit-root", str(kit), "--runtime", str(runtime)]),
            kit, allowed, timeout=180, sleep=sleep, clock=clock)

    def backoff(role, now):
        delay = delays.get(role, 5)
        due[role], delays[role] = now + delay, min(delay * 2, 60)

    worker_ready = False
    progress_at = 0.0
    last = None
    reason = "interrupted"
    hold = previous_status = None
    next_receipt = 0.0
    try:
        if not allowed() or boot_integrity() != 0 or not allowed():
            reason = "integrity_or_halt"
            return 2
        if before != _manifest_id(kit):
            reason = "kit_changed_during_boot"
            return 2
        while True:
            reason = halt_reason(kit, runtime) if route_current() else "install_route_changed"
            if reason:
                return 2
            if before != _manifest_id(kit):
                # No running owner may launch a different on-disk generation.
                reason = "kit_restart_required"
                return 2
            now = clock()
            current = jobs.get("worker")
            if current is not None:
                if current.poll() is not None:
                    _drain_all(jobs)
                    worker_ready = False
                    backoff("worker", now)
                else:
                    sample = _heartbeat(runtime / "heartbeat.json")
                    if (sample and sample[0] == current.pid and sample != last
                            and (not worker_ready or sample[1] > last[1])):
                        last, progress_at = sample, now
                        worker_ready = True
                    if now - progress_at >= WORKER_PROGRESS_TIMEOUT:
                        _drain_all(jobs)
                        worker_ready = False
                        backoff("worker", now)
                    elif worker_ready and now - due.get("worker", now) >= 120:
                        delays.pop("worker", None)
            if not jobs and now >= due.get("worker", 0):
                hold = preflight()
                now = clock()
                if hold:
                    backoff("worker", now)
                elif allowed() and before == _manifest_id(kit):
                    last = _heartbeat(runtime / "heartbeat.json")
                    argv = _worker_argv(kit, runtime, worker_rel)
                    if before != _manifest_id(kit) or not allowed():
                        continue  # Re-enter the normal halt/generation drain path.
                    jobs["worker"] = boot.OwnedJob("worker", argv, kit.parent)
                    progress_at = now
                    due["worker"] = now
            if worker_ready:
                for role, rel, tail in sidecars:
                    if not allowed() or before != _manifest_id(kit):
                        break
                    if role in jobs and (jobs[role].poll() is not None or sidecar_stalled(role, now)):
                        _drop(jobs, role)
                        backoff(role, now)
                    if role not in jobs and now >= due.get(role, 0):
                        args = [a.replace("{kit}", str(kit)).replace("{runtime}", str(runtime)) for a in tail]
                        try:
                            if role in proof_paths:
                                proofs[role] = proof_sample(role), now
                            argv = _script_argv(kit, rel, args)
                            if before != _manifest_id(kit) or not allowed():
                                break
                            jobs[role] = boot.OwnedJob(role, argv, kit.parent)
                        except OSError:
                            # A role that could not enter a Job stays stopped.
                            # Other healthy roles need not be restarted for it.
                            backoff(role, now)
                            print(f"V1_ROLE_HOLD role={role} reason=contained_start_failed", flush=True)
                        else:
                            respawns += int(role in due)
            state = ("running" if worker_ready and len(jobs) == len(sidecars) + 1 else
                     "degraded" if worker_ready else "worker_starting" if jobs else "holding")
            snapshot = state, hold, tuple((role, job.pid) for role, job in sorted(jobs.items()))
            if snapshot != previous_status or now >= next_receipt:
                # Replace obsolete diagnostics on transitions, not by clearing
                # a marker or trusting any saved HOLD/heartbeat at startup.
                status(runtime, state, jobs, respawns, hold)
                previous_status = snapshot
                next_receipt = now + 30
            sleep(TICK_SECONDS)
    except KeyboardInterrupt:
        reason = "interrupted"
        return 0
    except (OSError, ValueError):
        reason = "process_or_route_failure"
        raise
    finally:
        try:
            _drain_all(jobs)
        except OSError:
            if route_current():
                status(runtime, "hold_cleanup_unconfirmed", {}, respawns, "owned_tree_cleanup_unconfirmed")
            raise
        if route_current():
            status(runtime, "stopped", jobs, respawns, reason)
            print(f"V1_OWNER_STOPPED reason={reason}", flush=True)


def _task_xml(target: Path, sid: str, *, keepalive: bool, start: datetime) -> bytes:
    root = ET.Element("Task", {"xmlns": TASK_NS, "version": "1.3"})

    def add(parent, key, value=None, **attrs):
        node = ET.SubElement(parent, key, attrs)
        node.text = value
        return node

    triggers = add(root, "Triggers")
    if keepalive:
        trigger = add(triggers, "TimeTrigger")
        add(trigger, "StartBoundary", start.astimezone(timezone.utc).isoformat(timespec="seconds"))
        add(add(trigger, "Repetition"), "Interval", "PT5M")
    else:
        add(add(triggers, "LogonTrigger"), "UserId", sid)
    principal = add(add(root, "Principals"), "Principal", id="Owner")
    add(principal, "UserId", sid)
    add(principal, "LogonType", "InteractiveToken")
    add(principal, "RunLevel", "LeastPrivilege")
    settings = add(root, "Settings")
    add(settings, "MultipleInstancesPolicy", "IgnoreNew")
    add(settings, "ExecutionTimeLimit", "PT0S")
    add(settings, "Enabled", "true")
    action = add(add(root, "Actions", Context="Owner"), "Exec")
    add(action, "Command", str(target))
    # Keep the existing task anchored to the kit, not Task Scheduler's inherited
    # directory. No shell, extra task or legacy bridge installer is introduced.
    add(action, "WorkingDirectory", str(target.parent))
    return ET.tostring(root, encoding="utf-16", xml_declaration=True)


def ensure_autostart(system: Path) -> bool:
    """Explicit installer only. Use the existing limited logon and 5-minute tasks."""
    result = subprocess.run([str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
                            capture_output=True, text=True, timeout=5, check=True, cwd=system)
    rows = list(csv.reader(result.stdout.splitlines()))
    if len(rows) != 1 or len(rows[0]) != 2 or not re.fullmatch(r"S-1-(?:[0-9]+-)*[0-9]+", rows[0][1]):
        return False
    start = datetime.now(timezone.utc) + timedelta(minutes=1)
    with tempfile.TemporaryDirectory(prefix="v1-autostart-") as temp:
        for name, launcher, keepalive in ((LOGON_TASK, START_SCRIPT, False), (KEEPALIVE_TASK, KEEPALIVE_SCRIPT, True)):
            definition = Path(temp) / "task.xml"
            definition.write_bytes(_task_xml(CANONICAL_ROOT / launcher, rows[0][1], keepalive=keepalive, start=start))
            rc = subprocess.run([str(system / "schtasks.exe"), "/Create", "/TN", name, "/XML", str(definition), "/F"],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=False, cwd=system).returncode
            print(f"V1_TASK_CONFIG name={name} state={'registered' if rc == 0 else 'not_registered'}", flush=True)
            if rc != 0:
                return False
    return True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("watch", "once", "alias-only", "autostart-only", "setup-and-watch", "rollback"):
        modes.add_argument("--" + mode, action="store_true")
    args = parser.parse_args(argv)
    if os.name != "nt":
        print("V1_OWNER_HOLD reason=native_windows_required", flush=True)
        return 2
    if args.rollback:
        # The legacy multi-item rename has no crash-recovery journal. Its
        # Job can die on STOP, timeout, or owner exit between two moves.
        print("V1_ROLLBACK_HOLD reason=crash_safe_stopped_recovery_required", flush=True)
        return 2
    here = Path(__file__).resolve(strict=True)
    try:
        boot = _load(here.with_name("boot_preflight.py"), "_v1_boot")
        with boot.owner_lease() as owned:
            if not owned:
                print("V1_OWNER_ALREADY_RUNNING", flush=True)
                return 0 if args.watch else 2
            mirror = _load(here.with_name("laptop_runtime_mirror.py"), "_v1_route")
            kit = mirror._physical_kit_root(CANONICAL_ROOT)
            if (kit is None or here != kit / "app" / "scripts" / here.name or not _plain_file(kit / "VERSION.json")
                    or not _plain(kit / "app", stat.S_ISDIR) or not _plain(here.parent, stat.S_ISDIR)):
                print("V1_OWNER_HOLD reason=install_route_unconfirmed", flush=True)
                return 2
            runtime = kit / "runtime"

            def route_current():
                return mirror._physical_kit_root(CANONICAL_ROOT) == kit and _plain(runtime, stat.S_ISDIR)

            def allowed():
                return route_current() and not halt_reason(kit, runtime)

            if not (args.watch or args.autostart_only or args.setup_and_watch):
                print("V1_OWNER_STATUS state=owner_not_observed install_route=matches_configuration_only", flush=True)
                return 0
            if boot.prior_job_exists():
                print("V1_OWNER_HOLD reason=prior_job_still_open", flush=True)
                return 2
            if _present(runtime) and not route_current():
                print("V1_OWNER_HOLD reason=runtime_route_unconfirmed", flush=True)
                return 2
            reason = halt_reason(kit, runtime)
            if reason:
                print(f"V1_OWNER_HOLD reason={reason}", flush=True)
                return 2
            worker = _load_worker(kit)
            if (getattr(worker, "WINDOWS_PROCESS_MODEL", None) != boot.PROCESS_MODEL
                    or not all(callable(getattr(worker, attr, None)) for attr in ("_active_sidecar_table", "_active_supervise_table"))):
                print("V1_OWNER_HOLD reason=packaged_worker_unconfirmed", flush=True)
                return 2
            relatives = (*WORKER_RELS, "app/scripts/core_supervisor.py", "app/scripts/integrity_guard.py",
                         *(rel for _role, rel, _tail in worker._active_sidecar_table(kit)))
            candidates = tuple(root / rel for root in (CANONICAL_ROOT, LEGACY_ROOT) for rel in relatives)

            def preflight():
                if not boot.port_available(PORT):
                    return "worker_port_in_use_or_unavailable"
                return boot.legacy_python_conflict(candidates)

            if (refusal := preflight()):
                print(f"V1_OWNER_HOLD reason={refusal}", flush=True)
                return 2
            if args.autostart_only or args.setup_and_watch:
                if not all(_plain_file(kit / name) for name in (START_SCRIPT, KEEPALIVE_SCRIPT)):
                    return 2
                if not ensure_autostart(boot.system_directory()):
                    return 2
                if args.autostart_only:
                    return 0
            runtime.mkdir(exist_ok=True)
            if not allowed():
                return 2
            return _watch(kit, runtime, worker, boot, preflight, route_current)
    except (OSError, ValueError, ImportError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"V1_OWNER_HOLD reason=ownership_or_start_failed error_type={type(exc).__name__}", flush=True)
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
