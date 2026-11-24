#!/usr/bin/env python3
"""Run curated offline-safe tests and one local, publish-locked worker cycle.

This is not the full repository audit, a laptop connection check, or deployment.
It never installs packages, starts a persistent service, or prints raw child output.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "deployment/ch1_ch2_worker/worker.py"
SAFE_TESTS = (
    "tests/test_kit_v1125.py",
    "tests/test_kit_v1123.py",
    "tests/test_kit_v1123_loop.py",
    "tests/test_live_status_truth_safety.py",
    "tests/test_bridge_device_agent_safety.py",
    "tests/test_laptop_bridge_contract.py",
    "tests/test_owner_doctor.py",
    "tests/test_storage_hygiene_gate.py",
    "tests/test_workboard_gate_missing_report.py",
)
SUMMARY = re.compile(r"(?m)^([0-9]+ passed(?:, [0-9]+ skipped)?(?:, [0-9]+ subtests passed)?(?: in [^\n]+)?)$")
WORKER_OK = re.compile(
    r"(?m)^CH1_CH2_WORKER_OK\b.*\bair_gapped=true\b.*"
    r"\bpublish_authorized=false\b.*\bauto_upload=false\s*$"
)


def run_worker_cycle(runner: Callable | None = None) -> dict:
    """Run exactly one worker cycle with all runtime writes isolated to temp."""
    if not WORKER.is_file():
        return {"ok": False, "result": "BLOCKED", "reason": "local worker input missing"}
    invoke = subprocess.run if runner is None else runner
    try:
        with tempfile.TemporaryDirectory(prefix="creator-safe-preflight-") as runtime:
            runtime_path = Path(runtime).resolve()
            try:
                runtime_path.relative_to(ROOT.resolve())
            except ValueError:
                pass
            else:
                return {"ok": False, "result": "BLOCKED", "reason": "temporary runtime is inside repository"}
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            child = invoke(
                [sys.executable, "-B", str(WORKER), "--root", str(ROOT), "--once",
                 "--max-cycles", "1", "--summary-only", "--runtime-dir", str(runtime_path)],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
            )
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": "BLOCKED", "reason": "worker cycle exceeded 60-second limit"}
    except OSError:
        return {"ok": False, "result": "BLOCKED", "reason": "local worker could not be started"}

    output = (child.stdout or "") + "\n" + (child.stderr or "")
    passed = child.returncode == 0 and WORKER_OK.search(output) is not None
    return {
        "ok": passed,
        "result": "PASS" if passed else "FAIL",
        "exit_code": child.returncode,
        "reason": None if passed else "worker failed or did not report its locked one-cycle state",
    }


def execute(runner: Callable | None = None, cycle_runner: Callable | None = None) -> dict:
    missing = [name for name in SAFE_TESTS if not (ROOT / name).is_file()]
    if missing:
        return {"ok": False, "result": "BLOCKED", "reason": "curated test input missing"}

    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *SAFE_TESTS]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    invoke = subprocess.run if runner is None else runner
    try:
        child = invoke(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": "BLOCKED", "reason": "curated tests exceeded 180-second limit"}
    except OSError:
        return {"ok": False, "result": "BLOCKED", "reason": "Python or pytest could not be started"}

    output = (child.stdout or "") + "\n" + (child.stderr or "")
    summaries = SUMMARY.findall(output)
    summary = summaries[-1] if summaries else None
    tests_passed = child.returncode == 0 and summary is not None
    if not tests_passed:
        return {
            "ok": False, "result": "FAIL", "exit_code": child.returncode,
            "summary": summary, "worker_cycle": "NOT_RUN",
            "reason": "curated tests failed or produced no recognized summary",
        }

    cycle = run_worker_cycle() if cycle_runner is None else cycle_runner()
    return {
        "ok": cycle["ok"],
        "result": "PASS" if cycle["ok"] else cycle["result"],
        "exit_code": child.returncode,
        "summary": summary,
        "worker_cycle": cycle["result"],
        "reason": cycle.get("reason"),
    }


def main() -> int:
    result = execute()
    report = {
        "schema": "free-local-preflight-v2",
        "scope": "curated offline-safe regression tests plus one temporary-runtime worker cycle",
        "full_audit": "NOT_RUN",
        "live_laptop_or_cloud": "NOT_CHECKED",
        "deployment": "NOT_PERFORMED",
        **result,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
