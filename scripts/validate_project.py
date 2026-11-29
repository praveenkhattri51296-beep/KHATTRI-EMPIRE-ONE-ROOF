#!/usr/bin/env python3
"""Bounded validation definitions with a fail-closed checkout guard."""
from __future__ import annotations

import hashlib
import json
import math
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from autopilot.safety import stop_requested

# Explicit reviewed commands, in the same order as the local portions of control-plane.yml.
STEPS = [
    ('snapshot_budget', ['scripts/snapshot_budget_gate.py']),
    ('resume_ledger', ['scripts/resume_ledger_gate.py']),
    ('canon_continuity', ['scripts/canon_continuity_gate.py']),
    ('unit_tests', ['-m', 'unittest', 'discover', '-s', 'tests', '-v']),
    *[(name.removesuffix('.py'), ['scripts/' + name]) for name in [
        'hygiene_gate.py', 'storage_hygiene_gate.py', 'agent_guard.py',
        'production_gate.py', 'table_read_review_gate.py', 'animatic_qc_review_gate.py',
        'originality_review_gate.py', 'platform_policy_review_gate.py',
        'rights_clearance_gate.py', 'rights_intake_board_gate.py', 'evidence_readiness.py',
        'build_ep01_active_package.py', 'ep01_active_preflight.py', 'pre_voice_readiness.py',
        'build_ch2_prevoice_board.py', 'ch2_prevoice_board_gate.py', 'voice_system_gate.py',
        'voice_audition_registry_gate.py', 'build_owner_control_pages.py',
        'build_master_workboard.py', 'build_ultimate_workboard.py', 'ultimate_workboard_gate.py',
        'build_ep01_rough_timing_player.py', 'build_active_animatic_review.py',
        'build_active_table_read.py', 'build_animatic_retention_packet.py']],
    ('toonbaazi_truth', ['scripts/toonbaazi_truth.py', '--verify']),
    ('creative_lineage_preflight', ['scripts/creative_lineage_preflight.py']),
    *[(name, ['scripts/' + name + '.py', '--verify']) for name in [
        'next_episode_autopilot', 'toonbaazi_channel_lock', 'owner_memory_lock', 'locked_work_ledger']],
    *[(name, ['scripts/' + name + '.py']) for name in [
        'season_evolution_lock', 'season1_upgrade_lock', 'series_blueprint_score',
        'season2_treatment_lock', 'presentation_confusion_scan']],
    ('ep01_stage_score', ['scripts/ep01_stage_score.py', '--verify']),
    *[(name, ['scripts/' + name + '.py']) for name in [
        'ep01_stage3_preflight', 'build_dialogue_timing', 'build_scratch_subtitles',
        'build_animatic_review', 'build_asset_board', 'animatic_preflight',
        'packaging_preflight', 'design_brief_preflight', 'team_scorecard',
        'ch1_control_gate', 'ch1_v10_package_gate', 'ch1_owner_receipt_gate',
        'strict_line_progression_gate']],
    ('archive_provenance', ['scripts/archive_provenance_gate.py']),
    ('owner_control_center', ['scripts/owner_control_center.py', '--json']),
    ('ch1_policy_result', ['scripts/ch1_policy_result.py', '--verify']),
    *[(name, ['scripts/' + name + '.py']) for name in [
        'autonomy_control_gate', 'disaster_recovery_gate', 'recovery_delta_gate',
        'owner_status', 'owner_doctor', 'ultimate_status', 'unattended_safety_gate',
        'control_plane_coverage_gate', 'safe_improvement_runner']],
    ('safe_agent_cycle', ['main.py', 'run']),
    ('status_proof', ['scripts/status_proof_manifest.py', '--verify']),
]
MAX_TOTAL_SECONDS = 600
MAX_STEP_SECONDS = 240
MAX_OUTPUT_BYTES = 2_000_000


def run_command(command, cwd, env, timeout):
    """Hash merged output while enforcing a byte and time limit, without storing it."""
    if (type(timeout) not in (int, float) or not 0 < timeout <= MAX_STEP_SECONDS
            or not math.isfinite(timeout)):
        return {'exit_code': None, 'error': 'invalid resource limit'}
    if stop_requested(Path(cwd))[0]:
        return {'exit_code': None, 'error': 'STOP active'}
    from scripts.run_bounded_tests import STOP_POLL_SECONDS, _wait_for_exit
    process = None
    error = None
    digest = hashlib.sha256()
    size = 0
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                if stop_requested(Path(cwd))[0]:
                    error = 'STOP active'; break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    error = 'timeout'; break
                events = selector.select(min(remaining, STOP_POLL_SECONDS))
                if not events:
                    continue
                chunk = os.read(process.stdout.fileno(), min(65536, MAX_OUTPUT_BYTES - size + 1))
                if not chunk:
                    selector.unregister(process.stdout); break
                size += len(chunk)
                if size > MAX_OUTPUT_BYTES:
                    error = 'output budget exceeded'; break
                digest.update(chunk)
            if not error:
                error = _wait_for_exit(process, deadline, lambda: stop_requested(Path(cwd))[0])
    except OSError:
        error = 'could not start or read command'
    except BaseException:
        # Preserve the original exception, including owner interruption, while
        # ensuring cleanup does not wait on an unterminated child group.
        error = 'command interrupted'
        raise
    finally:
        if process is not None:
            from scripts.run_bounded_tests import _cleanup_process
            cleanup_error = _cleanup_process(process)
            if cleanup_error:
                error = cleanup_error
    if stop_requested(Path(cwd))[0]:
        error = 'STOP active'
    if error:
        return {'exit_code': None, 'error': error}
    return {'exit_code': process.returncode, 'output_sha256': digest.hexdigest(), 'output_bytes': size}


def _unbound_main():
    """Block before any test or transport until checkout authorization exists."""
    if stop_requested(ROOT)[0]:
        failure = 'CONTROL_PLANE_STOP'
    else:
        # A successful PR metadata check alone is not a checkout authorization.
        # The reviewed-source allowlist and protected-history alias evidence are
        # not yet complete; never fall back to the former nested clone.
        failure = 'EXACT_HEAD_CHECKOUT_NOT_AUTHORIZED'
    report = {
        'ok': False,
        'scope': 'VALIDATION_NOT_RUN_FAIL_CLOSED',
        'failure': failure,
        'checks_configured': len(STEPS),
        'checks_completed': 0,
        'checkout_authorized': False,
        'historical_areas_inspected': False,
        'protected_blob_contents_read': False,
        'ci_result': 'NOT_OBSERVED',
        'private_evidence': 'NOT_COPIED_OR_VALIDATED',
        'platform_managed_logs': 'NOT_VERIFIED_PLATFORM_MANAGED',
    }
    print(json.dumps(report, sort_keys=True))
    return 1




OWNER_PROPOSAL_SHA256 = "52e9f1a0ed32c528972670834ef6a7643c1da1a6b01b71cd0c52496826c77a1a"
OWNER_ORIGINAL_ALLOWLIST_SHA256 = "0a475b69e944d2b568976c4d2b43d7d724a85e707c8433feb9ff49238d2009ba"


def main():
    if stop_requested(ROOT)[0]:
        return _unbound_main()
    try:
        try:
            from scripts import owner_validation_authorization as owner_review
        except ModuleNotFoundError:
            import owner_validation_authorization as owner_review
        if not owner_review.runtime_authorized(ROOT, require_clean=True):
            return _unbound_main()
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        return _unbound_main()

    allowed_env = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR", "RUNNER_TEMP", "PYTHONPATH",
                   "CI", "GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "GITHUB_WORKSPACE", "GITHUB_SHA", "GITHUB_REF",
                   "OWNER_VALIDATION_CONTEXT", "OWNER_VALIDATION_HEAD", "OWNER_VALIDATION_REPOSITORY",
                   "OWNER_VALIDATION_PR", "CONTROL_PLANE_STOP", "SNAPSHOT_BASE", "GIT_NO_LAZY_FETCH", "GIT_TERMINAL_PROMPT",
                   "GIT_NO_REPLACE_OBJECTS", "GIT_OPTIONAL_LOCKS", "GIT_CONFIG_NOSYSTEM",
                   "GIT_CONFIG_GLOBAL", "GIT_ALLOW_PROTOCOL", "PYTEST_DISABLE_PLUGIN_AUTOLOAD")
    env = {key: os.environ[key] for key in allowed_env if key in os.environ}
    env.setdefault("PATH", "/usr/bin:/bin")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["GIT_NO_LAZY_FETCH"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_ALLOW_PROTOCOL"] = ""
    start = time.monotonic()
    completed = 0
    passed = 0
    failure = None
    for name, command in STEPS:
        if stop_requested(ROOT)[0]:
            failure = "CONTROL_PLANE_STOP"
            break
        remaining = MAX_TOTAL_SECONDS - (time.monotonic() - start)
        if remaining <= 0:
            failure = "VALIDATION_TIMEOUT"
            break
        # Only the queue receives the read-only token for its own live
        # authorization check; none of the tests or queued tasks inherit it.
        step_env = env.copy()
        if name == "safe_improvement_runner":
            token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
            if token:
                step_env["GH_TOKEN"] = token
        try:
            result = run_command([sys.executable, *command], ROOT, step_env, min(MAX_STEP_SECONDS, remaining))
        except (OSError, ValueError, subprocess.SubprocessError):
            failure = "VALIDATION_COMMAND_UNAVAILABLE"
            break
        completed += 1
        if result.get("exit_code") != 0:
            failure = "VALIDATION_CHECK_FAILED"
            break
        passed += 1
    ok = failure is None and passed == completed == len(STEPS)
    if ok and not owner_review.runtime_authorized(ROOT, require_clean=False):
        failure = "OWNER_AUTHORIZATION_OR_CHECKOUT_CHANGED"
        ok = False
    if ok and stop_requested(ROOT)[0]:
        failure = "CONTROL_PLANE_STOP"
        ok = False
    binding = ("OWNER_DELEGATED_EXACT_HEAD" if os.environ.get("OWNER_VALIDATION_CONTEXT") == "owner-delegated-pr"
               else "CURRENT_MAIN_EXACT_HEAD")
    print(json.dumps({"ok": ok, "binding": binding, "head": os.environ.get("OWNER_VALIDATION_HEAD"),
                      "checkout_authorized": failure != "OWNER_AUTHORIZATION_OR_CHECKOUT_CHANGED",
                      "authorization_rechecked_after_validation": ok,
                      "independent_human_review_verified": False,
                      "checks_configured": len(STEPS), "checks_completed": completed,
                      "checks_passed": passed, "failure": failure}, sort_keys=True))
    return 0 if ok else 1

if __name__ == '__main__':
    sys.exit(main())
