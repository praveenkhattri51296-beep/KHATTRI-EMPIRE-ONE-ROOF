#!/usr/bin/env python3
"""Read-only owner-facing view of existing gates; never performs external actions."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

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


def build():
    progression = gate('strict_line_progression_gate.py')
    canon = gate('canon_continuity_gate.py')
    ledger = gate('resume_ledger_gate.py')
    wipe = gate('laptop_wipe_readiness_gate.py')
    budget = gate('snapshot_budget_gate.py')
    head = command(['git', 'rev-parse', '--verify', 'HEAD'])
    status = command(['git', 'status', '--porcelain', '--untracked-files=normal'])
    private_paths = command(['git', 'ls-files', '--', 'state/ch1-independent-channel-pin.json',
                             'state/ch1-owner-control-receipt.json', 'state/laptop-wipe-readiness-evidence.json',
                             'google_drive/ch1-owner-control-receipt-backup.txt'])
    inputs_ok = all(value is not None for value in (progression, canon, ledger, wipe, budget, head, status, private_paths)) and private_paths == ''
    mapping = progression.get('ch1_subline_mapping') if progression else None
    if (not head or not re.fullmatch(r'[0-9a-f]{40}', head) or not progression or progression.get('active_line') != 1
            or progression.get('line_2_active') is not False or not isinstance(mapping, dict) or mapping.get('state') != 'BLOCKED'
            or not wipe or wipe.get('state') != 'BLOCKED_EVIDENCE_INCOMPLETE'
            or wipe.get('wipe_authorized') is not False or wipe.get('wipe_capability_present') is not False):
        inputs_ok = False
    evidence = progression.get('derived_evidence', []) if progression else []
    receipt_state = evidence[0].get('state') if isinstance(evidence, list) and len(evidence) == 1 and isinstance(evidence[0], dict) else 'BLOCKED'
    if receipt_state not in ('VERIFIED', 'PENDING_EXTERNAL_EVIDENCE'):
        receipt_state = 'BLOCKED'; inputs_ok = False
    recorded = ledger.get('latest_recorded_commit') if ledger else None
    next_action = ('Confirm the exact requirements for CH1 Lines 1–5, including whether Line 2 means the old-agent conflict/shutdown audit; do not advance until mapped.'
                   if inputs_ok else 'Repair the failed or unavailable local gates; do not advance progression.')
    if receipt_state == 'PENDING_EXTERNAL_EVIDENCE' and inputs_ok:
        next_action = 'Validate existing private CH1 read-only evidence separately if available; do not repeat OAuth. Then confirm the exact CH1 Lines 1–5 mapping.'
    return {
        'ok': inputs_ok, 'parent_project': 'ULTIMATE EXTREME GOD-TIER',
        'active': {'project': 'CH1 Unfortunately Human', 'line': 'CH1 Line 1', 'requirement': 'CH1 sub-line mapping and read-only evidence',
                   'season': None, 'episode': None, 'preserved_later_candidate': 'CH2 Toonbaazi S01 EP01 Revision 4 (not active)'},
        'strict_order': ['CH1 Lines 1–5 in exact order', 'required Laptop line after prior gates', 'CH2 Toonbaazi last', 'Instagram reserved pending owner concept'],
        'current_owner_action': next_action,
        'automatic_resume': 'Re-run this read-only view and applicable gates; complete authorized repository-local work on the first unmet strict-order requirement. Do not infer missing sub-lines or repeat completed work.',
        'verified_scoped_evidence': evidence if receipt_state == 'VERIFIED' else [],
        'pending_external_evidence': ['CH1 Lines 1–5 owner mapping', 'independent backup/restore and exact disk evidence before any wipe consideration', 'CH2 rights, human QC and owner approvals'],
        'blocked': ['CH1 progression beyond mapped proof', 'laptop wipe: BLOCKED_EVIDENCE_INCOMPLETE', 'CH2 execution before prior lines'],
        'unauthorized': ['publishing', 'deletion', 'laptop access', 'remote shell', 'persistence', 'external mutation', 'trading or finance access'],
        'designed_not_deployed': ['VAJRA'], 'reserved': ['Instagram'], 'rejected': ['voice-06 through voice-11'],
        'source_commit': head, 'nonignored_worktree': ('CLEAN' if status == '' else 'DIRTY' if status is not None else 'UNKNOWN'),
        'ci': {'latest_recorded_commit': recorded, 'latest_recorded_run': ledger.get('latest_recorded_ci_run_id') if ledger else None,
               'recorded_result': ledger.get('latest_recorded_ci_result') if ledger else None,
               'observed_at_utc': ledger.get('latest_recorded_ci_observed_at_utc') if ledger else None,
               'recorded_unit_tests_passed': ledger.get('latest_recorded_unit_tests_passed') if ledger else None,
               'recorded_isolated_checks_passed': ledger.get('latest_recorded_isolated_checks_passed') if ledger else None,
               'recorded_isolated_checks_total': ledger.get('latest_recorded_isolated_checks_total') if ledger else None,
               'applies_to_current_commit': bool(head and head == recorded and status == ''), 'live_github_ci': 'NOT_OBSERVED'},
        'audit': {'canon_gate': 'PASS' if canon else 'BLOCKED', 'progression_gate': 'PASS' if progression else 'BLOCKED',
                  'snapshot_budget': 'PASS' if budget else 'BLOCKED', 'wipe_gate': 'BLOCKED_EVIDENCE_INCOMPLETE' if wipe and wipe.get('state') == 'BLOCKED_EVIDENCE_INCOMPLETE' else 'BLOCKED',
                  'private_receipt': receipt_state, 'private_paths_tracked': 'NO_KNOWN_PRIVATE_PATHS' if private_paths == '' else 'BLOCKED_OR_UNAVAILABLE',
                  'full_test_suite': 'NOT_RUN_BY_THIS_VIEW', 'ci_private_evidence': 'PENDING_PRIVATE_EVIDENCE'},
        'pull_request': 'NOT_OBSERVED_BY_THIS_VIEW; query the current branch PR independently',
        'archive_provenance': {'source': 'state/google-drive-owner-vault-backup-2026-11-13.json', 'scope': 'historical tracked repository snapshot; read the receipt for its commit, package hash and manifest name; not a current backup proof'},
        'limitations': ['This view does not query live CI or mutate state. Historical ledger claims are not authentication.',
                        'CI cannot observe private receipts. Green tests never authorize publication or wipe.',
                        'CH1 sub-line definitions are not present in the seven-parent-line contract.',
                        'No score, platform UI control, cloud mutation or proof of restored backup is implied.'],
    }


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--json', action='store_true'); args = parser.parse_args()
    report = build()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print('ULTIMATE EXTREME GOD-TIER — Owner control (read-only)')
        print('Active: CH1 Unfortunately Human / Line 1; sub-line mapping BLOCKED')
        print('Owner action: ' + report['current_owner_action'])
        print('Next automatic step: ' + report['automatic_resume'])
        print('Source:', report['source_commit'], '| worktree:', report['nonignored_worktree'])
        print('CI:', report['ci']['recorded_result'], '| live CI not observed')
        print('Pending: CH1 mapping and scoped evidence. Blocked: wipe and downstream progression.')
        print('Unauthorized: publishing, deletion, laptop access, persistence, external mutation and finance access.')
        print('\nEvidence and limitations:')
        print(json.dumps({k: report[k] for k in ('audit', 'ci', 'verified_scoped_evidence', 'archive_provenance', 'limitations')}, indent=2, ensure_ascii=False))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
