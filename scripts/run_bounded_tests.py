#!/usr/bin/env python3
"""Run the reviewed unit suite with a bounded external log and deadline."""
from __future__ import annotations

import argparse
import os
import selectors
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_ARGS = ('-m', 'unittest', 'discover', '-s', 'tests', '-v')
MAX_LOG_BYTES = 2_000_000
MAX_SECONDS = 240


def run(command, log_path, *, timeout=MAX_SECONDS, max_bytes=MAX_LOG_BYTES):
    """Create a new log outside the checkout; do not overwrite any existing path."""
    process = None
    error = None
    size = 0
    fd = None
    try:
        if type(max_bytes) is not int or max_bytes <= 0 or timeout <= 0:
            raise ValueError('invalid resource limit')
        log_path = Path(log_path)
        if not log_path.is_absolute() or log_path.parent.is_symlink():
            raise ValueError('unsafe log path')
        parent = log_path.parent.resolve(strict=True)
        if parent != log_path.parent or parent == ROOT or ROOT in parent.parents:
            raise ValueError('log must be outside checkout without symlinked parents')
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        deadline = time.monotonic() + timeout
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        with selectors.DefaultSelector() as selector, os.fdopen(fd, 'wb') as log:
            fd = None
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    error = 'timeout'; break
                events = selector.select(remaining)
                if not events:
                    error = 'timeout'; break
                chunk = os.read(process.stdout.fileno(), min(65536, max_bytes - size + 1))
                if not chunk:
                    selector.unregister(process.stdout); break
                if size + len(chunk) > max_bytes:
                    log.write(chunk[:max_bytes - size]); size = max_bytes
                    error = 'output budget exceeded'; break
                log.write(chunk); size += len(chunk)
            if not error:
                try:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    error = 'timeout'
    except (OSError, ValueError):
        error = 'unsafe log path or command unavailable'
    finally:
        if fd is not None:
            os.close(fd)
        if process is not None:
            if error:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            process.wait()
            if process.stdout:
                process.stdout.close()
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
