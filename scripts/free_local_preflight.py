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

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from autopilot.safety import stop_requested
from scripts.safe_improvement_runner import _task_environment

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
SUMMARY = re.compile(
    r"(?m)^([0-9]{1,9} passed(?:, [0-9]{1,9} skipped)?"
    r"(?:, [0-9]{1,9} subtests passed)?"
    r"(?: in [0-9]{1,6}(?:\.[0-9]{1,6})?s(?: \([0-9]{1,4}:[0-9]{2}:[0-9]{2}\))?)?)$"
)


def _locked_worker_summary(output: str) -> bool:
    """Accept one unambiguous one-cycle summary, not a matching substring."""
    lines = [line for line in output.splitlines() if line.startswith("CH1_CH2_WORKER_")]
    # The root worker emits this exact observational preamble even with
    # --summary-only. It is not another cycle or a kit-health claim. Keep all
    # other diagnostics, changed versions, duplicates and reordered output fatal.
    preamble = 'CH1_CH2_WORKER_SIDECAR_EPOCH state=skipped_not_a_kit_layout version=None'
    if len(lines) == 2 and lines[0] == preamble:
        lines = lines[1:]
    if len(lines) != 1:
        return False
    tokens = lines[0].split()
    if not tokens or tokens[0] != "CH1_CH2_WORKER_OK":
        return False
    fields = {}
    for token in tokens[1:]:
        key, separator, value = token.partition("=")
        if not separator or not key or not value or key in fields:
            return False
        fields[key] = value
    required = {"cycle": "1", "isolation": "ok", "air_gapped": "true",
                "publish_authorized": "false", "auto_upload": "false"}
    return all(fields.get(key) == value for key, value in required.items())


def _run_bounded_child(command, *, cwd, env, stdin, capture_output, text, timeout):
    """Adapt the existing bounded runner; never buffer unlimited child output."""
    from scripts import run_bounded_tests as bounded
    if (Path(cwd) != ROOT or Path(cwd) != bounded.ROOT or stdin != subprocess.DEVNULL
            or capture_output is not True or text is not True):
        raise OSError('unsupported bounded preflight invocation')
    with tempfile.TemporaryDirectory(prefix='creator-preflight-log-') as directory:
        log = Path(directory) / 'child.log'
        result = bounded.run(command, log, env=env, timeout=timeout)
        if result['error'] == 'timeout':
            raise subprocess.TimeoutExpired(command, timeout)
        if result['error']:
            raise OSError('bounded preflight child blocked')
        # The shared writer caps this file before readback; cap readback as well.
        with log.open('rb') as stream:
            raw = stream.read(bounded.MAX_LOG_BYTES + 1)
        if len(raw) > bounded.MAX_LOG_BYTES:
            raise OSError('bounded preflight log exceeded budget')
        return subprocess.CompletedProcess(command, result['exit_code'],
                                           raw.decode('utf-8', errors='replace'), '')


def run_worker_cycle(runner: Callable | None = None) -> dict:
    """Run exactly one worker cycle with all runtime writes isolated to temp."""
    if stop_requested(ROOT)[0]:
        return {"ok": False, "result": "BLOCKED", "reason": "STOP active"}
    if not WORKER.is_file():
        return {"ok": False, "result": "BLOCKED", "reason": "local worker input missing"}
    invoke = _run_bounded_child if runner is None else runner
    try:
        with tempfile.TemporaryDirectory(prefix="creator-safe-preflight-") as runtime:
            runtime_path = Path(runtime).resolve()
            try:
                runtime_path.relative_to(ROOT.resolve())
            except ValueError:
                pass
            else:
                return {"ok": False, "result": "BLOCKED", "reason": "temporary runtime is inside repository"}
            env = _task_environment()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            child = invoke(
                [sys.executable, "-B", str(WORKER), "--root", str(ROOT), "--once",
                 "--max-cycles", "1", "--summary-only", "--runtime-dir", str(runtime_path)],
                cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
            )
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": "BLOCKED", "reason": "worker cycle exceeded 60-second limit"}
    except OSError:
        return {"ok": False, "result": "BLOCKED", "reason": "local worker could not complete within safety limits"}

    if stop_requested(ROOT)[0]:
        return {"ok": False, "result": "BLOCKED", "reason": "STOP active"}
    output = (child.stdout or "") + "\n" + (child.stderr or "")
    passed = child.returncode == 0 and _locked_worker_summary(output)
    return {
        "ok": passed,
        "result": "PASS" if passed else "FAIL",
        "exit_code": child.returncode,
        "reason": None if passed else "worker failed or did not report its locked one-cycle state",
    }


def execute(runner: Callable | None = None, cycle_runner: Callable | None = None) -> dict:
    if stop_requested(ROOT)[0]:
        return {"ok": False, "result": "BLOCKED", "reason": "STOP active"}
    missing = [name for name in SAFE_TESTS if not (ROOT / name).is_file()]
    if missing:
        return {"ok": False, "result": "BLOCKED", "reason": "curated test input missing"}

    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *SAFE_TESTS]
    env = _task_environment()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    invoke = _run_bounded_child if runner is None else runner
    try:
        child = invoke(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": "BLOCKED", "reason": "curated tests exceeded 180-second limit"}
    except OSError:
        return {"ok": False, "result": "BLOCKED", "reason": "curated tests could not complete within safety limits"}

    if stop_requested(ROOT)[0]:
        return {"ok": False, "result": "BLOCKED", "reason": "STOP active"}
    output = (child.stdout or "") + "\n" + (child.stderr or "")
    summaries = SUMMARY.findall(output)
    summary = summaries[0] if len(summaries) == 1 else None
    tests_passed = (child.returncode == 0 and summary is not None
                    and int(summary.split()[0]) > 0)
    if not tests_passed:
        return {
            "ok": False, "result": "FAIL", "exit_code": child.returncode,
            "summary": summary, "worker_cycle": "NOT_RUN",
            "reason": "curated tests failed or produced no recognized summary",
        }

    cycle = run_worker_cycle() if cycle_runner is None else cycle_runner()
    if stop_requested(ROOT)[0]:
        return {"ok": False, "result": "BLOCKED", "reason": "STOP active"}
    if (not isinstance(cycle, dict) or type(cycle.get('ok')) is not bool
            or not isinstance(cycle.get('result'), str)
            or cycle['result'] not in {'PASS', 'FAIL', 'BLOCKED'}
            or cycle['ok'] is not (cycle['result'] == 'PASS')):
        return {'ok': False, 'result': 'BLOCKED', 'exit_code': child.returncode,
                'summary': summary, 'worker_cycle': 'INVALID',
                'reason': 'worker returned an invalid cycle result'}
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
