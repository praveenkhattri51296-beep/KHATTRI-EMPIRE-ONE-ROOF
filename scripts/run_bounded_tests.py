#!/usr/bin/env python3
"""Run the reviewed unit suite with a bounded external log and deadline."""
from __future__ import annotations

import argparse
import math
import os
import selectors
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from autopilot.safety import stop_requested

TEST_ARGS = ('-m', 'unittest', 'discover', '-s', 'tests', '-v')
MAX_LOG_BYTES = 2_000_000
MAX_SECONDS = 240
MAX_CLEANUP_SECONDS = 2
STOP_POLL_SECONDS = 0.1


def _cleanup_process(process):
    """Bound reaping and close the pipe even when owned-group signalling fails.

    Failure is reported, never treated as proof that all descendants exited.
    Interrupts from the command path still propagate through its finally block.
    """
    error = None
    try:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            error = 'process cleanup failed'
        try:
            process.wait(timeout=MAX_CLEANUP_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            error = 'process cleanup failed'
    finally:
        if process.stdout:
            try:
                process.stdout.close()
            except OSError:
                error = 'process cleanup failed'
    return error


def _wait_for_exit(process, deadline, stopped):
    """Observe STOP while waiting after EOF, within the original deadline."""
    while True:
        if stopped():
            return 'STOP active'
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return 'timeout'
        try:
            process.wait(timeout=min(remaining, STOP_POLL_SECONDS))
            return None
        except subprocess.TimeoutExpired:
            continue


def run(command, log_path, *, timeout=MAX_SECONDS, max_bytes=MAX_LOG_BYTES, env=None):
    """Create a capped external log; env, when supplied, is caller-reviewed.

    The CLI always uses the shared filtered environment. Existing internal
    callers may provide their own already-filtered child environment.
    """
    process = None
    error = None
    size = 0
    fd = None
    if stop_requested(ROOT)[0]:
        return {'exit_code': None, 'error': 'STOP active', 'output_bytes': 0}
    try:
        if (type(max_bytes) is not int or not 0 < max_bytes <= MAX_LOG_BYTES
                or type(timeout) not in (int, float) or not 0 < timeout <= MAX_SECONDS
                or not math.isfinite(timeout)):
            raise ValueError('invalid resource limit')
        log_path = Path(log_path)
        if not log_path.is_absolute() or log_path.parent.is_symlink():
            raise ValueError('unsafe log path')
        parent = log_path.parent.resolve(strict=True)
        if parent != log_path.parent or parent == ROOT or ROOT in parent.parents:
            raise ValueError('log must be outside checkout without symlinked parents')
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        deadline = time.monotonic() + timeout
        try:
            from scripts.safe_improvement_runner import _task_environment
        except ModuleNotFoundError:
            from safe_improvement_runner import _task_environment
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                   env=_task_environment() if env is None else env, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        with selectors.DefaultSelector() as selector, os.fdopen(fd, 'wb') as log:
            fd = None
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                if stop_requested(ROOT)[0]:
                    error = 'STOP active'; break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    error = 'timeout'; break
                events = selector.select(min(remaining, STOP_POLL_SECONDS))
                if not events:
                    continue
                chunk = os.read(process.stdout.fileno(), min(65536, max_bytes - size + 1))
                if not chunk:
                    selector.unregister(process.stdout); break
                if size + len(chunk) > max_bytes:
                    log.write(chunk[:max_bytes - size]); size = max_bytes
                    error = 'output budget exceeded'; break
                log.write(chunk); size += len(chunk)
            if not error:
                error = _wait_for_exit(process, deadline, lambda: stop_requested(ROOT)[0])
    except (OSError, ValueError):
        error = 'unsafe log path or command unavailable'
    except BaseException:
        # Mark cleanup as abnormal without swallowing interrupts or unexpected
        # faults: terminate the owned process group before the final wait.
        error = 'command interrupted'
        raise
    finally:
        if fd is not None:
            os.close(fd)
        if process is not None:
            # Also clean descendants left by a successful leader.
            cleanup_error = _cleanup_process(process)
            if cleanup_error:
                error = cleanup_error
    if stop_requested(ROOT)[0]:
        error = 'STOP active'
    return {'exit_code': process.returncode if process is not None and not error else None, 'error': error, 'output_bytes': size}


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--log', required=True); args = parser.parse_args()
    temp = os.environ.get('RUNNER_TEMP')
    if not temp or not Path(temp).is_absolute() or Path(args.log) != Path(temp) / 'unit-tests.log':
        print('bounded test runner requires the exact runner-temp log path', file=sys.stderr); return 1
    result = run([sys.executable, *TEST_ARGS], Path(args.log))
    if result['error']:
        print('bounded test runner blocked: ' + result['error'], file=sys.stderr); return 1
    return 0 if result['exit_code'] == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
