#!/usr/bin/env python3
"""Run the repository audit in an isolated, committed checkout without private evidence."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Explicit reviewed commands, in the same order as the local portions of control-plane.yml.
STEPS = [
    ('snapshot_budget', ['scripts/snapshot_budget_gate.py']),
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


def run_command(command, cwd, env, timeout):
    try:
        completed = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        output = completed.stdout + b'\n' + completed.stderr
        return {'exit_code': completed.returncode, 'output_sha256': hashlib.sha256(output).hexdigest(), 'output_bytes': len(output)}
    except subprocess.TimeoutExpired:
        return {'exit_code': None, 'error': 'timeout'}
    except OSError:
        return {'exit_code': None, 'error': 'could not start command'}


def main():
    # Only selected environment variables are inherited. No network or credentials are needed.
    env = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1', 'GIT_TERMINAL_PROMPT': '0'}
    if os.environ.get('CONTROL_PLANE_STOP', '').lower() in ('1', 'true', 'yes', 'stop') or (ROOT / 'STOP').exists():
        print(json.dumps({'ok': False, 'failure': 'kill switch active'})); return 1
    try:
        head = subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
        subprocess.run(['git', 'diff', '--check', 'HEAD', '--'], cwd=ROOT, env=env, capture_output=True, check=True)
        if dirty:
            print(json.dumps({'ok': False, 'failure': 'worktree has tracked changes or untracked non-ignored files; validate a committed tree instead', 'source_commit': head})); return 1
    except (OSError, subprocess.CalledProcessError):
        print(json.dumps({'ok': False, 'failure': 'Git preflight or diff check failed'})); return 1

    start = time.monotonic(); results = []
    with tempfile.TemporaryDirectory(prefix='ultimate-validation-') as temp:
        env['HOME'] = temp
        clone = Path(temp) / 'checkout'
        clone_result = run_command(['git', 'clone', '--quiet', '--no-hardlinks', '--no-local', '--', str(ROOT), str(clone)], ROOT, env, 90)
        if clone_result['exit_code'] != 0:
            print(json.dumps({'ok': False, 'failure': 'isolated clone failed', 'source_commit': head, 'clone': clone_result})); return 1
        try:
            clone_head = subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], cwd=clone, env=env, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            print(json.dumps({'ok': False, 'failure': 'isolated clone HEAD unavailable', 'source_commit': head})); return 1
        if clone_head != head:
            print(json.dumps({'ok': False, 'failure': 'isolated clone HEAD differs from source', 'source_commit': head})); return 1
        for name, args in STEPS:
            remaining = MAX_TOTAL_SECONDS - (time.monotonic() - start)
            if remaining <= 0:
                results.append({'check': name, 'state': 'NOT_STARTED', 'error': 'total time budget exhausted'})
                break
            result = run_command([sys.executable, *args], clone, env, min(MAX_STEP_SECONDS, remaining))
            results.append({'check': name, 'state': 'PASS' if result['exit_code'] == 0 else 'BLOCKED', **result})
            if result['exit_code'] != 0:
                break
    ok = len(results) == len(STEPS) and all(row['state'] == 'PASS' for row in results)
    report = {
        'ok': ok, 'source_commit': head, 'evaluated_at_utc': datetime.now(timezone.utc).isoformat(),
        'checks_completed': len(results), 'checks_configured': len(STEPS), 'checks': results,
        'ci_result': 'NOT_OBSERVED', 'private_evidence': 'NOT_COPIED_OR_VALIDATED',
        'scope': 'Committed tracked tree in a disposable local clone. GitHub Actions and private owner evidence are separate; no publishing or mutation authority is inferred.',
        'failure_diagnostics': 'The first failing check and exit code are reported; output is hashed, not displayed, to avoid exposing private data. Re-run that check in an appropriate isolated checkout for details.',
    }
    print(json.dumps(report, indent=2)); return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
