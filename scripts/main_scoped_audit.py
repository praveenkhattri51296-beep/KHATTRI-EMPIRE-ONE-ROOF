#!/usr/bin/env python3
"""Fail-closed verifier for the shallow, sparse ``scoped_main`` push audit lane.

This lane runs on ``push`` and ``workflow_dispatch`` for ``refs/heads/main`` using
ONLY the reviewed ``SCOPED_PATHS`` allowlist at ``--depth=1 --filter=blob:none``.
It NEVER accesses ``EXCLUDED_PATHS`` or historical commits; full-history audit
remains paused until separate explicit owner protected/history authorization.
"""
from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import scoped_pr_validation as scoped

API = 'https://api.github.com'
EXCLUDED_PATHS = scoped.EXCLUDED_PATHS
MAX_RESPONSE = scoped.MAX_RESPONSE
MAX_SOURCE = scoped.MAX_SOURCE
MAX_TREE_ENTRIES = scoped.MAX_TREE_ENTRIES
REPOSITORY = scoped.REPOSITORY
SCOPED_PATHS = scoped.SCOPED_PATHS
SHA = scoped.SHA
WORKFLOW = scoped.WORKFLOW
ScopeError = scoped.ScopeError
MAIN_REF = 'refs/heads/main'
ALLOWED_MAIN_EVENTS = frozenset({'push', 'workflow_dispatch', 'schedule'})


@dataclass(frozen=True)
class MainIdentity:
    ref: str
    sha: str
    workflow_sha: str
    event: str


def validate_main_identity(identity: MainIdentity) -> None:
    if identity.event not in ALLOWED_MAIN_EVENTS:
        raise ScopeError('unsupported main audit event')
    if identity.ref != MAIN_REF:
        raise ScopeError('main audit requires refs/heads/main')
    if not SHA.fullmatch(identity.sha) or not SHA.fullmatch(identity.workflow_sha):
        raise ScopeError('invalid main commit sha')
    if identity.sha != identity.workflow_sha:
        raise ScopeError('workflow sha does not match audited main sha')


def main_identity_from_environment() -> MainIdentity:
    identity = MainIdentity(
        ref=os.environ.get('GITHUB_REF', ''),
        sha=os.environ.get('GITHUB_SHA', ''),
        workflow_sha=os.environ.get('GITHUB_WORKFLOW_SHA', ''),
        event=os.environ.get('GITHUB_EVENT_NAME', ''),
    )
    validate_main_identity(identity)
    if (os.environ.get('GITHUB_ACTIONS') != 'true'
            or os.environ.get('GITHUB_REPOSITORY') != REPOSITORY
            or os.environ.get('GITHUB_WORKFLOW_REF') != REPOSITORY + '/' + WORKFLOW + '@' + MAIN_REF):
        raise ScopeError('main audit environment mismatch')
    return identity


def _http_get_ref(url: str, token: str) -> bytes:
    if not token:
        raise ScopeError('github token unavailable')
    req = urllib.request.Request(
        url,
        headers={
            'Accept': 'application/vnd.github+json',
            'Authorization': 'Bearer ' + token,
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'youtube-uploader-scoped-main-audit',
        },
        method='GET',
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                raise ScopeError('main ref api error')
            data = resp.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise ScopeError('main ref response too large')
            return data
    except urllib.error.URLError:
        raise ScopeError('main ref request failed') from None


def verify_live_main_ref(
    expected_sha: str,
    token: str,
    fetcher: Callable[[str, str], bytes] | None = None,
) -> None:
    if not SHA.fullmatch(expected_sha):
        raise ScopeError('invalid expected main sha')
    url = f'{API}/repos/{REPOSITORY}/git/ref/heads/main'
    raw = (_http_get_ref if fetcher is None else fetcher)(url, token)
    payload = scoped.parse_json(raw)
    try:
        obj = payload['object']
        if (payload.get('ref') != MAIN_REF
                or obj.get('type') != 'commit'
                or obj.get('sha') != expected_sha):
            raise ScopeError('live refs/heads/main moved away from audited sha')
    except (AttributeError, KeyError, TypeError):
        raise ScopeError('malformed main ref payload') from None


def verify_main_checkout(root: Path, expected_sha: str) -> None:
    """Bind exact main HEAD and reviewed regular files; never open excluded blobs."""
    scoped._validate_scope_policy()
    if not SHA.fullmatch(expected_sha):
        raise ScopeError('invalid expected main sha')
    root = Path(root)
    if scoped._git(root, 'rev-parse', '--verify', 'HEAD^{commit}') != (expected_sha + '\n').encode():
        raise ScopeError('checkout head changed')
    if scoped._git(root, 'rev-parse', '--is-shallow-repository') != b'true\n':
        raise ScopeError('checkout is not shallow')
    if (scoped._git(root, 'config', '--get', '--type=bool', 'core.sparseCheckout') != b'true\n'
            or scoped._git(root, 'config', '--get', '--type=bool', '--default=false', 'core.sparseCheckoutCone') != b'false\n'
            or scoped._git(root, 'config', '--get', '--type=bool', 'remote.origin.promisor') != b'true\n'
            or scoped._git(root, 'config', '--get', 'remote.origin.partialclonefilter') != b'blob:none\n'):
        raise ScopeError('sparse filtered checkout unavailable')
    if scoped._git(root, 'config', '--local', '--get-regexp', r'^http\..*extraheader$', allowed_codes=(0, 1)).strip():
        raise ScopeError('persisted git authorization header')
    sparse_bytes = scoped._read_regular_file(root / '.git/info/sparse-checkout', MAX_RESPONSE)
    try:
        patterns = sparse_bytes.decode('utf-8').splitlines()
    except UnicodeError:
        raise ScopeError('sparse patterns changed') from None
    if patterns and patterns[0] == '':
        patterns = patterns[1:]
    if len(patterns) != len(SCOPED_PATHS) or set(patterns) != {'/' + p for p in SCOPED_PATHS}:
        raise ScopeError('sparse patterns changed')

    raw = scoped._git(root, 'ls-tree', '-r', '-z', 'HEAD')
    if raw and not raw.endswith(b'\0'):
        raise ScopeError('tree metadata invalid')
    entries = {}
    try:
        for row in raw.split(b'\0'):
            if not row:
                continue
            meta, name = row.split(b'\t', 1)
            mode, kind, oid = meta.decode('ascii').split()
            path = name.decode('ascii')
            if path in entries or not SHA.fullmatch(oid):
                raise ScopeError('tree metadata invalid')
            entries[path] = (mode, kind, oid)
    except (ValueError, UnicodeError):
        raise ScopeError('tree metadata invalid') from None

    if (len(entries) > MAX_TREE_ENTRIES or len({p.casefold() for p in entries}) != len(entries)
            or any(p.casefold() == 'stop' or p.casefold().startswith('stop/') for p in entries)
            or not (SCOPED_PATHS | EXCLUDED_PATHS) <= entries.keys()):
        raise ScopeError('tree metadata incomplete')
    if any(entries[p][1] != 'blob' for p in EXCLUDED_PATHS):
        raise ScopeError('excluded metadata invalid')
    excluded = {entries[p][2] for p in EXCLUDED_PATHS}
    if any(entries[p][0] not in ('100644', '100755') or entries[p][1] != 'blob'
           or entries[p][2] in excluded for p in SCOPED_PATHS):
        raise ScopeError('source metadata invalid')

    dirs = {''}
    for path in SCOPED_PATHS:
        parts = path.split('/')
        dirs.update('/'.join(parts[:i]) for i in range(1, len(parts)))

    found = set()
    for directory, names, files in os.walk(root, topdown=True, followlinks=False):
        rel = Path(directory).relative_to(root).as_posix()
        prefix = '' if rel == '.' else rel + '/'
        if not prefix and '.git' in names:
            if (root / '.git').is_symlink() or not (root / '.git').is_dir():
                raise ScopeError('git directory invalid')
            names.remove('.git')
        for name in names:
            path = prefix + name
            if path not in dirs or (root / path).is_symlink():
                raise ScopeError('unapproved directory')
        for name in files:
            path = prefix + name
            if path not in SCOPED_PATHS or (root / path).is_symlink():
                raise ScopeError('unapproved file')
            found.add(path)
    if found != SCOPED_PATHS:
        raise ScopeError('source set incomplete')

    for path in sorted(SCOPED_PATHS):
        file = root / path
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
        try:
            before = os.fstat(fd)
            mode = entries[path][0]
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > MAX_SOURCE
                    or bool(before.st_mode & 0o111) != (mode == '100755')):
                raise ScopeError('source file invalid')
            h = hashlib.sha1(b'blob ' + str(before.st_size).encode() + b'\0')
            total = 0
            while True:
                part = os.read(fd, 65536)
                if not part:
                    break
                total += len(part)
                if total > MAX_SOURCE:
                    raise ScopeError('source too large')
                h.update(part)
            after = os.fstat(fd)
            if (total != before.st_size
                    or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                    or h.hexdigest() != entries[path][2]):
                raise ScopeError('source changed')
        finally:
            os.close(fd)
    if scoped._git(root, 'rev-parse', '--verify', 'HEAD^{commit}') != (expected_sha + '\n').encode():
        raise ScopeError('checkout head changed')


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    try:
        if scoped.stop_requested(root):
            raise ScopeError('stopped')
        identity = main_identity_from_environment()
        token = os.environ.get('GH_TOKEN', '')
        verify_main_checkout(root, identity.sha)
        verify_live_main_ref(identity.sha, token)
        if scoped.stop_requested(root):
            raise ScopeError('stopped')
        verify_main_checkout(root, identity.sha)
    except (ScopeError, OSError, ValueError, TypeError, subprocess.SubprocessError):
        print('Scoped main-push checkout or live ref verification unavailable.', file=sys.stderr)
        return 1
    print('Scoped main-push checkout verified; no protected or history blob access authorized.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
