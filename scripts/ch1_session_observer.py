#!/usr/bin/env python3
"""Session-only observer for the existing read-only CH1 local watcher.

The CLI starts one fixed local watcher and monitors its bounded JSON-line
stream. It does not authenticate the source, monitor cloud providers, send a
notification, repair anything, authorize a cycle, or provide durable hosting.
Both processes share the same host/failure domain. Tests use synthetic workers.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import selectors
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import ch1_continuity as ch1  # noqa: E402

MAX_LINE = ch1.MAX_DOCUMENT_BYTES
READ_BYTES = 4096
POLL_SECONDS = 1.0
TERMINATE_SECONDS = 2.0
_PUBLIC_MESSAGES = frozenset({
    ("STARTING", "WAITING_FOR_LOCAL_PROBE"), ("OBSERVED", "FIRST_LOCAL_MATCH"),
    ("STOPPED", "STOP_REQUESTED"), ("ATTENTION", "OBSERVER_UNAVAILABLE"),
    ("ATTENTION", "HEARTBEAT_MISSED"), ("ATTENTION", "WORKER_EXITED"),
    ("ATTENTION", "WORKER_STREAM_CLOSED"), ("ATTENTION", "TRUNCATED_EVENT"),
    ("ATTENTION", "INVALID_EVENT"),
    ("ATTENTION", "SEQUENCE_ERROR"), ("ATTENTION", "CLOCK_OR_STALE"),
    ("ATTENTION", "CHECK_ATTENTION"), ("ATTENTION", "TERMINATION_UNCONFIRMED"),
})


class StopSignal(Exception):
    """The session supervisor received a local stop signal."""


def _emit(state: str, reason: str) -> None:
    # Fixed codes only; never echo child output, exceptions, filenames or URLs.
    if (state, reason) not in _PUBLIC_MESSAGES:
        state, reason = "ATTENTION", "OBSERVER_UNAVAILABLE"
    print(json.dumps({"schema": 1, "event": "ch1_session_observer",
                      "scope": ch1.SCOPE, "state": state, "reason": reason,
                      "source_authenticated": False, "independent_host": False,
                      "external_alert_delivered": False, "cloud_uptime_verified": False},
                     separators=(",", ":")), flush=True)


def classify_event(raw: bytes, expected_sequence: int, *, max_age_seconds: int = 900,
                   now: datetime | None = None) -> str:
    """Classify one bounded event; never claim authenticity or real uptime."""
    if type(expected_sequence) is not int or expected_sequence < 1:
        return "INVALID_EVENT"
    try:
        doc = ch1._parse_json(raw)
        if type(doc) is dict and doc.get("event") == "ch1_worker_stopped":
            keys = {"schema", "event", "observed_at", "clock", "scope"}
            if (set(doc) != keys or type(doc["schema"]) is not int or doc["schema"] != 1
                    or doc["clock"] != ch1.CLOCK or doc["scope"] != ch1.SCOPE
                    or type(doc["observed_at"]) is not str):
                return "INVALID_EVENT"
            observed = datetime.fromisoformat(doc["observed_at"].replace("Z", "+00:00"))
            return "STOP_REQUESTED" if observed.tzinfo is not None else "INVALID_EVENT"
        result = ch1.assess_heartbeat(raw, max_age_seconds, now)
        if result["state"] == "ATTENTION":
            return "CHECK_ATTENTION"
        if result["state"] in ("STALE", "FUTURE"):
            return "CLOCK_OR_STALE"
        if result["state"] != "FRESH_LOCAL_MATCH":
            return "INVALID_EVENT"
        if doc["sequence"] != expected_sequence:
            return "SEQUENCE_ERROR"
        return "MATCH"
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError, RecursionError):
        return "INVALID_EVENT"


def _read_worker(process: subprocess.Popen[bytes], root: Path, max_silence: float,
                 max_age_seconds: int, emit: Callable[[str, str], None]) -> tuple[str, int]:
    """Observe received lines and monotonic silence, returning fixed result codes."""
    if process.stdout is None:
        return "OBSERVER_UNAVAILABLE", 1
    fd = process.stdout.fileno()
    os.set_blocking(fd, False)
    pending = bytearray()
    expected_sequence = 1
    deadline = time.monotonic() + max_silence
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        while True:
            if ch1.stop_requested(root)[0]:
                return "STOP_REQUESTED", 2
            # An inherited pipe could stay open or even carry output after the
            # direct worker has exited. Never accept it as a live heartbeat.
            if process.poll() is not None:
                return "WORKER_EXITED", 1
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "HEARTBEAT_MISSED", 1
            ready = selector.select(min(remaining, POLL_SECONDS))
            if not ready:
                continue
            try:
                chunk = os.read(fd, READ_BYTES)
            except BlockingIOError:
                continue
            if not chunk:
                # EOF establishes a closed stream, not necessarily process exit.
                return ("TRUNCATED_EVENT" if pending else "WORKER_STREAM_CLOSED"), 1
            pending.extend(chunk)
            while b"\n" in pending:
                raw, _, rest = pending.partition(b"\n")
                pending = bytearray(rest)
                if len(raw) > MAX_LINE:
                    return "INVALID_EVENT", 1
                if process.poll() is not None:
                    return "WORKER_EXITED", 1
                result = classify_event(bytes(raw), expected_sequence, max_age_seconds=max_age_seconds)
                if result == "STOP_REQUESTED":
                    return result, 2
                if result != "MATCH":
                    return result, 1
                if expected_sequence == 1:
                    # One startup confirmation; healthy later cycles are silent.
                    emit("OBSERVED", "FIRST_LOCAL_MATCH")
                expected_sequence += 1
                deadline = time.monotonic() + max_silence
            if len(pending) > MAX_LINE:
                return "INVALID_EVENT", 1


def _stop_child(process: subprocess.Popen[bytes]) -> bool:
    """Bound termination of our direct child; descendant termination is unproven."""
    try:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=TERMINATE_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=TERMINATE_SECONDS)
        else:
            process.wait(timeout=TERMINATE_SECONDS)
        return True
    except (OSError, subprocess.SubprocessError):
        return process.poll() is not None


def _minimal_env() -> dict[str, str]:
    env = {"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        env["CONTROL_PLANE_STOP"] = "1"
    return env


def supervise(command: Sequence[str], *, root: Path, max_silence: float,
              max_age_seconds: int, emit: Callable[[str, str], None] = _emit) -> int:
    """Supervise a controlled child; the public CLI fixes the command itself.

    The caller must only provide a disposable fixture command or the fixed CH1
    read-only watcher. This is not a process sandbox, external alert service,
    authenticated heartbeat or production deployment.
    """
    if (not sys.platform.startswith("linux") or isinstance(max_silence, bool)
            or not isinstance(max_silence, (int, float)) or not math.isfinite(max_silence)
            or max_silence <= 0 or type(max_age_seconds) is not int
            or not 1 <= max_age_seconds <= 86_400):
        emit("ATTENTION", "OBSERVER_UNAVAILABLE")
        return 1
    if ch1.stop_requested(root)[0]:
        emit("STOPPED", "STOP_REQUESTED")
        return 2
    process = None
    result, code = "OBSERVER_UNAVAILABLE", 1
    try:
        # No shell or inherited credentials. Both child and observer remain in
        # the same session/process group for tool STOP.
        process = subprocess.Popen(command, cwd=root, env=_minimal_env(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   bufsize=0, close_fds=True)
        emit("STARTING", "WAITING_FOR_LOCAL_PROBE")
        result, code = _read_worker(process, root, max_silence, max_age_seconds, emit)
    except (KeyboardInterrupt, StopSignal):
        result, code = "STOP_REQUESTED", 2
    except (OSError, ValueError, subprocess.SubprocessError):
        result, code = "OBSERVER_UNAVAILABLE", 1
    finally:
        confirmed = True
        if process is not None:
            confirmed = _stop_child(process)
            if process.stdout is not None:
                process.stdout.close()
    if not confirmed:
        emit("ATTENTION", "TERMINATION_UNCONFIRMED")
        return 1
    emit("STOPPED" if code == 2 else "ATTENTION", result)
    return code


def _bounded_int(minimum: int, maximum: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("must be an integer") from None
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"must be between {minimum} and {maximum}")
        return number
    return parse


def _sigterm(_number: int, _frame: object) -> None:
    raise StopSignal()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Session-only CH1 local observer; no cloud or notification service")
    parser.add_argument("--media-dir", type=Path, required=True)
    parser.add_argument("--interval", type=_bounded_int(30, 86_400), default=300)
    parser.add_argument("--max-silence", type=_bounded_int(60, 86_400), default=900)
    parser.add_argument("--max-event-age", type=_bounded_int(1, 86_400), default=900)
    args = parser.parse_args(argv)
    if args.max_silence <= args.interval:
        parser.error("max-silence must be greater than the interval")
    command = [sys.executable, "-B", str(ROOT / "scripts/ch1_continuity.py"), "watch",
               "--media-dir", str(args.media_dir), "--interval", str(args.interval), "--cycles", "0"]
    previous = signal.signal(signal.SIGTERM, _sigterm)
    try:
        return supervise(command, root=ROOT, max_silence=args.max_silence,
                         max_age_seconds=args.max_event_age)
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
