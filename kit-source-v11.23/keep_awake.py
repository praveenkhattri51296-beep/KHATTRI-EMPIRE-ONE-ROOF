#!/usr/bin/env python3
"""Khattri Keep-Awake v11.4 — stop Windows sleeping while plugged in.

Uses SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) so the machine
stays awake for the worker, the heartbeat and the bridge agent.

This does NOT "wake" a sleeping laptop. No software can do that from inside a
suspended process. It PREVENTS sleep while the process runs; run it before the
worker so the worker is never suspended.

Deliberately excludes ES_DISPLAY_REQUIRED: the screen may still turn off. Only the
system is held awake, which is the smaller claim and the honest one.

On a non-Windows host it prints why it did nothing and exits 0, so the kit stays
testable everywhere.
"""
from __future__ import annotations
import json
from pathlib import Path
import os, sys, time
from datetime import datetime, timezone

VERSION = "11.4"
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
FLAGS = ES_CONTINUOUS | ES_SYSTEM_REQUIRED


def _set_state(flags: int) -> int:
    import ctypes
    return ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags))


def _battery_note() -> str:
    """Best-effort AC-power check. Never blocks, never raises."""
    try:
        import ctypes
        class _PS(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                        ("BatteryLifePercent", ctypes.c_byte), ("Reserved1", ctypes.c_byte),
                        ("BatteryLifeTime", ctypes.c_uint), ("BatteryFullLifeTime", ctypes.c_uint)]
        st = _PS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)) :
            if st.ACLineStatus == 1:
                return "ac_power:plugged_in"
            if st.ACLineStatus == 0:
                return "ac_power:ON_BATTERY"
    except Exception:
        pass
    return "ac_power:unknown"


def main(argv: list[str]) -> int:
    interval = 60
    for i, a in enumerate(argv):
        if a == "--interval":
            try:
                interval = max(10, int(argv[i + 1]))
            except (IndexError, TypeError, ValueError):
                print("KEEP_AWAKE_FAILED reason=invalid_interval")
                return 2
    once = "--once" in argv

    if os.name != "nt":
        print(f"KEEP_AWAKE_SKIPPED platform={os.name} reason=windows_only_api")
        print("  SetThreadExecutionState exists only on Windows. Nothing to hold here.")
        return 0

    from runpy import run_path

    try:
        allowed = run_path(str(Path(__file__).resolve().parent / "app/scripts/boot_preflight.py"))["in_owned_job"]("KHATTRI-KEEP-AWAKE")
    except (OSError, KeyError, RuntimeError, SyntaxError):
        allowed = False
    if not allowed:
        return 2

    try:
        if _set_state(FLAGS) == 0:
            print("KEEP_AWAKE_FAILED reason=SetThreadExecutionState_returned_0")
            return 1
    except Exception as exc:
        print(f"KEEP_AWAKE_FAILED reason={type(exc).__name__}")
        return 1

    power = _battery_note()
    print(f"KEEP_AWAKE_ACTIVE flags=ES_CONTINUOUS|ES_SYSTEM_REQUIRED {power}")
    print("  Screen may still turn off. The system is held awake.")
    print("  This cannot wake a laptop that already slept; it prevents sleeping.")
    if once:
        if _set_state(ES_CONTINUOUS) == 0:  # release
            print("KEEP_AWAKE_FAILED reason=release_returned_0")
            return 1
        print("KEEP_AWAKE_RELEASED reason=once")
        return 0

    try:
        while True:
            # Windows drops the request if the thread ends, so refresh softly.
            time.sleep(interval)
            if _set_state(FLAGS) == 0:
                print("KEEP_AWAKE_FAILED reason=refresh_returned_0")
                return 1
    except KeyboardInterrupt:
        pass
    finally:
        try:
            _set_state(ES_CONTINUOUS)
        except Exception:
            pass
    print("KEEP_AWAKE_RELEASED reason=stop")
    return 0




CRASH_LOG_NAME = "keep-awake-crash.log"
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
        print(f"KEEP_AWAKE_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main(argv=sys.argv[1:]))
