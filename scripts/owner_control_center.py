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
        if not isinstance(value, dict) or not re.fullmatch(r'https://github\.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/pull/[0-9]+', value.get('url', '')):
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
    ref_args = ['gh', 'api', 'repos/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/git/ref/heads/main']
    try:
        ref = json.loads(command(ref_args) or 'null')
        if not isinstance(ref, dict) or not isinstance(ref.get('object'), dict) or ref['object'].get('sha') != head:
            return {**unavailable, 'state': 'MAIN_HEAD_MISMATCH'}
        args = ['gh', 'api', '-X', 'GET', 'repos/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/actions/workflows/control-plane.yml/runs',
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
                or not isinstance(run.get('repository'), dict) or run['repository'].get('full_name') != 'praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF'
                or not isinstance(run.get('head_repository'), dict) or run['head_repository'].get('full_name') != 'praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF'
                or run.get('html_url') != 'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/actions/runs/' + str(run['id'])):
            return unavailable
        base = {**unavailable, 'url': run['html_url'], 'run_id': run['id']}
        if run.get('status') != 'completed':
            return {**base, 'state': 'PENDING_MAIN_AUDIT'}
        if run.get('conclusion') != 'success':
            return {**base, 'state': 'BLOCKED_MAIN_AUDIT'}
        detail = json.loads(command(['gh', 'run', 'view', str(run['id']), '--repo',
                                     'praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF', '--json',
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


def build(live=False, live_main_checkpoint=False):
    if live and live_main_checkpoint:
        raise ValueError('choose one live evidence source')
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
    inputs_ok = (all(value is not None for value in (progression, canon, ledger, wipe, budget, archive, control, head, branch, status, private_paths))
                 and private_paths == '' and archive.get('state') == 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED')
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
    checkpoint_audit = live_main(recorded) if live_main_checkpoint and recorded else None
    if live_main_checkpoint and (not isinstance(checkpoint_audit, dict)
                                 or checkpoint_audit.get('head') != recorded
                                 or checkpoint_audit.get('source') != 'MAIN_PUSH_AUDIT'
                                 or checkpoint_audit.get('state') not in {
                                     'UNAVAILABLE', 'MAIN_HEAD_MISMATCH', 'PENDING_MAIN_AUDIT',
                                     'BLOCKED_MAIN_AUDIT', 'REQUIRED_AUDIT_NOT_OBSERVED', 'SUCCESS'}
                                 or (checkpoint_audit.get('state') == 'SUCCESS'
                                     and (type(checkpoint_audit.get('run_id')) is not int
                                          or checkpoint_audit['run_id'] <= 0
                                          or checkpoint_audit.get('url') != 'https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF/actions/runs/' + str(checkpoint_audit['run_id'])))):
        checkpoint_audit = {'state': 'UNAVAILABLE', 'head': recorded, 'source': 'MAIN_PUSH_AUDIT'}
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
        'recorded_main_checkpoint': {
            'state': checkpoint_audit['state'] if checkpoint_audit else 'NOT_OBSERVED',
            'source_commit': recorded,
            'run_id': checkpoint_audit.get('run_id') if checkpoint_audit else None,
            'matches_clean_worktree': bool(checkpoint_audit and checkpoint_audit.get('state') == 'SUCCESS'
                                           and recorded == head and stable),
            'attests_feature_branch_ci': False,
        },
        'audit': {'canon_gate': 'PASS' if canon else 'BLOCKED', 'progression_gate': 'PASS' if progression else 'BLOCKED',
                  'snapshot_budget': 'PASS' if budget else 'BLOCKED', 'wipe_gate': 'BLOCKED_EVIDENCE_INCOMPLETE' if wipe and wipe.get('state') == 'BLOCKED_EVIDENCE_INCOMPLETE' else 'BLOCKED',
                  'private_receipt': receipt_state, 'private_paths_tracked': 'NO_KNOWN_PRIVATE_PATHS' if private_paths == '' else 'BLOCKED_OR_UNAVAILABLE',
                  'full_test_suite': 'NOT_RUN_BY_THIS_VIEW', 'ci_private_evidence': 'PENDING_PRIVATE_EVIDENCE'},
        'pull_request': observed_pr if observed_pr else {'state': 'NOT_APPLICABLE_ON_MAIN' if branch == 'main' and live else 'NOT_OBSERVED', 'url': None},
        'archive_provenance': {'ok': True, 'state': 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED',
                               'restore_verified': False} if archive and archive.get('state') == 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED'
                              else {'ok': False, 'state': 'BLOCKED'},
        'limitations': ['Current-source PR/CI is queried only with --live. --live-main-checkpoint separately checks the ledger commit against the current remote main and never attests feature-branch CI. A merged PR result is not substituted for the exact-main push audit. Historical ledger claims are not authentication; this view never mutates external state.',
                        'CI cannot observe private receipts. Green tests never authorize publication or wipe.',
                        'Line 1 is the repository receipt lock; Lines 2–5 definitions remain pending owner canon. The seven-parent-line contract is not that mapping.',
                        'No score, platform UI control, cloud mutation or proof of restored backup is implied.'],
    }


def export_commit_abbrev(value):
    """Export a short locator only if it uniquely resolves to the exact commit."""
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('invalid commit')
    prefix = value[:12]
    if command(['git', 'rev-parse', '--verify', prefix + '^{commit}']) != value:
        raise ValueError('commit abbreviation is ambiguous or unavailable')
    return prefix


def export_status(report):
    """Project the owner view to fixed, non-private fields instead of copying it wholesale."""
    def choice(value, allowed):
        if value not in allowed:
            raise ValueError('unexpected status')
        return value
    def count(value):
        if value is None:
            return None
        if type(value) is not int or not 0 < value < 10**16:
            raise ValueError('invalid count')
        return value
    def boolean(value):
        if type(value) is not bool:
            raise ValueError('invalid boolean')
        return value

    ci, checkpoint, audit = report['ci'], report['recorded_main_checkpoint'], report['audit']
    line, transition = report['ch1_line_1'], report['transition_to_line_2']
    if (line.get('proves_publishing_authority') is not False
            or transition.get('state') != 'PENDING_OWNER_CANON' or transition.get('progression_permitted') is not False
            or report['archive_provenance'].get('state') != 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED'):
        raise ValueError('unsafe continuity state')
    for key in ('canon_gate', 'progression_gate', 'snapshot_budget'):
        if audit.get(key) != 'PASS':
            raise ValueError('local gate blocked')
    if (audit.get('wipe_gate') != 'BLOCKED_EVIDENCE_INCOMPLETE'
            or audit.get('private_paths_tracked') != 'NO_KNOWN_PRIVATE_PATHS'
            or audit.get('full_test_suite') != 'NOT_RUN_BY_THIS_VIEW'
            or audit.get('ci_private_evidence') != 'PENDING_PRIVATE_EVIDENCE'):
        raise ValueError('unsafe audit boundary')
    states = {'NOT_OBSERVED', 'UNAVAILABLE', 'PENDING', 'BLOCKED', 'SUCCESS', 'REQUIRED_AUDIT_NOT_OBSERVED',
              'HEAD_OR_PR_MISMATCH', 'MAIN_HEAD_MISMATCH', 'PENDING_MAIN_AUDIT', 'BLOCKED_MAIN_AUDIT'}
    main_state = choice(checkpoint['state'], states)
    if checkpoint.get('attests_feature_branch_ci') is not False:
        raise ValueError('main audit cannot attest branch CI')
    if checkpoint.get('source_commit') != ci.get('latest_recorded_commit'):
        raise ValueError('checkpoint differs from ledger')
    if main_state == 'SUCCESS' and count(checkpoint.get('run_id')) is None:
        raise ValueError('main audit run unavailable')
    current_ci = boolean(ci['live_ci_applies_to_worktree'])
    checkpoint_matches = boolean(checkpoint['matches_clean_worktree'])
    if (current_ci and (ci.get('live_github_ci') != 'SUCCESS' or report['nonignored_worktree'] != 'CLEAN')
            or checkpoint_matches and (main_state != 'SUCCESS' or checkpoint['source_commit'] != report['source_commit']
                                       or report['nonignored_worktree'] != 'CLEAN')
            or line.get('state') == 'VERIFIED_READ_ONLY_OWNER_CONTROL'
            and (audit.get('private_receipt') != 'VERIFIED' or not current_ci)):
        raise ValueError('continuity claims exceed verified evidence')
    passed, total = ci.get('recorded_isolated_checks_passed'), ci.get('recorded_isolated_checks_total')
    if passed != total:
        raise ValueError('incomplete recorded isolated checks')
    return {
        'source_commit_abbrev': export_commit_abbrev(report['source_commit']),
        'worktree': choice(report['nonignored_worktree'], {'CLEAN', 'DIRTY', 'UNKNOWN'}),
        'active_line': 'CH1_LINE_1',
        'ch1_line_1_state': choice(line['state'], {'PENDING_LOCAL_RECEIPT_OR_CONTROL',
                                                  'PENDING_CURRENT_CI_OR_CLEAN_SOURCE',
                                                  'VERIFIED_READ_ONLY_OWNER_CONTROL'}),
        'line_2_state': 'PENDING_OWNER_CANON', 'line_2_permitted': False,
        'ci': {
            'latest_recorded_commit_abbrev': export_commit_abbrev(ci['latest_recorded_commit']),
            'latest_recorded_run': count(ci['latest_recorded_run']),
            'recorded_result': choice(ci['recorded_result'], {'RECORDED_SUCCESS_NOT_LIVE_VERIFIED'}),
            'recorded_unit_tests_passed': count(ci['recorded_unit_tests_passed']),
            'recorded_isolated_checks_passed': count(ci['recorded_isolated_checks_passed']),
            'recorded_isolated_checks_total': count(ci['recorded_isolated_checks_total']),
            'live_github_ci': choice(ci['live_github_ci'], states),
            'live_ci_source': choice(ci['live_ci_source'], {'MAIN_PUSH_AUDIT', 'OPEN_PR_CHECKS', 'NOT_OBSERVED'}),
            'live_ci_applies_to_worktree': boolean(ci['live_ci_applies_to_worktree']),
        },
        'recorded_main_checkpoint': {
            'state': main_state,
            'source_commit_abbrev': export_commit_abbrev(checkpoint['source_commit']),
            'run_id': count(checkpoint['run_id']),
            'matches_clean_worktree': boolean(checkpoint['matches_clean_worktree']),
            'attests_feature_branch_ci': False,
        },
        'audit': {'canon_gate': 'PASS', 'progression_gate': 'PASS', 'snapshot_budget': 'PASS',
                  'wipe_gate': 'BLOCKED_EVIDENCE_INCOMPLETE',
                  'private_receipt': choice(audit['private_receipt'], {'VERIFIED', 'PENDING_EXTERNAL_EVIDENCE'}),
                  'private_paths_tracked': 'NO_KNOWN_PRIVATE_PATHS', 'full_test_suite': 'NOT_RUN_BY_THIS_VIEW',
                  'ci_private_evidence': 'PENDING_PRIVATE_EVIDENCE'},
        'archive_provenance_state': 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED',
    }


def continuity_export(report):
    if not isinstance(report, dict) or report.get('ok') is not True:
        return {'ok': False, 'failure': 'local gate blocked; do not export unsupported continuity'}
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate continuity key')
            result[key] = value
        return result
    try:
        registry_path = ROOT / 'config/canon-continuity-registry.json'
        if registry_path.is_symlink() or registry_path.stat().st_size > 200_000:
            raise ValueError('unsafe registry')
        registry = json.loads(registry_path.read_text(encoding='utf-8'), object_pairs_hook=unique_pairs)
        baseline = registry['entries']
        encoded = json.dumps(baseline, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
        if hashlib.sha256(encoded).hexdigest() != '4641cdafade9c99bc316fea6aef3cab4059ffab2cb6108b73ecb10dda616cc25':
            raise ValueError('baseline changed')
        # Keep the pinned canon's reviewed identifiers, but no free text, paths,
        # archive IDs/hashes, private evidence details, or future proposal values.
        identifiers = [{key: row[key] for key in ('id', 'category', 'status')} for row in baseline]
        future = registry['future_intake']
        if not isinstance(future, list) or len(future) > 500 or len(identifiers) > 500:
            raise ValueError('unsafe continuity metadata')
        future_metadata = [{key: row[key] for key in ('id', 'category', 'status')} for row in future]
        if any(not all(isinstance(row[key], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', row[key]) for key in row)
               for row in identifiers + future_metadata):
            raise ValueError('unsafe continuity metadata')
        return {'ok': True, 'format': 'OWNER_CONTINUITY_EXPORT_V2', 'status': export_status(report),
                'canon_baseline': identifiers, 'future_proposal_count': len(future),
                'owner_rules': ['Follow strict order; do not repeat completed work.',
                                'A missing private receipt in a fresh clone is not a reason to repeat OAuth.',
                                'Owner alone selects voices.',
                                'No trading/finance access, credentials, device access, publishing, deletion or external mutation.',
                                'Drive is storage, not an authority or command mailbox.'],
                'truth': 'Derived export, not authorization or restore proof. Commit prefixes are unique in this clone at export time; resolve and compare them with the ledger and live audit on resume.'}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {'ok': False, 'failure': 'continuity input unavailable'}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(); mode.add_argument('--json', action='store_true'); mode.add_argument('--continuity-export', action='store_true')
    evidence_mode = parser.add_mutually_exclusive_group()
    evidence_mode.add_argument('--live', action='store_true', help='read-only GitHub PR/CI lookup for the current branch')
    evidence_mode.add_argument('--live-main-checkpoint', action='store_true',
                               help='read-only exact-main audit of the latest recorded ledger checkpoint; never substitutes for branch CI')
    args = parser.parse_args()
    report = build(live=args.live, live_main_checkpoint=args.live_main_checkpoint)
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
