"""Kit v11.21+ boot preflight: smart :8090 ownership check for 1-START.

Replaces the old batch double-launch guard (which just exited with
"Already LIVE" whenever :8090 was held, forcing manual Task Manager kills
whenever an older-version or stale worker owned the port).

Decision table (this kit's own runtime/heartbeat.json + live VERSION.json
vs the :8090 listener PID):

* port free ........................................... PROCEED (exit 0)
* holder PID == heartbeat pid, heartbeat fresh (<=15 min),
  epoch version == live version ........................ ALREADY_LIVE (exit 2,
  1-START refuses exactly like the old guard)
* holder PID == heartbeat pid AND (stale heartbeat OR
  readable version mismatch) .......................... REPLACE (exit 0 after
  the old worker + its 5 sidecar consoles are terminated and :8090 is free)
* holder PID unknown / multi-PID / heartbeat missing /
  non-python image / version unverifiable-but-fresh /
  owner halt flags present ............................ REFUSE (exit 3,
  fail-closed: nothing is ever killed)

Kill protocol (same-kit only, PID + python-image proven): graceful
``taskkill /PID`` first, forced ``taskkill /F /PID`` if the port is still
held, then the 5 sidecar consoles by window title (worker first: a live
v11.19+ supervisor would otherwise respawn sidecars mid-kill), then a final
port-free postcondition check. Ground truth is always the port state, never
a kill return code. A last-second owner change (netstat PID moved) aborts
the kill. Only STOP-free, halt-free loops are ever touched.

Exit codes: 0 proceed (fresh launch or successful replace), 1 internal
failure (loud, 1-START refuses), 2 already-live same version (1-START
refuses like the old guard), 3 refused fail-closed (1-START refuses).

Offline only: netstat/taskkill/tasklist are local process calls. No
network, no registry, no Drive, no trading surface of any kind.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_BOOT_PREFLIGHT_V1"
HEARTBEAT_NAME = "heartbeat.json"
VERSION_NAME = "VERSION.json"
STALE_AFTER_SECONDS = 900
REPLACE_TIMEOUT_SECONDS = 60
WORKER_GRACE_SECONDS = 15
MAX_JSON_BYTES = 65536
# Exact SIDECAR_TABLE window titles, worker-first kill order inherited from
# the epoch table (pinned order-sensitive by tests: zero drift).
SIDECAR_TITLES = (
    "KHATTRI-KEEP-AWAKE",
    "KHATTRI-DRIVE-MIRROR",
    "KHATTRI-NIGHTLY-STATUS",
    "KHATTRI-SCHEDULER",
    "KHATTRI-AUTO-UPDATER",
)
_PYTHON_IMAGES = ("python.exe", "pythonw.exe")

EXIT_PROCEED = 0
EXIT_FAILED = 1
EXIT_ALREADY_LIVE = 2
EXIT_REFUSED = 3


def parse_listening_pids(netstat_text: str, port: int) -> list[int]:
    """Parse ``netstat -ano`` output: sorted unique PIDs LISTENING on port."""
    pids: set[int] = set()
    try:
        lines = (netstat_text or "").splitlines()
    except (AttributeError, TypeError):
        return []
    for line in lines:
        try:
            tokens = line.split()
        except (AttributeError, TypeError):
            continue
        if len(tokens) < 5 or tokens[0].upper() != "TCP":
            continue
        local = tokens[1]
        try:
            local_port = local.rsplit(":", 1)[-1]
        except (AttributeError, TypeError):
            continue
        if local_port != str(port):
            continue
        if "LISTENING" not in (t.upper() for t in tokens):
            continue
        if tokens[-1].isdigit():
            pids.add(int(tokens[-1]))
    return sorted(pids)


def parse_tasklist_image(tasklist_text: str, pid: int) -> str | None:
    """Parse ``tasklist /FI \"PID eq N\"`` output: image name or None."""
    try:
        lines = (tasklist_text or "").splitlines()
    except (AttributeError, TypeError):
        return None
    for line in lines:
        try:
            tokens = line.split()
        except (AttributeError, TypeError):
            continue
        if len(tokens) >= 2 and tokens[1] == str(pid) and tokens[0]:
            return tokens[0].lower()
    return None


def _default_runner(op: str, payload: object) -> tuple[bool, str]:
    """Run one local netstat/taskkill/tasklist op. Never raises."""
    try:
        if op == "netstat":
            proc = subprocess.run(
                ["netstat", "-ano"], capture_output=True, text=True,
                timeout=30, check=False)
            if proc.returncode != 0:
                return False, f"netstat_rc={proc.returncode}"
            return True, proc.stdout or ""
        if op == "tasklist":
            proc = subprocess.run(
                ["tasklist", "/FI", f"PID eq {int(payload)}"],  # type: ignore[arg-type]
                capture_output=True, text=True, timeout=30, check=False)
            if proc.returncode != 0:
                return False, f"tasklist_rc={proc.returncode}"
            return True, proc.stdout or ""
        if op == "taskkill":
            proc = subprocess.run(
                ["taskkill", "/PID", str(int(payload))],  # type: ignore[arg-type]
                capture_output=True, text=True, timeout=60, check=False)
            return True, f"taskkill_rc={proc.returncode}"
        if op == "taskkill_force":
            proc = subprocess.run(
                ["taskkill", "/F", "/PID", str(int(payload))],  # type: ignore[arg-type]
                capture_output=True, text=True, timeout=60, check=False)
            return True, f"taskkill_force_rc={proc.returncode}"
        if op == "kill_title":
            proc = subprocess.run(
                ["taskkill", "/F", "/FI", f"WINDOWTITLE eq {payload}"],
                capture_output=True, text=True, timeout=60, check=False)
            return True, f"kill_title_rc={proc.returncode}"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, f"{op}_failed:{type(exc).__name__}"
    return False, f"unknown_op:{op}"


def _read_bounded_json(path: Path | None, limit: int = MAX_JSON_BYTES) -> dict | None:
    try:
        if path is None or path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > limit:
            return None
        doc = json.loads(path.read_bytes()[:limit + 1].decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _heartbeat_age_seconds(doc: dict | None, now: datetime) -> float | None:
    try:
        if not isinstance(doc, dict):
            return None
        raw = doc.get("updated_at_utc")
        if not isinstance(raw, str) or not raw.strip():
            return None
        stamp = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = (now - stamp).total_seconds()
        # Preserve negative age so preflight can refuse future-dated evidence.
        return age
    except (ValueError, TypeError, OverflowError):
        return None


def _owner_halted(app_dir: Path, runtime_dir: Path) -> bool:
    try:
        if os.path.lexists(app_dir / "STOP"):
            return True
        if os.path.lexists(app_dir / "PAUSE.flag"):
            return True
        if os.path.lexists(runtime_dir / "SECURITY-HALT.flag"):
            return True
    except (OSError, ValueError):
        return True
    return False


def _port_pids(runner: object, port: int) -> tuple[str, list[int]]:
    try:
        ok, text = runner("netstat", None)  # type: ignore[operator]
    except Exception as exc:  # noqa: BLE001 - runner faults fail closed
        return "error", []
    if not ok:
        return "error", []
    pids = parse_listening_pids(text, port)
    return ("held" if pids else "free"), pids


def preflight(kit_root: Path, runtime_dir: Path, port: int, *,
              stale_after: float = STALE_AFTER_SECONDS,
              timeout: float = REPLACE_TIMEOUT_SECONDS,
              grace: float = WORKER_GRACE_SECONDS,
              _runner: object = None,
              _platform: str | None = None,
              _now: datetime | None = None,
              _monotonic: object = None,
              _sleep: object = None) -> dict:
    """Decide + act on :port ownership. Returns a receipt. Never raises."""
    runner = _runner or _default_runner
    platform = _platform if _platform is not None else os.name
    now = _now if _now is not None else datetime.now(timezone.utc)
    mono = _monotonic or time.monotonic
    sleep = _sleep or time.sleep
    receipt: dict = {"schema": SCHEMA, "port": port, "pid": None,
                     "heartbeat_age_seconds": None, "live_version": None,
                     "running_version": None, "killed": {}, "halted": False,
                     "decision": "failed", "reason": "preflight_error",
                     "exit_code": EXIT_FAILED}
    try:
        if platform != "nt":
            receipt.update(decision="proceed", reason="non_windows_no_port_check",
                           exit_code=EXIT_PROCEED)
            return receipt
        app_dir = Path(kit_root) / "app"
        runtime = Path(runtime_dir)
        halted = _owner_halted(app_dir, runtime)
        receipt["halted"] = halted
        state, pids = _port_pids(runner, port)
        if state == "error":
            receipt.update(decision="failed", reason="netstat_unavailable")
            return receipt
        if state == "free":
            receipt.update(decision="proceed", reason="port_free",
                           exit_code=EXIT_PROCEED)
            return receipt
        if len(pids) != 1:
            receipt.update(decision="refused", reason="ambiguous_pids",
                           exit_code=EXIT_REFUSED)
            return receipt
        holder = pids[0]
        receipt["pid"] = holder
        if halted:
            receipt.update(decision="refused", reason="owner_halted_no_touch",
                           exit_code=EXIT_REFUSED)
            return receipt
        heartbeat = _read_bounded_json(runtime / HEARTBEAT_NAME)
        if heartbeat is None:
            receipt.update(decision="refused",
                           reason="heartbeat_missing_port_held",
                           exit_code=EXIT_REFUSED)
            return receipt
        try:
            hb_pid = int(heartbeat.get("pid"))
        except (TypeError, ValueError):
            hb_pid = None
        if hb_pid != holder:
            receipt.update(decision="refused", reason="other_kit_owns_port",
                           exit_code=EXIT_REFUSED)
            return receipt
        try:
            img_ok, img_text = runner("tasklist", holder)  # type: ignore[operator]
        except Exception:  # noqa: BLE001 - runner faults fail closed
            img_ok, img_text = False, "tasklist_crashed"
        image = parse_tasklist_image(img_text, holder) if img_ok else None
        if image not in _PYTHON_IMAGES:
            receipt.update(decision="refused", reason="squatter_not_python",
                           exit_code=EXIT_REFUSED)
            return receipt
        age = _heartbeat_age_seconds(heartbeat, now)
        receipt["heartbeat_age_seconds"] = age
        if age is not None and age < 0:
            receipt.update(decision="refused",
                           reason="heartbeat_timestamp_in_future",
                           exit_code=EXIT_REFUSED)
            return receipt
        stale = age is None or age > stale_after
        manifest = _read_bounded_json(Path(kit_root) / VERSION_NAME)
        live = (manifest or {}).get("version")
        live = live if isinstance(live, str) and live.strip() else None
        epoch = heartbeat.get("sidecar_epoch")
        running = (epoch or {}).get("version") if isinstance(epoch, dict) else None
        running = running if isinstance(running, str) and running.strip() else None
        receipt["live_version"] = live
        receipt["running_version"] = running
        if not stale:
            if live is not None and running is not None and live == running:
                receipt.update(decision="already_live",
                               reason="same_version_healthy",
                               exit_code=EXIT_ALREADY_LIVE)
                return receipt
            if live is not None and running is not None:
                pass  # readable mismatch: replace below
            else:
                receipt.update(decision="refused",
                               reason="version_unverifiable_worker_alive",
                               exit_code=EXIT_REFUSED)
                return receipt
        # REPLACE: last-second owner-change race guard, then worker first
        # (a live supervisor would respawn sidecars killed before it).
        state2, pids2 = _port_pids(runner, port)
        if state2 != "held" or pids2 != [holder]:
            receipt.update(decision="refused", reason="port_owner_changed",
                           exit_code=EXIT_REFUSED)
            return receipt
        killed: dict = {}
        try:
            runner("taskkill", holder)  # type: ignore[operator]
        except Exception:  # noqa: BLE001 - kill faults do not decide
            pass
        killed["worker_graceful"] = holder
        deadline = mono() + max(0.0, float(grace))  # type: ignore[operator]
        while True:
            state3, _p = _port_pids(runner, port)
            if state3 == "free":
                break
            if mono() >= deadline:  # type: ignore[operator]
                break
            try:
                sleep(1)  # type: ignore[operator]
            except Exception:  # noqa: BLE001 - sleep faults end the wait
                break
        state4, _p = _port_pids(runner, port)
        forced = False
        if state4 != "free":
            try:
                runner("taskkill_force", holder)  # type: ignore[operator]
            except Exception:  # noqa: BLE001 - kill faults do not decide
                pass
            killed["worker_forced"] = holder
            forced = True
            deadline = mono() + max(0.0, float(timeout))  # type: ignore[operator]
            while True:
                state5, _p = _port_pids(runner, port)
                if state5 == "free":
                    break
                if mono() >= deadline:  # type: ignore[operator]
                    break
                try:
                    sleep(1)  # type: ignore[operator]
                except Exception:  # noqa: BLE001 - sleep faults end the wait
                    break
            state4, _p = _port_pids(runner, port)
        if state4 != "free":
            receipt["killed"] = killed
            receipt.update(decision="failed", reason="port_never_freed")
            return receipt
        titles: dict = {}
        for title in SIDECAR_TITLES:
            try:
                ok, detail = runner("kill_title", title)  # type: ignore[operator]
            except Exception as exc:  # noqa: BLE001 - one title never blocks
                ok, detail = False, f"kill_crashed:{type(exc).__name__}"
            titles[title] = {"ok": bool(ok), "detail": str(detail)[:64]}
        killed["sidecars"] = titles
        receipt["killed"] = killed
        state6, _p = _port_pids(runner, port)
        if state6 != "free":
            receipt.update(decision="failed",
                           reason="port_reheld_after_replace")
            return receipt
        receipt.update(decision="proceed",
                       reason="replaced_forced" if forced else "replaced_graceful",
                       exit_code=EXIT_PROCEED)
        return receipt
    except Exception as exc:  # noqa: BLE001 - preflight never raises
        receipt.update(decision="failed",
                       reason=f"preflight_error:{type(exc).__name__}")
        return receipt


def main(argv: list[str] | None = None, *, _runner: object = None,
         _platform: str | None = None, _now: datetime | None = None,
         _monotonic: object = None, _sleep: object = None) -> int:
    """CLI: --kit-root --runtime --port. Returns the process exit code."""
    try:
        ap = argparse.ArgumentParser(description="KHATTRI boot preflight (v11.21+)")
        ap.add_argument("--kit-root", required=True)
        ap.add_argument("--runtime", required=True)
        ap.add_argument("--port", type=int, required=True)
        ap.add_argument("--stale-after", type=float, default=STALE_AFTER_SECONDS)
        ap.add_argument("--timeout", type=float, default=REPLACE_TIMEOUT_SECONDS)
        ap.add_argument("--grace", type=float, default=WORKER_GRACE_SECONDS)
        args = ap.parse_args(argv)
        receipt = preflight(Path(args.kit_root), Path(args.runtime), args.port,
                            stale_after=args.stale_after, timeout=args.timeout,
                            grace=args.grace, _runner=_runner,
                            _platform=_platform, _now=_now,
                            _monotonic=_monotonic, _sleep=_sleep)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        print(f"BOOT_PREFLIGHT decision=failed reason=bad_arguments rc={code}",
              flush=True)
        return EXIT_FAILED
    except Exception as exc:  # noqa: BLE001 - CLI never raises
        print(f"BOOT_PREFLIGHT decision=failed reason=cli_error:{type(exc).__name__}",
              flush=True)
        return EXIT_FAILED
    print(f"BOOT_PREFLIGHT decision={receipt['decision']} "
          f"reason={receipt['reason']} port={receipt['port']} "
          f"pid={receipt['pid']} age_seconds={receipt['heartbeat_age_seconds']} "
          f"live={receipt['live_version']} running={receipt['running_version']}",
          flush=True)
    try:
        code = int(receipt.get("exit_code", EXIT_FAILED))
    except (TypeError, ValueError):
        code = EXIT_FAILED
    return code if code in (EXIT_PROCEED, EXIT_FAILED, EXIT_ALREADY_LIVE,
                            EXIT_REFUSED) else EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
