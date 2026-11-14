#!/usr/bin/env python3
"""Read-only owner-facing view of existing gates; never performs external actions."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

try:
    from scripts.ch1_control_gate import evaluate as evaluate_ch1_control
except ModuleNotFoundError:
    from ch1_control_gate import evaluate as evaluate_ch1_control

ROOT = Path(__file__).resolve().parents[1]


def command(args):
    try:
        run = subprocess.run(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        if len(run.stdout) > 100_000:
            return None
        return run.stdout.decode('utf-8').strip() if run.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return None


def gate(name):
    output = command([sys.executable, str(ROOT / 'scripts' / name)])
    try:
        value = json.loads(output) if output is not None else None
        return value if isinstance(value, dict) and value.get('ok') is True else None
    except ValueError:
        return None


def live_pr(head):
    output = command(['gh', 'pr', 'view', '--json', 'url,state,isDraft,headRefOid,statusCheckRollup'])
    try:
        value = json.loads(output) if output is not None else None
        if not isinstance(value, dict) or not re.fullmatch(r'https://github\.com/praveenkhattri51296-beep/youtube-uploader/pull/[0-9]+', value.get('url', '')):
            raise ValueError('invalid PR')
        checks = value.get('statusCheckRollup')
        if not isinstance(checks, list) or not checks or any(not isinstance(item, dict) for item in checks):
            state = 'PENDING'
        elif any(item.get('status') != 'COMPLETED' for item in checks):
            state = 'PENDING'
        elif any(item.get('conclusion') != 'SUCCESS' for item in checks):
            state = 'BLOCKED'
        elif not any(item.get('name') == 'audit' and item.get('workflowName') == 'Creator Control Plane'
                     and isinstance(item.get('completedAt'), str) and item['completedAt'].endswith('Z') for item in checks):
            state = 'REQUIRED_AUDIT_NOT_OBSERVED'
        else:
            state = 'SUCCESS'
        if value.get('state') != 'OPEN' or value.get('headRefOid') != head:
            state = 'HEAD_OR_PR_MISMATCH'
        return {'state': state, 'url': value['url'], 'head': value.get('headRefOid'), 'draft': value.get('isDraft'),
                'check_completed_at_utc': [item.get('completedAt') for item in checks if isinstance(item, dict)] if isinstance(checks, list) else []}
    except (TypeError, ValueError):
        return {'state': 'UNAVAILABLE', 'url': None, 'head': None}


def live_main(head):
    """Read-only exact-main push audit; no inference from an earlier PR or merge base."""
    unavailable = {'state': 'UNAVAILABLE', 'head': head, 'url': None, 'source': 'MAIN_PUSH_AUDIT'}
    if not isinstance(head, str) or not re.fullmatch(r'[0-9a-f]{40}', head):
        return unavailable
    ref_args = ['gh', 'api', 'repos/praveenkhattri51296-beep/youtube-uploader/git/ref/heads/main']
    try:
        ref = json.loads(command(ref_args) or 'null')
        if not isinstance(ref, dict) or not isinstance(ref.get('object'), dict) or ref['object'].get('sha') != head:
            return {**unavailable, 'state': 'MAIN_HEAD_MISMATCH'}
        args = ['gh', 'api', '-X', 'GET', 'repos/praveenkhattri51296-beep/youtube-uploader/actions/workflows/control-plane.yml/runs',
                '-f', 'head_sha=' + head, '-f', 'event=push', '-f', 'branch=main', '-f', 'per_page=1']
        result = json.loads(command(args) or 'null')
        runs = result.get('workflow_runs') if isinstance(result, dict) else None
        if not isinstance(runs, list):
            return unavailable
        if not runs:
            return {**unavailable, 'state': 'PENDING_MAIN_AUDIT'}
        run = runs[0]
        if (not isinstance(run, dict) or type(run.get('id')) is not int or run['id'] <= 0
                or run.get('head_sha') != head or run.get('head_branch') != 'main' or run.get('event') != 'push'
                or run.get('path') != '.github/workflows/control-plane.yml'
                or not isinstance(run.get('repository'), dict) or run['repository'].get('full_name') != 'praveenkhattri51296-beep/youtube-uploader'
                or not isinstance(run.get('head_repository'), dict) or run['head_repository'].get('full_name') != 'praveenkhattri51296-beep/youtube-uploader'
                or run.get('html_url') != 'https://github.com/praveenkhattri51296-beep/youtube-uploader/actions/runs/' + str(run['id'])):
            return unavailable
        base = {**unavailable, 'url': run['html_url'], 'run_id': run['id']}
        if run.get('status') != 'completed':
            return {**base, 'state': 'PENDING_MAIN_AUDIT'}
        if run.get('conclusion') != 'success':
            return {**base, 'state': 'BLOCKED_MAIN_AUDIT'}
        detail = json.loads(command(['gh', 'run', 'view', str(run['id']), '--repo',
                                     'praveenkhattri51296-beep/youtube-uploader', '--json',
                                     'databaseId,headSha,status,conclusion,event,url,jobs']) or 'null')
        if (not isinstance(detail, dict) or detail.get('databaseId') != run['id'] or detail.get('headSha') != head
                or detail.get('event') != 'push' or detail.get('status') != 'completed'
                or detail.get('conclusion') != 'success' or detail.get('url') != run['html_url']):
            return unavailable
        jobs = detail.get('jobs')
        if not isinstance(jobs, list) or not jobs or any(not isinstance(j, dict) or j.get('status') != 'completed' or j.get('conclusion') != 'success' for j in jobs):
            return {**base, 'state': 'BLOCKED_MAIN_AUDIT'}
        audit = [j for j in jobs if j.get('name') == 'audit']
        steps = audit[0].get('steps') if len(audit) == 1 else None
        required = {'Tests', 'Strict progression and scoped evidence view'}
        if (not isinstance(steps, list) or any(not isinstance(step, dict) for step in steps)
                or any(sum(step.get('name') == name and step.get('status') == 'completed' and step.get('conclusion') == 'success' for step in steps) != 1 for name in required)):
            return {**base, 'state': 'REQUIRED_AUDIT_NOT_OBSERVED'}
        ref_again = json.loads(command(ref_args) or 'null')
        if not isinstance(ref_again, dict) or not isinstance(ref_again.get('object'), dict) or ref_again['object'].get('sha') != head:
            return {**base, 'state': 'MAIN_HEAD_MISMATCH'}
        return {**base, 'state': 'SUCCESS'}
    except (ValueError, TypeError, KeyError):
        return unavailable


def build(live=False):
    progression = gate('strict_line_progression_gate.py')
    canon = gate('canon_continuity_gate.py')
    ledger = gate('resume_ledger_gate.py')
    wipe = gate('laptop_wipe_readiness_gate.py')
    budget = gate('snapshot_budget_gate.py')
    archive = gate('archive_provenance_gate.py')
    try:
        control, control_failures = evaluate_ch1_control()
        if (not isinstance(control, dict) or not isinstance(control_failures, list) or control_failures
                or type(control.get('readonly_control_ready')) is not bool or control.get('activation_ready') is not False):
            control = None
    except (OSError, ValueError, TypeError, KeyError):
        control = None
    head = command(['git', 'rev-parse', '--verify', 'HEAD'])
    branch = command(['git', 'branch', '--show-current'])
    status = command(['git', 'status', '--porcelain', '--untracked-files=normal'])
    private_paths = command(['git', 'ls-files', '--', 'state/ch1-independent-channel-pin.json',
                             'state/ch1-owner-control-receipt.json', 'state/laptop-wipe-readiness-evidence.json',
                             'google_drive/ch1-owner-control-receipt-backup.txt'])
    inputs_ok = all(value is not None for value in (progression, canon, ledger, wipe, budget, archive, control, head, branch, status, private_paths)) and private_paths == ''
    mapping = progression.get('ch1_subline_mapping') if progression else None
    if (not head or not re.fullmatch(r'[0-9a-f]{40}', head) or not progression or progression.get('active_line') != 1
            or progression.get('line_2_active') is not False or not isinstance(mapping, dict) or mapping.get('state') != 'PENDING_OWNER_CANON' or mapping.get('progression_permitted') is not False
            or not wipe or wipe.get('state') != 'BLOCKED_EVIDENCE_INCOMPLETE'
            or wipe.get('wipe_authorized') is not False or wipe.get('wipe_capability_present') is not False):
        inputs_ok = False
    evidence = progression.get('derived_evidence', []) if progression else []
    receipt_state = evidence[0].get('state') if isinstance(evidence, list) and len(evidence) == 1 and isinstance(evidence[0], dict) else 'BLOCKED'
    if receipt_state not in ('VERIFIED', 'PENDING_EXTERNAL_EVIDENCE'):
        receipt_state = 'BLOCKED'; inputs_ok = False
    recorded = ledger.get('latest_recorded_commit') if ledger else None
    observed_pr = live_pr(head) if live and branch != 'main' else None
    main_audit = live_main(head) if live and branch == 'main' else None
    observed_ci = main_audit if branch == 'main' else observed_pr
    ci_current = bool(observed_ci and observed_ci.get('state') == 'SUCCESS' and observed_ci.get('head') == head and status == '')
    # Recheck source after the evidence and live CI reads, rather than treating a moving worktree as covered.
    end_head = command(['git', 'rev-parse', '--verify', 'HEAD'])
    end_branch = command(['git', 'branch', '--show-current'])
    end_status = command(['git', 'status', '--porcelain', '--untracked-files=normal'])
    stable = bool(head and head == end_head and branch == end_branch and status == '' and end_status == ''
                  and isinstance(evidence, list) and len(evidence) == 1 and isinstance(evidence[0], dict)
                  and evidence[0].get('source_commit') == head and evidence[0].get('tracked_worktree') == 'CLEAN_TRACKED')
    if not inputs_ok:
        line1_state = 'BLOCKED_LOCAL_GATES'
    elif receipt_state != 'VERIFIED' or not control['readonly_control_ready']:
        line1_state = 'PENDING_LOCAL_RECEIPT_OR_CONTROL'
    elif not stable or not ci_current:
        line1_state = 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE'
    else:
        line1_state = 'VERIFIED_READ_ONLY_OWNER_CONTROL'
    next_action = ('Confirm the owner-approved requirements and order for CH1 Lines 2–5; the transition to Line 2 remains pending.'
                   if inputs_ok else 'Repair the failed or unavailable local gates; do not advance progression.')
    if line1_state == 'PENDING_LOCAL_RECEIPT_OR_CONTROL':
        next_action = 'Validate existing private CH1 read-only evidence separately if available; do not repeat OAuth. Line 2 remains pending owner canon.'
    elif line1_state == 'PENDING_CURRENT_CI_OR_CLEAN_SOURCE':
        next_action = 'Recheck the clean source and exact-head CI with --live. Line 2 remains pending owner canon.'
    return {
        'ok': inputs_ok, 'parent_project': 'ULTIMATE EXTREME GOD-TIER',
        'active': {'project': 'CH1 Unfortunately Human', 'line': 'CH1 Line 1', 'requirement': 'repository receipt lock (read-only)',
                   'season': None, 'episode': None, 'preserved_later_candidate': 'CH2 Toonbaazi S01 EP01 Revision 4 (not active)'},
        'ch1_line_1': {'requirement': 'repository receipt lock', 'state': line1_state,
                       'scope': 'Local owner-attested read-only receipt and control gates combined with exact-head CI; private receipt is ignored, not committed or checked by CI.',
                       'proves_publishing_authority': False},
        'transition_to_line_2': {'state': 'PENDING_OWNER_CANON', 'progression_permitted': False},
        'strict_order': ['CH1 Lines 1–5 in exact order', 'required Laptop line after prior gates', 'CH2 Toonbaazi last', 'Instagram reserved pending owner concept'],
        'current_owner_action': next_action,
        'automatic_resume': 'Re-run this read-only view and applicable gates; complete authorized repository-local work on the first unmet strict-order requirement. Do not infer missing sub-lines or repeat completed work.',
        'verified_scoped_evidence': evidence if receipt_state == 'VERIFIED' else [],
        'pending_external_evidence': ['CH1 Lines 2–5 owner mapping', 'independent backup/restore and exact disk evidence before any wipe consideration', 'CH2 rights, human QC and owner approvals'],
        'blocked': ['CH1 progression beyond mapped proof', 'laptop wipe: BLOCKED_EVIDENCE_INCOMPLETE', 'CH2 execution before prior lines'],
        'unauthorized': ['publishing', 'deletion', 'laptop access', 'remote shell', 'persistence', 'external mutation', 'trading or finance access'],
        'designed_not_deployed': ['VAJRA'], 'reserved': ['Instagram'], 'rejected': ['voice-06 through voice-11'],
        'source_commit': head, 'branch': branch if branch else 'DETACHED_OR_UNKNOWN',
        'nonignored_worktree': ('CLEAN' if status == '' else 'DIRTY' if status is not None else 'UNKNOWN'),
        'ci': {'latest_recorded_commit': recorded, 'latest_recorded_run': ledger.get('latest_recorded_ci_run_id') if ledger else None,
               'recorded_result': ledger.get('latest_recorded_ci_result') if ledger else None,
               'observed_at_utc': ledger.get('latest_recorded_ci_observed_at_utc') if ledger else None,
               'recorded_unit_tests_passed': ledger.get('latest_recorded_unit_tests_passed') if ledger else None,
               'recorded_isolated_checks_passed': ledger.get('latest_recorded_isolated_checks_passed') if ledger else None,
               'recorded_isolated_checks_total': ledger.get('latest_recorded_isolated_checks_total') if ledger else None,
               'applies_to_current_commit': bool(head and head == recorded and status == ''),
               'live_github_ci': observed_ci['state'] if observed_ci else 'NOT_OBSERVED',
               'live_ci_source': ('MAIN_PUSH_AUDIT' if main_audit else 'OPEN_PR_CHECKS' if observed_pr else 'NOT_OBSERVED'),
               'live_ci_run': main_audit if main_audit else None,
               'live_ci_applies_to_worktree': bool(ci_current and stable)},
        'audit': {'canon_gate': 'PASS' if canon else 'BLOCKED', 'progression_gate': 'PASS' if progression else 'BLOCKED',
                  'snapshot_budget': 'PASS' if budget else 'BLOCKED', 'wipe_gate': 'BLOCKED_EVIDENCE_INCOMPLETE' if wipe and wipe.get('state') == 'BLOCKED_EVIDENCE_INCOMPLETE' else 'BLOCKED',
                  'private_receipt': receipt_state, 'private_paths_tracked': 'NO_KNOWN_PRIVATE_PATHS' if private_paths == '' else 'BLOCKED_OR_UNAVAILABLE',
                  'full_test_suite': 'NOT_RUN_BY_THIS_VIEW', 'ci_private_evidence': 'PENDING_PRIVATE_EVIDENCE'},
        'pull_request': observed_pr if observed_pr else {'state': 'NOT_APPLICABLE_ON_MAIN' if branch == 'main' and live else 'NOT_OBSERVED', 'url': None},
        'archive_provenance': archive if archive else {'state': 'BLOCKED'},
        'limitations': ['Live PR/CI is queried only with --live. Main requires a successful exact-current-main push audit; a merged PR result is not substituted for it. Historical ledger claims are not authentication; this view never mutates external state.',
                        'CI cannot observe private receipts. Green tests never authorize publication or wipe.',
                        'Line 1 is the repository receipt lock; Lines 2–5 definitions remain pending owner canon. The seven-parent-line contract is not that mapping.',
                        'No score, platform UI control, cloud mutation or proof of restored backup is implied.'],
    }


def continuity_export(report):
    if not report['ok']:
        return {'ok': False, 'failure': 'local gate blocked; do not export unsupported continuity'}
    try:
        registry_path = ROOT / 'config/canon-continuity-registry.json'
        if registry_path.is_symlink() or registry_path.stat().st_size > 200_000:
            raise ValueError('unsafe registry')
        registry = json.loads(registry_path.read_text(encoding='utf-8'))
        baseline = registry['entries']
        encoded = json.dumps(baseline, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
        if hashlib.sha256(encoded).hexdigest() != 'f47d8d013f95291bdbb55d914f228fc3ee3929403f134de3abf1b3db2d0f4960':
            raise ValueError('baseline changed')
        # Future proposals are summarized without free-text or owner-private content.
        future = [{key: row[key] for key in ('id', 'category', 'status')} for row in registry['future_intake']]
        if len(future) > 500 or any(not all(isinstance(row[key], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', row[key]) for key in row) for row in future):
            raise ValueError('unsafe future metadata')
        return {'ok': True, 'format': 'OWNER_CONTINUITY_EXPORT_V1', 'status': report,
                'canon_baseline': registry['entries'], 'future_proposals': future,
                'owner_rules': ['Follow strict order; do not repeat completed work.', 'Owner alone selects voices.',
                                'No trading/finance access, credentials, device access, publishing, deletion or external mutation.',
                                'Drive is storage, not an authority or command mailbox.'],
                'truth': 'Bounded derived export, not authorization. Verify current branch, PR, CI and private evidence on resume.'}
    except (OSError, ValueError, TypeError, KeyError):
        return {'ok': False, 'failure': 'continuity input unavailable'}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(); mode.add_argument('--json', action='store_true'); mode.add_argument('--continuity-export', action='store_true')
    parser.add_argument('--live', action='store_true', help='read-only GitHub PR/CI lookup for the current branch')
    args = parser.parse_args()
    report = build(live=args.live)
    if args.continuity_export:
        export = continuity_export(report); print(json.dumps(export, indent=2, ensure_ascii=False)); return 0 if export['ok'] else 1
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print('ULTIMATE EXTREME GOD-TIER — Owner control (read-only)')
        print('Active: CH1 Unfortunately Human / Line 1: ' + report['ch1_line_1']['state'])
        print('Line 2 transition: PENDING_OWNER_CANON; progression is paused.')
        print('Owner action: ' + report['current_owner_action'])
        print('Next automatic step: ' + report['automatic_resume'])
        print('Source:', report['source_commit'], '| worktree:', report['nonignored_worktree'])
        print('CI:', report['ci']['recorded_result'], '| live CI:', report['ci']['live_github_ci'])
        print('Pending: Lines 2–5 owner mapping. Blocked: wipe and downstream progression.')
        print('Unauthorized: publishing, deletion, laptop access, persistence, external mutation and finance access.')
        print('\nEvidence and limitations:')
        print(json.dumps({k: report[k] for k in ('audit', 'ci', 'verified_scoped_evidence', 'archive_provenance', 'limitations')}, indent=2, ensure_ascii=False))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
