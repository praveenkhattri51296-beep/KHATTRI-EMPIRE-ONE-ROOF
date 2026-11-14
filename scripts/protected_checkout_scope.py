#!/usr/bin/env python3
"""Current-tree metadata preflight; this does not authorize a checkout.

This check considers only current-tree metadata. It excludes the identified
protected paths and packages whose classification remains uncertain. A baseline
path-set digest detects later changes but does not establish that its members
have been reviewed. Current-tree alias checks cannot rule out historical aliases.
This module does not inspect historical trees or read blobs and does not perform
or authorize a clone, fetch, checkout, or restore.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import selectors
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRANDING_STATUS = 'PROTECTED_UNVERIFIED'
PATH_SET_COMMITMENT = '973daadab9a5a9ffad8cd50e05d53e1f772b4b218427c8ffed605ec6b51b8849'
PROTECTED_PATHS = frozenset({
    'personal-vault/Owner-Secure-Vault-v2.zip',
    'personal-vault/PACKAGE-SHA256.txt',
    'owner-control-center/Owner-Secure-Control-Center-v1.9.zip',
    'owner-control-center/PACKAGE-SHA256.txt',
    'owner-safe-archive/Owner-Safe-Archive-v1.zip',
    'owner-safe-archive/ARCHIVE-MANIFEST-SHA256.json',
    'owner-safe-archive/PACKAGE-SHA256.txt',
    'state/google-drive-owner-safe-archive-2026-11-13.json',
    'state/google-drive-owner-vault-backup-2026-11-13.json',
    'state/restore-receipt.json',
    'state/tracked-archive-provenance-2026-11-13.json',
    'channel1-dark-v3/branding/unfortunately-human-branding-pack.zip',
    'channel1-dark-v3/branding/SHA256SUMS.txt',
})
# Reconstructing these packages from source was not an owner classification or
# a security attestation. Their ZIPs and manifests remain excluded until the
# owner explicitly establishes that they are non-protected.
UNVERIFIED_PACKAGE_PATHS = frozenset({
    'bridge/ch1-policy-diagnostic/UnfortunatelyHuman-Policy-Diagnostic-v1.zip',
    'bridge/ch1-policy-diagnostic/PACKAGE-SHA256.txt',
    'bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip',
    'bridge/ch1-verifier-v10/PACKAGE-SHA256.txt',
    'bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip',
    'bridge/ch1-verifier/PACKAGE-SHA256.txt',
    'owner-guardian/Owner-Guardian-v4.zip',
    'owner-guardian/PACKAGE-SHA256.txt',
    'owner-guardian/SHA256SUMS.txt',
})
EXCLUDED_PATHS = PROTECTED_PATHS | UNVERIFIED_PACKAGE_PATHS
EXPECTED_ARCHIVES = frozenset(path for path in EXCLUDED_PATHS if path.lower().endswith('.zip'))
ARCHIVE_SUFFIXES = ('.zip', '.tar', '.tar.gz', '.tgz', '.7z', '.rar', '.db', '.sqlite', '.sqlite3')
FORBIDDEN_NAMES = re.compile(r'trading|finance|financial|money|bank|jarvis', re.IGNORECASE)
SAFE_PATH = re.compile(r'[A-Za-z0-9._/ -]+\Z')
OID = re.compile(r'[0-9a-f]{40}\Z')
MAX_PATHS = 5_000
MAX_METADATA_BYTES = 4_000_000


class ScopeError(ValueError):
    """The metadata preflight failed closed without disclosing paths or values."""


def path_set_commitment(paths: set[str] | frozenset[str]) -> str:
    data = b'protected-checkout-path-set/v1\0' + b'\0'.join(p.encode('ascii') for p in sorted(paths))
    return hashlib.sha256(data).hexdigest()


def parse_tree(raw: bytes) -> dict[str, tuple[str, str]]:
    if len(raw) > MAX_METADATA_BYTES or (raw and (not raw.endswith(b'\0') or b'\0\0' in raw)):
        raise ScopeError('tree metadata malformed or over budget')
    entries: dict[str, tuple[str, str]] = {}
    try:
        for row in raw.split(b'\0'):
            if not row:
                continue
            meta, name = row.split(b'\t', 1)
            mode, kind, oid = meta.decode('ascii').split()
            path = name.decode('ascii')
            parts = path.split('/')
            if (path in entries or not SAFE_PATH.fullmatch(path) or path.startswith('/')
                    or any(part in ('', '.', '..') or part.endswith(' ') for part in parts)
                    or mode not in ('100644', '100755') or kind != 'blob' or not OID.fullmatch(oid)):
                raise ScopeError('unsafe tree metadata')
            entries[path] = (mode, oid)
            if len(entries) > MAX_PATHS:
                raise ScopeError('tree path budget exceeded')
    except (ValueError, UnicodeError) as exc:
        raise ScopeError('tree metadata invalid') from exc
    return entries


def inspect_current_entries(entries: dict[str, tuple[str, str]], expected_paths: str = PATH_SET_COMMITMENT) -> tuple[str, ...]:
    """Return candidate paths after metadata checks, never authorization to use them."""
    if not entries or len(entries) > MAX_PATHS or not EXCLUDED_PATHS <= entries.keys():
        raise ScopeError('required excluded path metadata is missing')
    for path, item in entries.items():
        if (not isinstance(path, str) or not SAFE_PATH.fullmatch(path) or path.startswith('/')
                or any(p in ('', '.', '..') or p.endswith(' ') for p in path.split('/'))
                or FORBIDDEN_NAMES.search(path) or not isinstance(item, tuple) or len(item) != 2
                or item[0] not in ('100644', '100755') or not isinstance(item[1], str) or not OID.fullmatch(item[1])):
            raise ScopeError('unreviewed or unsafe tree entry')
    if len({path.casefold() for path in entries}) != len(entries):
        raise ScopeError('case-insensitive path collision requires a new review')
    if path_set_commitment(set(entries)) != expected_paths:
        raise ScopeError('current path set requires a new review')
    archives = {p for p in entries if p.lower().endswith(ARCHIVE_SUFFIXES)}
    if archives != EXPECTED_ARCHIVES:
        raise ScopeError('archive inventory requires a new review')
    excluded_oids = {entries[p][1] for p in EXCLUDED_PATHS}
    if any(oid in excluded_oids for p, (_mode, oid) in entries.items() if p not in EXCLUDED_PATHS):
        raise ScopeError('excluded blob is aliased by a candidate path')
    return tuple(sorted(entries.keys() - EXCLUDED_PATHS))


def _git_metadata(root: Path, *args: str, allowed_codes: tuple[int, ...] = (0,)) -> bytes:
    """Read bounded Git metadata, without displaying paths or subprocess output."""
    # Do not inherit repository overrides or transport configuration from the
    # caller. Deny Git transports as a second defense against a lazy fetch; the
    # promisor check below remains mandatory and no checkout is authorized.
    env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR') if key in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='',
               GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1',
               GIT_OPTIONAL_LOCKS='0', LC_ALL='C')
    process = subprocess.Popen(['git', *args], cwd=root, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert process.stdout is not None
    data = bytearray()
    deadline = time.monotonic() + 30
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not sel.select(remaining):
                    raise ScopeError('Git metadata timed out')
                chunk = os.read(process.stdout.fileno(), min(65_536, MAX_METADATA_BYTES + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_METADATA_BYTES:
                    raise ScopeError('Git metadata budget exceeded')
        if process.wait(timeout=max(0.1, deadline - time.monotonic())) not in allowed_codes:
            raise ScopeError('Git metadata unavailable')
    except (OSError, subprocess.SubprocessError, ScopeError) as exc:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise ScopeError('Git metadata unavailable') from exc
    finally:
        process.stdout.close()
    return bytes(data)


def current_tree_scope(root: Path = ROOT) -> int:
    """Return a count, not a checkout allowlist or authorization."""
    # Git 2.39 does not offer a verified environment switch to prevent lazy
    # fetch. Refuse any configured promisor before asking for tree metadata.
    promisor = _git_metadata(root, 'config', '--get-regexp', r'^remote\..*\.promisor$', allowed_codes=(0, 1))
    extension = _git_metadata(root, 'config', '--get-regexp', r'^extensions\.partialclone$', allowed_codes=(0, 1))
    if promisor.strip() or extension.strip():
        raise ScopeError('promisor configuration requires separate review')
    raw = _git_metadata(root, 'ls-tree', '-r', '-z', 'HEAD')
    return len(inspect_current_entries(parse_tree(raw)))


def main() -> int:
    try:
        count = current_tree_scope()
        report = {'ok': True, 'scope': 'CURRENT_TREE_METADATA_ONLY', 'candidate_paths': count,
                  'protected_paths': len(PROTECTED_PATHS),
                  'unverified_package_paths': len(UNVERIFIED_PACKAGE_PATHS),
                  'branding_status': BRANDING_STATUS, 'candidate_content_reviewed': False,
                  'historical_areas_inspected': False, 'historical_aliases_checked': False,
                  'protected_blob_contents_read': False, 'checkout_authorized': False}
    except (OSError, ScopeError, subprocess.SubprocessError):
        report = {'ok': False, 'scope': 'BLOCKED', 'historical_areas_inspected': False,
                  'historical_aliases_checked': False, 'protected_blob_contents_read': False,
                  'checkout_authorized': False}
    print(json.dumps(report, sort_keys=True))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
