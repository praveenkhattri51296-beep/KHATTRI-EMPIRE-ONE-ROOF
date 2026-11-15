#!/usr/bin/env python3
"""Materialize only a small, current-tree regression scope for the main audit.

The workflow embeds this file before downloading any repository content. It
checks the event and live ref, inspects tree metadata for STOP and known
protected blob aliases, then fetches only the literal paths below through the
fixed GitHub API origin. It does not fetch Git history or protected blobs.

A workflow_dispatch on the owner's Arena branch is only an untrusted candidate
preview; it does not replace the trusted-base PR guard or authorize a merge.
Neither this script nor its tests prove cloud health, full-audit coverage,
provider repairs, deployment, or OS/network isolation.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import stat
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

OWNER = 'praveenkhattri51296-beep'
REPOSITORY = OWNER + '/youtube-uploader'
WORKFLOW = '.github/workflows/control-plane.yml'
CRON = '17 */6 * * *'
SHA = re.compile(r'[0-9a-f]{40}\Z')
ARENA_REF = re.compile(r'refs/heads/arena/[A-Za-z0-9_-]{1,80}\Z')
MAX_METADATA = 4_000_000
MAX_SOURCE = 200_000
MAX_TREE_ENTRIES = 5000
SCOPED_PATHS = frozenset({
    '.github/workflows/control-plane.yml',
    'scripts/main_scoped_validation.py',
    'scripts/owner_doctor.py',
    'scripts/protected_checkout_scope.py',
    'scripts/ultimate_status.py',
    'tests/test_main_scoped_validation.py',
    'tests/test_owner_doctor.py',
    'tests/test_ultimate_status.py',
    'tests/test_ultimate_status_safety.py',
})
# Metadata only: no content is requested for these protected or unclassified
# resources. Historical or unknown aliases cannot be ruled out by this set.
EXCLUDED_PATHS = frozenset({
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


class AuditError(ValueError):
    """Fail closed without emitting provider responses, paths or source bytes."""


@dataclass(frozen=True)
class Identity:
    event: str
    ref: str
    head: str
    scope: str


def stop_requested(env: dict) -> bool:
    """Only explicit clear values permit work; unknown stop values fail closed."""
    if type(env) is not dict:
        return True
    value = env.get('CONTROL_PLANE_STOP', '')
    return type(value) is not str or value.strip().lower() not in ('', '0', 'false', 'no', 'off')


def identity_from_event(env: dict, event: object) -> Identity:
    """Bind runner context to a main event or an owner-triggered Arena preview."""
    try:
        name, ref, head = env['GITHUB_EVENT_NAME'], env['GITHUB_REF'], env['GITHUB_SHA']
        if (stop_requested(env) or env.get('GITHUB_ACTIONS') != 'true'
                or env.get('GITHUB_REPOSITORY') != REPOSITORY
                or type(head) is not str or not SHA.fullmatch(head)
                or env.get('GITHUB_WORKFLOW_SHA') != head
                or env.get('GITHUB_WORKFLOW_REF') != REPOSITORY + '/' + WORKFLOW + '@' + ref
                or type(event) is not dict or event['repository']['full_name'] != REPOSITORY):
            raise AuditError('event unavailable')
        if name == 'push' and ref == 'refs/heads/main':
            if event.get('ref') != ref or event.get('after') != head or event.get('deleted') is not False:
                raise AuditError('push mismatch')
            if event.get('forced') is not False:
                raise AuditError('forced push is outside scope')
            scope = 'main'
        elif name == 'schedule' and ref == 'refs/heads/main':
            if event.get('schedule') != CRON:
                raise AuditError('schedule mismatch')
            scope = 'main'
        elif name == 'workflow_dispatch' and (ref == 'refs/heads/main' or ARENA_REF.fullmatch(ref)):
            if event.get('ref') != ref or event['sender']['login'] != OWNER:
                raise AuditError('dispatch mismatch')
            scope = 'main' if ref == 'refs/heads/main' else 'candidate-preview'
        else:
            raise AuditError('event outside scope')
        return Identity(name, ref, head, scope)
    except (KeyError, TypeError, AttributeError):
        raise AuditError('event unavailable') from None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AuditError('ambiguous JSON')
        result[key] = value
    return result


def _invalid_constant(_value):
    raise AuditError('invalid JSON number')


def parse_json(raw: bytes, limit: int = MAX_METADATA):
    if type(raw) is not bytes or len(raw) > limit:
        raise AuditError('response unavailable')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise AuditError('response invalid') from None


def read_event(path: str):
    if not path or not hasattr(os, 'O_NOFOLLOW'):
        raise AuditError('event unavailable')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 0 < before.st_size <= MAX_METADATA:
                raise AuditError('event unavailable')
            data = bytearray()
            while len(data) <= MAX_METADATA:
                part = os.read(fd, min(65536, MAX_METADATA + 1 - len(data)))
                if not part:
                    break
                data.extend(part)
            after = os.fstat(fd)
            if (len(data) != before.st_size or
                    (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                raise AuditError('event changed')
        finally:
            os.close(fd)
        return parse_json(bytes(data))
    except OSError:
        raise AuditError('event unavailable') from None


def validate_ref(value: object, identity: Identity) -> None:
    try:
        if (type(value) is not dict or value['ref'] != identity.ref
                or value['object']['type'] != 'commit' or value['object']['sha'] != identity.head):
            raise AuditError('live ref changed')
    except (KeyError, TypeError):
        raise AuditError('live ref unavailable') from None


def validate_tree(value: object) -> dict[str, str]:
    """Validate current-tree metadata before asking for any selected blobs."""
    if (type(value) is not dict or value.get('truncated') is not False
            or type(value.get('tree')) is not list or len(value['tree']) > MAX_TREE_ENTRIES):
        raise AuditError('tree unavailable')
    entries = {}
    for item in value['tree']:
        if (type(item) is not dict or type(item.get('path')) is not str
                or not item['path'] or len(item['path']) > 1024
                or item['path'] in entries or type(item.get('sha')) is not str
                or not SHA.fullmatch(item['sha'])):
            raise AuditError('ambiguous tree')
        entries[item['path']] = item
    if len({path.casefold() for path in entries}) != len(entries):
        raise AuditError('ambiguous tree')
    if any(path == 'STOP' or path.startswith('STOP/') for path in entries):
        raise AuditError('stopped')
    if not (SCOPED_PATHS | EXCLUDED_PATHS) <= entries.keys():
        raise AuditError('tree incomplete')
    if any(entries[path].get('type') != 'blob' or entries[path].get('mode') not in ('100644', '100755')
           for path in EXCLUDED_PATHS):
        raise AuditError('excluded metadata invalid')
    excluded = {entries[path]['sha'] for path in EXCLUDED_PATHS}
    selected = {}
    for path in SCOPED_PATHS:
        row = entries[path]
        if row.get('type') != 'blob' or row.get('mode') != '100644' or row['sha'] in excluded:
            raise AuditError('source metadata invalid')
        selected[path] = row['sha']
    return selected


def decode_blob(value: object, oid: str) -> bytes:
    if (type(value) is not dict or value.get('sha') != oid or value.get('encoding') != 'base64'
            or type(value.get('size')) is not int or not 0 <= value['size'] <= MAX_SOURCE
            or type(value.get('content')) is not str or len(value['content']) > MAX_SOURCE * 2):
        raise AuditError('blob unavailable')
    try:
        data = base64.b64decode(''.join(value['content'].splitlines()), validate=True)
    except (ValueError, binascii.Error):
        raise AuditError('blob invalid') from None
    if (len(data) != value['size'] or
            hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest() != oid):
        raise AuditError('blob digest mismatch')
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


def github_json(path: str, token: str):
    prefix = '/repos/' + REPOSITORY + '/git/'
    allowed = (r'(?:ref/heads/(?:main|arena/[A-Za-z0-9_-]{1,80})'
               r'|trees/[0-9a-f]{40}\?recursive=1|blobs/[0-9a-f]{40})')
    if (type(path) is not str or re.fullmatch(re.escape(prefix) + allowed, path) is None
            or type(token) is not str or not token or any(ch in token for ch in '\r\n')):
        raise AuditError('request unavailable')
    url = 'https://api.github.com' + path
    request = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json', 'User-Agent': 'main-scoped-audit'}, method='GET')
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with opener.open(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != url:
                raise AuditError('API unavailable')
            return parse_json(response.read(MAX_METADATA + 1))
    except (OSError, ValueError, urllib.error.URLError):
        raise AuditError('API unavailable') from None


def ref_path_for(identity: Identity, token: str) -> str:
    if (not isinstance(identity, Identity) or type(identity.head) is not str or not SHA.fullmatch(identity.head)
            or type(identity.ref) is not str
            or not (identity.ref == 'refs/heads/main' or ARENA_REF.fullmatch(identity.ref))
            or identity.event not in ('push', 'schedule', 'workflow_dispatch')
            or identity.scope != ('main' if identity.ref == 'refs/heads/main' else 'candidate-preview')
            or (identity.scope == 'candidate-preview' and identity.event != 'workflow_dispatch')
            or type(token) is not str or not token or any(ch in token for ch in '\r\n')):
        raise AuditError('identity unavailable')
    return '/repos/' + REPOSITORY + '/git/ref/' + identity.ref.removeprefix('refs/')


def verify_live_ref(identity: Identity, token: str, fetch=github_json) -> None:
    """Recheck the ref twice on a clean runner without fetching any source."""
    path = ref_path_for(identity, token)
    validate_ref(fetch(path, token), identity)
    validate_ref(fetch(path, token), identity)


def fetch_sources(identity: Identity, token: str, fetch=github_json) -> dict[str, bytes]:
    """Fetch only named current-tree blobs, bracketed by two exact-ref reads."""
    ref_path = ref_path_for(identity, token)
    base = '/repos/' + REPOSITORY + '/git/'
    validate_ref(fetch(ref_path, token), identity)
    tree = fetch(base + 'trees/' + identity.head + '?recursive=1', token)
    selected = validate_tree(tree)
    files = {path: decode_blob(fetch(base + 'blobs/' + selected[path], token), selected[path])
             for path in sorted(SCOPED_PATHS)}
    validate_ref(fetch(ref_path, token), identity)
    return files


def materialize(temp_root: Path, files: dict[str, bytes]) -> Path:
    """Write exact selected files into a new private runner-temp directory."""
    if (set(files) != SCOPED_PATHS or any(type(content) is not bytes or len(content) > MAX_SOURCE
                                          for content in files.values())
            or not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY')
            or os.open not in os.supports_dir_fd or os.mkdir not in os.supports_dir_fd):
        raise AuditError('safe materialization unavailable')
    root = Path(temp_root)
    if not root.is_absolute() or root.is_symlink():
        raise AuditError('unsafe temporary directory')
    fds = []
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        temp_fd = os.open(root, flags)
        fds.append(temp_fd)
        os.mkdir('main-scoped-src', 0o700, dir_fd=temp_fd)
        base_fd = os.open('main-scoped-src', flags, dir_fd=temp_fd)
        fds.append(base_fd)
        for path in sorted(SCOPED_PATHS):
            directory = base_fd
            parts = path.split('/')
            for part in parts[:-1]:
                try:
                    os.mkdir(part, 0o700, dir_fd=directory)
                except FileExistsError:
                    pass
                directory = os.open(part, flags, dir_fd=directory)
                fds.append(directory)
            fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
            fds.append(fd)
            data = files[path]
            offset = 0
            while offset < len(data):
                written = os.write(fd, data[offset:])
                if written <= 0:
                    raise AuditError('source write failed')
                offset += written
        return root / 'main-scoped-src'
    except OSError:
        raise AuditError('safe materialization unavailable') from None
    finally:
        for fd in reversed(fds):
            os.close(fd)


def main() -> int:
    try:
        if sys.argv[1:] not in ([], ['--final']):
            raise AuditError('unsupported mode')
        env = dict(os.environ)
        identity = identity_from_event(env, read_event(env.get('GITHUB_EVENT_PATH', '')))
        token = env.get('GH_TOKEN', '')
        if sys.argv[1:] == ['--final']:
            if env.get('SCOPED_RESULT') != 'success':
                raise AuditError('scoped tests did not succeed')
            verify_live_ref(identity, token)
        else:
            files = fetch_sources(identity, token)
            if stop_requested(dict(os.environ)):
                raise AuditError('stopped')
            materialize(Path(env['RUNNER_TEMP']), files)
        if stop_requested(dict(os.environ)):
            raise AuditError('stopped')
    except AuditError as exc:
        # Fixed messages help diagnose the real Actions lane without printing
        # provider responses, paths, tokens, or arbitrary exception text.
        public_reasons = {
            'event unavailable', 'push mismatch', 'forced push is outside scope',
            'schedule mismatch', 'dispatch mismatch', 'event outside scope',
            'event changed', 'ambiguous JSON', 'invalid JSON number',
            'response unavailable', 'response invalid', 'live ref changed',
            'live ref unavailable', 'tree unavailable', 'tree incomplete',
            'ambiguous tree', 'stopped', 'excluded metadata invalid',
            'source metadata invalid', 'blob unavailable', 'blob invalid',
            'blob digest mismatch', 'request unavailable', 'API unavailable',
            'identity unavailable', 'safe materialization unavailable',
            'unsafe temporary directory', 'source write failed',
            'unsupported mode', 'scoped tests did not succeed',
        }
        reason = str(exc) if str(exc) in public_reasons else 'unspecified error'
        print('Scoped audit blocked: ' + reason + '.', file=sys.stderr)
        return 1
    except (OSError, KeyError, ValueError, TypeError):
        print('Scoped audit blocked: runtime error.', file=sys.stderr)
        return 1
    if identity.scope == 'candidate-preview':
        print('Candidate preview only: trusted-base PR validation is still required.')
    else:
        print('Main current-tree scope validated; full audit and provider health are not established.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
