#!/usr/bin/env python3
"""Run a curated, offline-safe regression subset without GitHub Actions.

This is not the full repository audit, a laptop connection check, or deployment.
It never installs packages and never prints raw child-test output.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
SAFE_TESTS = (
    "tests/test_kit_v1125.py",
    "tests/test_kit_v1123_loop.py",
    "tests/test_live_status_truth_safety.py",
    "tests/test_bridge_device_agent_safety.py",
    "tests/test_laptop_bridge_contract.py",
    "tests/test_owner_doctor.py",
    "tests/test_storage_hygiene_gate.py",
)
SUMMARY = re.compile(r"(?m)^([0-9]+ passed(?:, [0-9]+ skipped)?(?:, [0-9]+ subtests passed)?(?: in [^\n]+)?)$")


def execute(runner: Callable | None = None) -> dict:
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
    passed = child.returncode == 0 and summary is not None
    return {
        "ok": passed,
        "result": "PASS" if passed else "FAIL",
        "exit_code": child.returncode,
        "summary": summary,
        "reason": None if passed else "curated tests failed or produced no recognized summary",
    }


def main() -> int:
    result = execute()
    report = {
        "schema": "free-local-preflight-v1",
        "scope": "curated offline-safe regression tests only",
        "full_audit": "NOT_RUN",
        "live_laptop_or_cloud": "NOT_CHECKED",
        "deployment": "NOT_PERFORMED",
        **result,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
