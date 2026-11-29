"""Experimental, fixture-only Linux guardian probe; never an autonomous cleaner.

The probe observes only three fixed metadata entries in a dedicated scratch
folder. It does not run the production pipeline, inspect file contents, delete,
publish, access credentials, or contact a provider. No service is installed.
See docs/EXPERIMENTAL-GUARDIAN.md for scope and remaining limitations.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

# The isolated worker uses -I, which omits the script directory from sys.path.
# Only the parent of this exact source file is added; no environment-provided
# Python path or working-directory module is imported.
if __package__:
    from .safety import CycleBlocked, CycleStopped, ensure_not_stopped, exclusive_cycle, stop_requested
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from autopilot.safety import CycleBlocked, CycleStopped, ensure_not_stopped, exclusive_cycle, stop_requested

_FIXTURE_MARKER = ".guardian-fixture-only"
_SCRATCH = "guardian-scratch"
_CANDIDATES = ("__pycache__", "worker.pyc", "worker.pyo")
_NO_KNOWN = "NO_KNOWN_RESIDUE"
_ATTENTION = "ATTENTION_RESIDUE"
_BLOCKED = "BLOCKED"
_STOPPED = "STOPPED"
_ERROR = "WORKER_ERROR"
_TIMEOUT = "TIMED_OUT"
_KILL_FAILED = "TERMINATION_UNCONFIRMED"
_FIXTURE_LIMIT = "FIXTURE_LIMIT_REACHED"
_EXIT_TO_STATUS = {0: _NO_KNOWN, 10: _ATTENTION, 11: _BLOCKED, 12: _STOPPED}
_POLL = 0.1


def _is_fixture_root(root: Path) -> bool:
    """Reject the source checkout and obvious non-fixture roots, not a sandbox proof."""
    try:
        if not root.is_absolute() or root.is_symlink():
            return False
        resolved = root.resolve(strict=True)
        source = Path(__file__).resolve().parents[1]
        if root != resolved or not resolved.is_dir():
            return False
        if resolved == source or resolved in source.parents or source in resolved.parents:
            return False
        try:
            (root / ".git").lstat()
            return False
        except FileNotFoundError:
            return True
    except (OSError, RuntimeError, ValueError):
        return False


def _open_private_directory(name: str, parent_fd: int) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(name, flags, dir_fd=parent_fd)
    try:
        metadata = os.fstat(fd)
        if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or stat.S_IMODE(metadata.st_mode) & 0o022):
            raise CycleBlocked("fixture directory is unsafe")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _worker(root: Path) -> int:
    """Inspect exact fixture metadata under the same lock used by Controller."""
    if (not sys.platform.startswith("linux") or not _is_fixture_root(root)
            or os.open not in os.supports_dir_fd or os.stat not in os.supports_dir_fd
            or os.stat not in os.supports_follow_symlinks
            or not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW")):
        return 11
    root_fd = marker_fd = scratch_fd = -1
    try:
        ensure_not_stopped(root)
        with exclusive_cycle(root):
            ensure_not_stopped(root)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
            root_fd = os.open(root, flags)
            marker_fd = _open_private_directory(_FIXTURE_MARKER, root_fd)
            scratch_fd = _open_private_directory(_SCRATCH, root_fd)
            found = False
            for name in _CANDIDATES:
                ensure_not_stopped(root)
                try:
                    # Only names from the fixed tuple are consulted. Symlinks
                    # count as attention and are never followed or opened.
                    os.stat(name, dir_fd=scratch_fd, follow_symlinks=False)
                    found = True
                except FileNotFoundError:
                    pass
            ensure_not_stopped(root)
            return 10 if found else 0
    except CycleStopped:
        return 12
    except (CycleBlocked, OSError, ValueError):
        return 11
    finally:
        for fd in (scratch_fd, marker_fd, root_fd):
            if fd >= 0:
                os.close(fd)


def _check_seconds(value: float, low: float, high: float, label: str) -> float:
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{label} outside the supported range")
    return float(value)


def _worker_command(root: Path) -> list[str]:
    return [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--internal-worker", str(root)]


def _kill_worker(process: subprocess.Popen) -> bool:
    """Kill the fixed, non-mutating worker group and reap its leader, or fail closed."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        return False
    try:
        process.wait(timeout=2.0)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def probe_once(root: Path, *, timeout_seconds: float = 5.0) -> str:
    """Run the fixed fixture probe with a deadline; never retry a failed worker."""
    timeout = _check_seconds(timeout_seconds, 0.2, 120.0, "timeout")
    if not sys.platform.startswith("linux") or not _is_fixture_root(root):
        return _BLOCKED
    if stop_requested(root)[0]:
        return _STOPPED
    try:
        process = subprocess.Popen(
            _worker_command(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
            cwd="/", env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        )
    except OSError:
        return _ERROR
    deadline = time.monotonic() + timeout
    try:
        while True:
            returncode = process.poll()
            if returncode is not None:
                # STOP may arrive as the worker exits; do not publish a clean
                # observation without checking the shared boundary once more.
                if stop_requested(root)[0]:
                    return _STOPPED
                return _EXIT_TO_STATUS.get(returncode, _ERROR)
            if stop_requested(root)[0]:
                return _STOPPED if _kill_worker(process) else _KILL_FAILED
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return _TIMEOUT if _kill_worker(process) else _KILL_FAILED
            time.sleep(min(_POLL, remaining))
    finally:
        # An interrupted supervisor must not deliberately leave its worker
        # running. An unkillable process is still an explicit limitation.
        if process.poll() is None:
            _kill_worker(process)


def watch_fixture(root: Path, *, interval_seconds: float = 60.0, timeout_seconds: float = 5.0,
                  report: Callable[[str], None] | None = None, max_cycles: int | None = None) -> str:
    """Repeat only safe fixture probes; halt on STOP, timeout or worker failure.

    max_cycles is for bounded tests, not a service-health signal. This loop has
    no persistence, independent watchdog, alerting or crash-restart mechanism.
    """
    interval = _check_seconds(interval_seconds, 0.2, 86400.0, "interval")
    _check_seconds(timeout_seconds, 0.2, 120.0, "timeout")
    if max_cycles is not None and (type(max_cycles) is not int or max_cycles < 1):
        raise ValueError("max_cycles must be a positive integer")
    cycles = 0
    while True:
        status = probe_once(root, timeout_seconds=timeout_seconds)
        if report is not None:
            report(status)
        if status not in {_NO_KNOWN, _ATTENTION}:
            return status
        cycles += 1
        if max_cycles is not None and cycles >= max_cycles:
            return _FIXTURE_LIMIT
        deadline = time.monotonic() + interval
        while True:
            if stop_requested(root)[0]:
                if report is not None:
                    report(_STOPPED)
                return _STOPPED
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(_POLL, remaining))


def _emit(status: str) -> None:
    print(json.dumps({"status": status, "scope": "three fixed scratch metadata entries",
                      "deletion_performed": False, "service_health_verified": False}), flush=True)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 2 and args[0] == "--internal-worker":
        return _worker(Path(args[1]))
    parser = argparse.ArgumentParser(description="Experimental synthetic-fixture guardian; no cleanup or deployment")
    parser.add_argument("--fixture-root", required=True, type=Path)
    parser.add_argument("--fixture-only", required=True, action="store_true",
                        help="acknowledge that real data and production roots are out of scope")
    parser.add_argument("--watch", action="store_true", help="repeat until STOP or a failure")
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument("--timeout", type=float, default=5.0)
    parsed = parser.parse_args(args)
    try:
        if parsed.watch:
            status = watch_fixture(parsed.fixture_root, interval_seconds=parsed.interval,
                                   timeout_seconds=parsed.timeout, report=_emit)
        else:
            status = probe_once(parsed.fixture_root, timeout_seconds=parsed.timeout)
            _emit(status)
    except ValueError:
        _emit(_BLOCKED)
        return 2
    return 0 if status in {_NO_KNOWN, _STOPPED} else (1 if status == _ATTENTION else 2)


if __name__ == "__main__":
    raise SystemExit(main())
