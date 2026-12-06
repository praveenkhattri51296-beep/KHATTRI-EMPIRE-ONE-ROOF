#!/usr/bin/env python3
"""Validate the canonical continuity index against existing authority, without activating work."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import _read as _read_bounded, _object as _strict_object
REGISTRY = ROOT / 'config/canon-continuity-registry.json'
BASELINE_COUNT = 14
BASELINE_SHA256 = '4641cdafade9c99bc316fea6aef3cab4059ffab2cb6108b73ecb10dda616cc25'
MAX_BYTES = 200_000
MAX_FUTURE = 500
FUTURE_STATES = {'DRAFT', 'OWNER_PROPOSED', 'PENDING_OWNER_APPROVAL', 'SUPERSEDED', 'REJECTED', 'RESERVED', 'NOT_AUTHORIZED'}
FUTURE_CATEGORIES = {'series', 'season', 'episode', 'character', 'voice', 'script', 'revision', 'visual_reference', 'continuity_rule', 'rejected_concept', 'reserved_concept', 'rights_status', 'human_qc_status'}
FUTURE_KEYS = {'id', 'category', 'statement', 'status', 'source', 'version', 'owner_approval_required_for_change', 'supersession_history', 'affected_scope'}
PRIVATE_PATTERNS = re.compile(r'(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[a-z0-9_]{20,}|ya29\.[a-z0-9_-]{20,}|AIza[a-z0-9_-]{30,}|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|UC[a-zA-Z0-9_-]{22})')


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate member')
        result[key] = value
    return result


def read_json(path):
    # Reuse existing bounded descriptor/ancestor/identity checks rather than
    # following linked idea inputs or reading unbounded growth after stat.
    raw, _ = _read_bounded(path.absolute(), MAX_BYTES)
    return _strict_object(raw)


def check_history(root, current):
    """All committed versions must be prefixes of current intake, including merged branches."""
    from scripts.safe_improvement_runner import _task_environment
    deadline = time.monotonic() + 10
    env = _task_environment()

    def git(*args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('canon history time budget exhausted')
        return subprocess.run(['git', *args], cwd=root, stdin=subprocess.DEVNULL,
                              capture_output=True, check=True, env=env,
                              timeout=min(10, remaining)).stdout

    rel = 'config/canon-continuity-registry.json'
    shallow = git('rev-parse', '--is-shallow-repository').strip()
    if shallow != b'false':
        raise ValueError('complete history required')
    commits = git('log', '--full-history', '--format=%H', '--max-count=101',
                  'HEAD', '--', rel).decode('ascii').splitlines()
    if len(commits) > 100:
        raise ValueError('history review limit reached')
    for commit in commits:
        obj = commit + ':' + rel
        size = int(git('cat-file', '-s', obj))
        if size > MAX_BYTES:
            raise ValueError('historical registry oversized')
        raw = git('show', obj)
        historical = json.loads(raw, object_pairs_hook=unique)
        previous = historical.get('future_intake')
        if not isinstance(previous, list) or len(previous) > len(current) or current[:len(previous)] != previous:
            raise ValueError('committed future history overwritten')


def evaluate(root: Path = ROOT):
    failures = []
    try:
        registry = read_json(root / 'config/canon-continuity-registry.json')
        if (not isinstance(registry, dict) or set(registry) != {'schema_version', 'baseline_count', 'entries', 'future_intake', 'truth'}
                or type(registry['schema_version']) is not int or registry['schema_version'] != 1
                or type(registry['baseline_count']) is not int or registry['baseline_count'] != BASELINE_COUNT
                or registry['truth'] != 'Read-only index of existing decisions, not authority or activation. Baseline changes require explicit traceable migration; future records do not activate work.'):
            raise ValueError('registry schema')
        entries = registry['entries']; future = registry['future_intake']
        if not isinstance(entries, list) or len(entries) != BASELINE_COUNT or not isinstance(future, list) or len(future) > MAX_FUTURE:
            raise ValueError('registry record count')
        encoded = json.dumps(entries, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
        if hashlib.sha256(encoded).hexdigest() != BASELINE_SHA256:
            raise ValueError('baseline overwritten or reordered')
        ids = {row['id'] for row in entries}
        if len(ids) != BASELINE_COUNT:
            raise ValueError('duplicate baseline id')
        check_history(root, future)
        for row in future:
            if not isinstance(row, dict) or set(row) != FUTURE_KEYS or row['category'] not in FUTURE_CATEGORIES or row['status'] not in FUTURE_STATES:
                raise ValueError('future record schema or unauthorized activation')
            identifier = row['id']
            if not isinstance(identifier, str) or not re.fullmatch(r'FUTURE-[A-Z0-9-]{1,60}', identifier) or identifier in ids:
                raise ValueError('missing or duplicate future id')
            history = row['supersession_history']
            if (row['owner_approval_required_for_change'] is not True or row['source'] != 'OWNER_PROPOSAL_UNVERIFIED'
                    or not isinstance(history, list) or len(history) > 1
                    or any(not isinstance(ref, str) or ref not in ids or not ref.startswith('FUTURE-') for ref in history)
                    or (bool(history) != (row['status'] == 'SUPERSEDED'))):
                raise ValueError('future evidence or supersession invalid')
            ids.add(identifier)
            for key in ('statement', 'version', 'affected_scope'):
                if not isinstance(row[key], str) or not 1 <= len(row[key]) <= 500 or PRIVATE_PATTERNS.search(row[key]):
                    raise ValueError('future field unsafe or invalid')
            if any(re.search(r'(?i)\bvoice-(?:0[6-9]|1[01])\b', row[key]) for key in ('statement', 'version', 'affected_scope')) and row['status'] not in {'REJECTED', 'SUPERSEDED'}:
                raise ValueError('rejected voice reused')
        progression = read_json(root / 'config/strict-line-progression.json')
        selection = read_json(root / 'toonbaazi/production/episodes/tb-s01e01/active-selection.json')
        voices = read_json(root / 'toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json')
        identity = read_json(root / 'config/toonbaazi-channel-lock.json')
        casting = read_json(root / 'toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json')
        if progression['active_line'] != 1 or progression['downstream_execution_paused'] is not True or progression['future_intake']['instagram']['state'] != 'RESERVED_PENDING_OWNER_CONCEPT' or progression['ch2_preservation']['production_revision'] != 4:
            raise ValueError('progression or reserved concept drift')
        if selection['episode'] != 'tb-s01e01' or selection['production_revision'] != 4 or selection['active_script_sha256'] != progression['ch2_preservation']['active_script_sha256']:
            raise ValueError('active revision conflict')
        golu_cast = casting['cast']['GOLU']
        if (voices['roles']['GOLU']['identity_voice_id'] != golu_cast['voice_id']
                or golu_cast['identity_state'] not in {'OWNER_CONFIRMED_LOCKED', 'OWNER_LOCKED_IDENTITY_CONFIRMED'}
                or voices['roles']['GOLU']['exact_take_id'] is not None
                or voices['rejected_voice_ids'] != ['voice-06', 'voice-07', 'voice-08', 'voice-09', 'voice-10', 'voice-11']
                or voices['boundaries']['auto_select_voice'] is not False):
            raise ValueError('voice lock or rejection drift')
        if identity['channel_identity'] != 'Toonbaazi' or identity['production_system_name'] != 'TOONBAAZI ULTIMATE EXTREME GOD TIER' or identity['external_publish_authorized'] is not False:
            raise ValueError('identity or authorization drift')
        for row in entries:
            if not (root / row['source']).is_file():
                raise ValueError('baseline source missing')
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, subprocess.SubprocessError):
        failures.append('canon registry invalid, ambiguous, overwritten, unsafe or inconsistent with existing contracts')
    return {'ok': not failures, 'baseline_count': BASELINE_COUNT if not failures else None,
            'baseline_sha256': BASELINE_SHA256 if not failures else None,
            'future_records': len(future) if not failures else None,
            'future_activation_authorized': False, 'failures': failures,
            'truth': 'Continuity index only. Future entries cannot activate work, prove rights, authorize actions or replace owner approval. Baseline changes require explicit audited migration.'}, failures


def main():
    report, failures = evaluate()
    print(json.dumps(report, indent=2))
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
