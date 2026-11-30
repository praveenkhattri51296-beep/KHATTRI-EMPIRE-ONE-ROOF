#!/usr/bin/env python3
"""Validate a bounded non-secret, append-only historical checkpoint ledger."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import UTC, _read as _read_evidence, _recheck_file_stamps

LEDGER = ROOT / 'state/agent-resume-ledger.json'
MAX_BYTES = 200_000
MAX_ENTRIES = 1_000
SHA = re.compile(r'^[0-9a-f]{40}$')
DIGEST = re.compile(r'^[0-9a-f]{64}$')
ENTRY_KEYS = {'source_commit', 'ci_run_id', 'ci_result', 'ci_observed_at_utc', 'unit_tests_passed',
              'isolated_checks_passed', 'isolated_checks_total', 'next_requirement', 'previous_digest', 'digest'}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON object member')
        result[key] = value
    return result


def entry_digest(entry):
    body = {key: value for key, value in entry.items() if key != 'digest'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def _ancestor(older: str, newer: str, root: Path, deadline: float) -> bool:
    try:
        from scripts.safe_improvement_runner import _task_environment
    except ModuleNotFoundError:
        from safe_improvement_runner import _task_environment
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError('resume history time budget exhausted')
    return subprocess.run(['git', 'merge-base', '--is-ancestor', older, newer], cwd=root,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, env=_task_environment(),
                          timeout=min(2, remaining)).returncode == 0


def evaluate(path: Path = LEDGER, root: Path = ROOT, now: datetime | None = None):
    deadline = time.monotonic() + 10
    failures = []
    entries = []
    try:
        # Reuse the bounded descriptor/ancestor/identity checks used for local
        # release evidence; a valid digest chain does not make linked input safe.
        path = path.absolute()
        raw, observed = _read_evidence(path, MAX_BYTES)
        ledger = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
        if not isinstance(ledger, dict) or set(ledger) != {'version', 'checkpoints'} or type(ledger['version']) is not int or ledger['version'] != 1:
            raise ValueError('invalid ledger')
        entries = ledger['checkpoints']
        if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ENTRIES:
            raise ValueError('invalid checkpoint count')
        prior = '0' * 64
        seen_commits = set(); seen_runs = set(); last_timestamp = None; last_commit = None
        now = now or datetime.now(timezone.utc)
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
                raise ValueError('invalid checkpoint fields')
            sha = entry['source_commit']; run_id = entry['ci_run_id']; digest = entry['digest']
            if not isinstance(sha, str) or not SHA.fullmatch(sha) or type(run_id) is not int or run_id <= 0:
                raise ValueError('invalid checkpoint identifiers')
            if sha in seen_commits or run_id in seen_runs:
                raise ValueError('duplicate checkpoint')
            if entry['ci_result'] != 'success' or entry['next_requirement'] != 'CH1_SUBLINE_MAPPING_PENDING':
                raise ValueError('invalid checkpoint state')
            if any(type(entry[key]) is not int or entry[key] <= 0 for key in ('unit_tests_passed', 'isolated_checks_passed', 'isolated_checks_total')) or entry['isolated_checks_passed'] != entry['isolated_checks_total']:
                raise ValueError('invalid validation counts')
            if entry['previous_digest'] != prior or not isinstance(digest, str) or not DIGEST.fullmatch(digest) or digest != entry_digest(entry):
                raise ValueError('invalid checkpoint digest chain')
            if (not isinstance(entry['ci_observed_at_utc'], str)
                    or len(entry['ci_observed_at_utc']) > 40
                    or UTC.fullmatch(entry['ci_observed_at_utc']) is None):
                raise ValueError('invalid checkpoint timestamp')
            timestamp = datetime.fromisoformat(entry['ci_observed_at_utc'].replace('Z', '+00:00'))
            if timestamp.tzinfo is None or timestamp > now or (last_timestamp is not None and timestamp <= last_timestamp):
                raise ValueError('invalid checkpoint timestamp')
            if not _ancestor(sha, 'HEAD', root, deadline):
                raise ValueError('checkpoint source commit unavailable or not an ancestor')
            if last_commit is not None and not _ancestor(last_commit, sha, root, deadline):
                raise ValueError('checkpoint commits not ordered')
            seen_commits.add(sha); seen_runs.add(run_id); prior = digest; last_timestamp = timestamp; last_commit = sha
        _recheck_file_stamps([(path, observed)])
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, subprocess.TimeoutExpired):
        failures.append('resume ledger missing, malformed, ambiguous, inconsistent or not an ancestor of HEAD')
    latest = entries[-1] if not failures else None
    report = {
        'ok': not failures, 'checkpoint_count': len(entries) if not failures else None,
        'latest_recorded_commit': latest['source_commit'] if latest else None,
        'latest_recorded_ci_run_id': latest['ci_run_id'] if latest else None,
        'latest_recorded_ci_result': 'RECORDED_SUCCESS_NOT_LIVE_VERIFIED' if latest else None,
        'latest_recorded_ci_observed_at_utc': latest['ci_observed_at_utc'] if latest else None,
        'latest_recorded_unit_tests_passed': latest['unit_tests_passed'] if latest else None,
        'latest_recorded_isolated_checks_passed': latest['isolated_checks_passed'] if latest else None,
        'latest_recorded_isolated_checks_total': latest['isolated_checks_total'] if latest else None,
        'next_requirement': latest['next_requirement'] if latest else None,
        'failures': failures,
        'truth': 'Historical operator-recorded checkpoint only. Digest chaining detects accidental changes but not forgery or removal of a valid suffix. Recheck current HEAD, CI, private evidence and all gates before resuming; no authorization or external outcome is inferred.',
    }
    return report, failures


def main():
    report, failures = evaluate()
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
