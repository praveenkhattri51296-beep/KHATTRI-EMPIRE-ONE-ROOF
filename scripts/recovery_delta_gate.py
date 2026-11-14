#!/usr/bin/env python3
"""Fail-closed PR delta metadata gate; no protected receipt or Git history.

A PR base/head changed-path list is not a backup-to-HEAD recovery delta. This
module reports that narrower scope explicitly and never asserts that a backup,
restore, or historical relationship was verified. Checkout authorization is
not yet supplied by this metadata-only gate, so the overall gate remains
blocked even when its PR metadata portion succeeds.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

try:
    from scripts import pr_change_metadata as metadata
except ModuleNotFoundError:
    import pr_change_metadata as metadata

ROOT = Path(__file__).resolve().parents[1]
# Exact, known source paths only. This is a conservative changed-path policy,
# not an exhaustive checkout allowlist or an authorization to read a blob.
REVIEWED_PR_CHANGE_PATHS = frozenset({
    '.github/workflows/control-plane.yml',
    'config/recovery-delta-contract.json',
    'config/reviewed-source-allowlist.json',
    'docs/CONTINUE-HERE.md',
    'scripts/git_transport_preflight.py',
    'scripts/pr_change_metadata.py',
    'scripts/protected_checkout_scope.py',
    'scripts/recovery_delta_gate.py',
    'scripts/resume_ledger_gate.py',
    'scripts/reviewed_checkout.py',
    'scripts/validate_project.py',
    'tests/test_ci_checkout_scope.py',
    'tests/test_git_transport_preflight.py',
    'tests/test_pr_change_metadata.py',
    'tests/test_protected_checkout_scope.py',
    'tests/test_recovery_delta_gate.py',
    'tests/test_resume_ledger_gate.py',
    'tests/test_reviewed_checkout.py',
    'tests/test_validate_project.py',
})


def evaluate(root: Path = ROOT) -> dict:
    report = {
        'ok': False,
        'state': 'BLOCKED',
        'scope': 'EXACT_PR_CHANGED_PATH_METADATA_ONLY',
        'pr_changed_path_metadata_verified': False,
        'exact_base_head_comparison_verified': False,
        'upstream_changed_paths_complete': False,
        'changed_tracked_paths': None,
        'checkout_authorized': False,
        'historical_areas_inspected': False,
        'historical_backup_delta_verified': False,
        'protected_receipt_read': False,
        'protected_drive_read': False,
        'backup_refresh_performed': False,
        'full_disaster_recovery_proven': False,
        'paths_or_contents_disclosed': False,
        'platform_managed_logs': 'NOT_VERIFIED_PLATFORM_MANAGED',
        'blocker': 'PR_METADATA_UNAVAILABLE_OR_UNVERIFIED',
    }
    try:
        identity = metadata.identity_from_event_env(os.environ)
        token = os.environ.get('GITHUB_TOKEN') or os.environ.get('GH_TOKEN') or ''
        fetch_page = metadata.github_page_fetcher(identity, token)
        summary = metadata.verify_exact_head_metadata(Path(root), identity, fetch_page, REVIEWED_PR_CHANGE_PATHS)
        report['pr_changed_path_metadata_verified'] = True
        report['changed_tracked_paths'] = summary.changed_count
        # The currently available checks explicitly do not authorize checkout
        # or verify the excluded protected backup evidence. Never turn this
        # narrower metadata success into an overall recovery-gate pass.
        report['blocker'] = 'CHECKOUT_NOT_AUTHORIZED'
    except (OSError, metadata.MetadataError, ValueError):
        pass
    return report


def main() -> int:
    report = evaluate()
    print(json.dumps(report, sort_keys=True))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
