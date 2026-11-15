#!/usr/bin/env python3
"""Revalidate the owner-authorized, non-protected PR test checkout.

This is deliberately separate from owner_validation_authorization: a scoped PR
must never gain permission to run the full-history validator or safe queue. The
pre-checkout bootstrap is embedded in the base workflow; both checks require an
exact owner-account comment, live base/head identity, ancestry metadata, and
matching control blobs. They do not establish independent review, historical
alias absence, protected-material access, or publishing authority.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

OWNER = 'praveenkhattri51296-beep'
REPOSITORY = OWNER + '/youtube-uploader'
MARKER = 'OWNER_SCOPED_PR_VALIDATION_V1'
WORKFLOW = '.github/workflows/control-plane.yml'
VERIFIER = 'scripts/scoped_pr_validation.py'
SCANNER_REQUIREMENTS = 'config/ci-secret-scan-requirements.txt'
BOOTSTRAP_BRANCH = 'arena/d7919f94-youtube-uploader'
BOOTSTRAP_BASE = '3a7bb047e298de83639e28726749fcc05339b7ed'
SHA = re.compile(r'[0-9a-f]{40}\Z')
BRANCH = re.compile(r'arena/[A-Za-z0-9_-]{1,80}\Z')
MAX_RESPONSE = 4_000_000
MAX_SOURCE = 2_000_000
MAX_FILES = 100
# The only paths eligible for materialization or PR changes. Adding paths or
# changing the control code needs a separately reviewed bootstrap; the normal
# pull_request_target lane requires these controls to match trusted main.
SCOPED_PATHS = frozenset({
    '.github/workflows/control-plane.yml',
    'README.md',
    'autopilot/__init__.py',
    'autopilot/agents.py',
    'autopilot/backtest.py',
    'autopilot/command_gate.py',
    'autopilot/config.py',
    'autopilot/controller.py',
    'autopilot/creative_engine.py',
    'autopilot/memory.py',
    'autopilot/operations.py',
    'autopilot/safety.py',
    'autopilot/server.py',
    'autopilot/toonbaazi.py',
    'config/ch1-control-contract.json',
    'config/ci-secret-scan-requirements.txt',
    'config/operator-command-contract.json',
    'config/unattended-safety-contract.json',
    'dashboard/access.js',
    'dashboard/index.html',
    'dashboard/lock-screen.html',
    'docs/CH2-EP01-REV4-PRODUCTION-BRIEF.md',
    'docs/REPOSITORY-HYGIENE.md',
    'docs/owner-delegated-pr64-validation.md',
    'docs/scoped-pr-validation.md',
    'main.py',
    'scripts/ch1_owner_receipt_gate.py',
    'scripts/ci_artifact_secret_gate.py',
    'scripts/ci_digest_evidence.py',
    'scripts/control_plane_coverage_gate.py',
    'scripts/owner_doctor.py',
    'scripts/owner_validation_authorization.py',
    'scripts/pr_change_metadata.py',
    'scripts/protected_checkout_scope.py',
    'scripts/release_gate.py',
    'scripts/run_bounded_tests.py',
    'scripts/safe_improvement_runner.py',
    'scripts/scoped_pr_validation.py',
    'scripts/snapshot_budget_gate.py',
    'scripts/unattended_safety_gate.py',
    'scripts/validate_project.py',
    'tests/test_ch1_owner_receipt_gate.py',
    'tests/test_ch1_receipt_path_safety.py',
    'tests/test_ci_checkout_scope.py',
    'tests/test_command_gate.py',
    'tests/test_control_plane.py',
    'tests/test_control_plane_coverage_gate.py',
    'tests/test_dashboard_cycle_regressions.py',
    'tests/test_fail_closed_regressions.py',
    'tests/test_operations.py',
    'tests/test_owner_doctor.py',
    'tests/test_owner_validation_authorization.py',
    'tests/test_scoped_pr_validation.py',
    'tests/test_unattended_safety_gate.py',
    'tests/test_validate_project.py',
})
# Names are used only for tree metadata and absence/alias checks, not for blob
# reads. Unknown historical aliases cannot be ruled out by this list.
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
QUERY = '''query($owner:String!,$name:String!,$number:Int!,$head:String!){
 repository(owner:$owner,name:$name){
  pullRequest(number:$number){
   number state isCrossRepository baseRefOid headRefOid baseRefName headRefName
   baseRepository{nameWithOwner} headRepository{nameWithOwner}
   baseRef{target{__typename oid}} headRef{target{__typename oid}}
   changedFiles
   files(first:100){totalCount pageInfo{hasNextPage} nodes{path changeType}}
   comments(first:100){totalCount pageInfo{hasNextPage} nodes{databaseId author{login} body}}
  }
  object(expression:$head){__typename ... on Commit{oid history(first:100){nodes{oid}}}}
 }
}'''


class ScopeError(ValueError):
    """Scoped verification failed without disclosing source or comment text."""


@dataclass(frozen=True)
class Identity:
    number: int
    branch: str
    base: str
    head: str
    workflow_sha: str
    event: str


def validate_identity(identity: Identity) -> None:
    if (not isinstance(identity, Identity) or type(identity.number) is not int or identity.number < 66
            or identity.number >= 2**31 or not isinstance(identity.branch, str)
            or not BRANCH.fullmatch(identity.branch)
            or any(not isinstance(value, str) or not SHA.fullmatch(value)
                   for value in (identity.base, identity.head, identity.workflow_sha))
            or identity.base == identity.head):
        raise ScopeError('invalid identity')
    if identity.event == 'pull_request':
        # PR #66 is the one-time owner-requested bootstrap. Later PRs run
        # tests without pull_request_target privileges and must also match
        # the trusted base control blobs in verify_live.
        if (identity.number == 66 and (identity.branch != BOOTSTRAP_BRANCH
                                      or identity.base != BOOTSTRAP_BASE)):
            raise ScopeError('unsupported bootstrap')
    elif identity.event == 'pull_request_target':
        if identity.number < 67 or identity.workflow_sha != identity.base:
            raise ScopeError('workflow is not on the live base')
    else:
        raise ScopeError('unsupported event')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ScopeError('duplicate JSON member')
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ScopeError('invalid JSON value')


def parse_json(data: bytes):
    if not isinstance(data, bytes) or len(data) > MAX_RESPONSE:
        raise ScopeError('response unavailable')
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ScopeError('invalid response') from None


def expected_document(identity: Identity) -> dict:
    return {
        'schema': MARKER, 'owner': OWNER, 'repository': REPOSITORY,
        'pull_request': identity.number, 'branch': identity.branch,
        'base_sha': identity.base, 'head_sha': identity.head,
        'checkout': 'shallow-sparse-current-tree',
        'protected_reads_authorized': False, 'history_blob_reads_authorized': False,
        'youtube_publish_authorized': False, 'independent_review_claimed': False,
    }


def _connection(conn, limit=MAX_FILES):
    if (type(conn) is not dict or type(conn.get('totalCount')) is not int
            or not 0 <= conn['totalCount'] <= limit
            or type(conn.get('pageInfo')) is not dict
            or conn['pageInfo'].get('hasNextPage') is not False
            or type(conn.get('nodes')) is not list or len(conn['nodes']) != conn['totalCount']):
        raise ScopeError('incomplete metadata')
    return conn['nodes']


def validate_snapshot(snapshot: object, identity: Identity) -> None:
    """Validate one GraphQL snapshot, including the exact detached owner comment."""
    validate_identity(identity)
    try:
        if type(snapshot) is not dict or snapshot.get('errors') or set(snapshot) != {'data'}:
            raise ScopeError('invalid snapshot')
        repo = snapshot['data']['repository']; pr = repo['pullRequest']; commit = repo['object']
        if (type(pr) is not dict or type(pr.get('number')) is not int or pr['number'] != identity.number
                or pr['state'] != 'OPEN' or pr['isCrossRepository'] is not False
                or pr['baseRefName'] != 'main' or pr['headRefName'] != identity.branch
                or pr['baseRefOid'] != identity.base or pr['headRefOid'] != identity.head
                or pr['baseRepository']['nameWithOwner'] != REPOSITORY
                or pr['headRepository']['nameWithOwner'] != REPOSITORY):
            raise ScopeError('PR identity changed')
        for ref, oid in (('baseRef', identity.base), ('headRef', identity.head)):
            if pr[ref]['target'] != {'__typename': 'Commit', 'oid': oid}:
                raise ScopeError('branch ref changed')
        if commit['__typename'] != 'Commit' or commit['oid'] != identity.head:
            raise ScopeError('head metadata invalid')
        history = commit['history']['nodes']
        if (type(history) is not list or not 0 < len(history) <= MAX_FILES
                or any(type(node) is not dict or set(node) != {'oid'}
                       or type(node['oid']) is not str or not SHA.fullmatch(node['oid']) for node in history)
                or len({node['oid'] for node in history}) != len(history)
                or history[0]['oid'] != identity.head or identity.base not in {node['oid'] for node in history}):
            raise ScopeError('base ancestry not established')
        changes = _connection(pr['files'])
        if type(pr['changedFiles']) is not int or len(changes) != pr['changedFiles'] or not changes:
            raise ScopeError('changed-path metadata incomplete')
        seen = set()
        for row in changes:
            if (type(row) is not dict or set(row) != {'path', 'changeType'}
                    or row['path'] not in SCOPED_PATHS
                    or row['changeType'] not in ('ADDED', 'MODIFIED', 'DELETED')
                    or row['path'].casefold() in seen):
                raise ScopeError('changed path outside scoped inputs')
            seen.add(row['path'].casefold())
        comments = _connection(pr['comments'])
        marked = []
        for comment in comments:
            if (type(comment) is not dict or type(comment.get('databaseId')) is not int
                    or type(comment.get('body')) is not str):
                raise ScopeError('comment metadata invalid')
            author = comment.get('author')
            if (isinstance(author, dict) and author.get('login') == OWNER
                    and comment['body'].startswith(MARKER + '\n')):
                marked.append(comment['body'][len(MARKER) + 1:])
        if len(marked) != 1 or len(marked[0]) > 10_000:
            raise ScopeError('owner authorization unavailable or ambiguous')
        doc = parse_json(marked[0].encode('utf-8'))
        expected = expected_document(identity)
        if type(doc) is not dict or doc != expected or any(type(doc[k]) is not type(v) for k, v in expected.items()):
            raise ScopeError('owner authorization does not match')
    except (KeyError, TypeError, AttributeError, UnicodeError):
        raise ScopeError('snapshot incomplete') from None


def validate_tree(tree: object, running: object) -> None:
    """Check HEAD tree metadata, protected aliases and running control identity."""
    try:
        if (type(tree) is not dict or tree.get('truncated') is not False or type(tree.get('tree')) is not list
                or len(tree['tree']) > 5000 or type(running) is not dict
                or running.get('truncated') is not False or type(running.get('tree')) is not list
                or len(running['tree']) > 5000):
            raise ScopeError('tree unavailable or truncated')
        def entries(value):
            out = {}
            for row in value['tree']:
                if (type(row) is not dict or type(row.get('path')) is not str
                        or row['path'] in out or type(row.get('sha')) is not str
                        or not SHA.fullmatch(row['sha'])):
                    raise ScopeError('ambiguous tree')
                out[row['path']] = row
            if len({p.casefold() for p in out}) != len(out):
                raise ScopeError('ambiguous tree')
            return out
        head, run = entries(tree), entries(running)
        if any(p == 'STOP' or p.startswith('STOP/') for p in head):
            raise ScopeError('tracked stop request')
        if not (SCOPED_PATHS | EXCLUDED_PATHS) <= head.keys():
            raise ScopeError('tree incomplete')
        excluded = {head[path]['sha'] for path in EXCLUDED_PATHS}
        for path in SCOPED_PATHS:
            row = head[path]
            if (row.get('type') != 'blob' or row.get('mode') not in ('100644', '100755')
                    or row['sha'] in excluded):
                raise ScopeError('scoped source metadata invalid')
        for path in (WORKFLOW, VERIFIER, SCANNER_REQUIREMENTS):
            if path not in run or any(head[path].get(k) != run[path].get(k) for k in ('mode', 'type', 'sha')):
                raise ScopeError('running control differs from head')
    except (KeyError, TypeError, AttributeError):
        raise ScopeError('tree incomplete') from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


def github_request(path: str, token: str, payload: dict | None = None):
    if (path not in ('/graphql', f'/repos/{REPOSITORY}/git/trees/' + os.environ.get('PR_HEAD', '') + '?recursive=1',
                     f'/repos/{REPOSITORY}/git/trees/' + os.environ.get('PR_BASE', '') + '?recursive=1',
                     f'/repos/{REPOSITORY}/git/trees/' + os.environ.get('GITHUB_WORKFLOW_SHA', '') + '?recursive=1')
            or not isinstance(token, str) or not token or any(c in token for c in '\r\n')):
        raise ScopeError('invalid request')
    data = None if payload is None else json.dumps(payload, separators=(',', ':')).encode()
    req = urllib.request.Request('https://api.github.com' + path, data=data,
                                 headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                                          'Content-Type': 'application/json', 'User-Agent': 'scoped-pr-validation'},
                                 method='GET' if data is None else 'POST')
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect()).open(req, timeout=20) as response:
            if response.status != 200 or response.geturl() != req.full_url:
                raise ScopeError('API unavailable')
            return parse_json(response.read(MAX_RESPONSE + 1))
    except (OSError, ValueError, urllib.error.URLError):
        raise ScopeError('API unavailable') from None


def verify_live(identity: Identity, token: str, fetch=github_request) -> None:
    validate_identity(identity)
    payload = {'query': QUERY, 'variables': {'owner': OWNER, 'name': 'youtube-uploader',
                                               'number': identity.number, 'head': identity.head}}
    before = fetch('/graphql', token, payload)
    validate_snapshot(before, identity)
    tree = fetch(f'/repos/{REPOSITORY}/git/trees/{identity.head}?recursive=1', token)
    running = fetch(f'/repos/{REPOSITORY}/git/trees/{identity.workflow_sha}?recursive=1', token)
    validate_tree(tree, running)
    if identity.number > 66:
        # A head-controlled pull_request workflow is not itself a trusted
        # control. Future PRs must match the live base as well; the separate
        # pull_request_target job independently checks this without executing
        # candidate code.
        base = (running if identity.workflow_sha == identity.base else
                fetch(f'/repos/{REPOSITORY}/git/trees/{identity.base}?recursive=1', token))
        validate_tree(tree, base)
    after = fetch('/graphql', token, payload)
    validate_snapshot(after, identity)
    if before != after:
        raise ScopeError('live authorization changed')


def _git(root: Path, *args: str) -> bytes:
    env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_LAZY_FETCH': '1',
           'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_OPTIONAL_LOCKS': '0', 'GIT_ALLOW_PROTOCOL': ''}
    try:
        result = subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                                 '-c', 'core.hooksPath=/dev/null', *args], cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        raise ScopeError('Git metadata unavailable') from None
    if result.returncode or len(result.stdout) > MAX_RESPONSE:
        raise ScopeError('Git metadata unavailable')
    return result.stdout


def verify_checkout(root: Path, identity: Identity) -> None:
    """Bind exact HEAD and selected regular files; never open excluded blobs."""
    validate_identity(identity)
    root = Path(root)
    if _git(root, 'rev-parse', '--verify', 'HEAD^{commit}') != (identity.head + '\n').encode():
        raise ScopeError('checkout head changed')
    if _git(root, 'rev-parse', '--is-shallow-repository') != b'true\n':
        raise ScopeError('checkout is not shallow')
    if (_git(root, 'config', '--get', '--type=bool', 'core.sparseCheckout') != b'true\n'
            # The pinned checkout action configures non-cone mode by leaving
            # this key unset; Git's default is false. Explicit true still blocks.
            or _git(root, 'config', '--get', '--type=bool', '--default=false', 'core.sparseCheckoutCone') != b'false\n'
            or _git(root, 'config', '--get', '--type=bool', 'remote.origin.promisor') != b'true\n'
            or _git(root, 'config', '--get', 'remote.origin.partialclonefilter') != b'blob:none\n'):
        raise ScopeError('sparse filtered checkout unavailable')
    patterns = (root / '.git/info/sparse-checkout').read_text(encoding='utf-8').splitlines()
    # The pinned action's non-cone implementation prepends one blank line.
    if patterns and patterns[0] == '':
        patterns = patterns[1:]
    if len(patterns) != len(SCOPED_PATHS) or set(patterns) != {'/' + p for p in SCOPED_PATHS}:
        raise ScopeError('sparse patterns changed')
    raw = _git(root, 'ls-tree', '-r', '-z', 'HEAD')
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
    if len(entries) > 5000 or not (SCOPED_PATHS | EXCLUDED_PATHS) <= entries.keys():
        raise ScopeError('tree metadata incomplete')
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
            h = hashlib.sha1(b'blob ' + str(before.st_size).encode() + b'\0'); total = 0
            while True:
                part = os.read(fd, 65536)
                if not part:
                    break
                total += len(part)
                if total > MAX_SOURCE:
                    raise ScopeError('source too large')
                h.update(part)
            after = os.fstat(fd)
            if (total != before.st_size or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                    or h.hexdigest() != entries[path][2]):
                raise ScopeError('source changed')
        finally:
            os.close(fd)
    if _git(root, 'rev-parse', '--verify', 'HEAD^{commit}') != (identity.head + '\n').encode():
        raise ScopeError('checkout head changed')


def identity_from_environment() -> Identity:
    number = os.environ.get('PR_NUMBER', '')
    if not number.isascii() or not number.isdecimal() or number.startswith('0') or len(number) > 10:
        raise ScopeError('event unavailable')
    identity = Identity(int(number), os.environ.get('PR_HEAD_REF', ''), os.environ.get('PR_BASE', ''),
                        os.environ.get('PR_HEAD', ''), os.environ.get('GITHUB_WORKFLOW_SHA', ''),
                        os.environ.get('GITHUB_EVENT_NAME', ''))
    validate_identity(identity)
    if (os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('GITHUB_REPOSITORY') != REPOSITORY
            or os.environ.get('PR_HEAD_REPOSITORY') != REPOSITORY):
        raise ScopeError('event unavailable')
    if (identity.event == 'pull_request_target'
            and os.environ.get('GITHUB_WORKFLOW_REF') != REPOSITORY + '/' + WORKFLOW + '@refs/heads/main'):
        raise ScopeError('workflow did not run from main')
    event_path = Path(os.environ.get('GITHUB_EVENT_PATH', ''))
    if event_path.is_symlink() or not event_path.is_file() or event_path.stat().st_size > MAX_RESPONSE:
        raise ScopeError('event unavailable')
    event = parse_json(event_path.read_bytes())
    try:
        pr = event['pull_request']
        if (type(event.get('number')) is not int or event['number'] != identity.number
                or event['repository']['full_name'] != REPOSITORY or pr['number'] != identity.number
                or pr['state'] != 'open' or pr['head']['sha'] != identity.head
                or pr['head']['ref'] != identity.branch or pr['head']['repo']['full_name'] != REPOSITORY
                or pr['base']['sha'] != identity.base or pr['base']['ref'] != 'main'
                or pr['base']['repo']['full_name'] != REPOSITORY):
            raise ScopeError('event identity changed')
    except (KeyError, TypeError):
        raise ScopeError('event unavailable') from None
    return identity


def stop_requested(root: Path) -> bool:
    return (os.environ.get('CONTROL_PLANE_STOP', '').strip().lower() in ('1', 'true', 'yes', 'stop')
            or os.path.lexists(root / 'STOP'))


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    try:
        if stop_requested(root):
            raise ScopeError('stopped')
        identity = identity_from_environment()
        token = os.environ.get('GH_TOKEN', '')
        verify_checkout(root, identity)
        verify_live(identity, token)
        if stop_requested(root):
            raise ScopeError('stopped')
        verify_checkout(root, identity)
    except (ScopeError, OSError, ValueError, TypeError, subprocess.SubprocessError):
        print('Scoped PR authorization or checkout unavailable.', file=sys.stderr)
        return 1
    print('Scoped exact-head authorization revalidated; no protected or history blob access authorized.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
