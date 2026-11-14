#!/usr/bin/env python3
"""Verify exact-PR changed-path metadata without reading repository history.

This module requests only PR identities, pagination data, path names, and
change types from GitHub GraphQL. It never requests patches or blob contents.
A successful metadata check is not a checkout authorization or a backup proof.
Callers must separately establish a reviewed checkout allowlist and verify the
exact checked-out HEAD before running any validation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import ssl
import subprocess
from typing import Callable, Iterable
import urllib.error
import urllib.request

try:
    from scripts import protected_checkout_scope as scope
except ModuleNotFoundError:  # Direct execution from the scripts directory.
    import protected_checkout_scope as scope


GRAPHQL_URL = 'https://api.github.com/graphql'
# No blob, diff, patch, body, commit message, or source-content field is queried.
GRAPHQL_QUERY = '''
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      number state isCrossRepository baseRefOid
            baseRef { target { __typename oid } } headRefOid
            headRef { target { __typename oid } } changedFiles
      baseRepository { nameWithOwner }
      headRepository { nameWithOwner }
      files(first: 100, after: $after) {
        totalCount
        pageInfo { hasNextPage endCursor }
        nodes { path changeType }
      }
    }
  }
}
'''
OID = re.compile(r'[0-9a-f]{40}\Z')
REPOSITORY = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z')
VALID_PATH = re.compile(r'[A-Za-z0-9._/ -]+\Z')
WINDOWS_RESERVED = re.compile(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?\Z', re.IGNORECASE)
MAX_RESPONSE_BYTES = 1_000_000
MAX_CHANGED_FILES = 2_999  # Reject the provider's 3,000-file endpoint limit.
MAX_PAGES = 30
PAGE_SIZE = 100
ALLOWED_CHANGE_TYPES = frozenset({'ADDED', 'MODIFIED', 'DELETED'})


class MetadataError(ValueError):
    """Metadata was unavailable, incomplete, ambiguous, or out of scope."""


@dataclass(frozen=True)
class PRIdentity:
    repository: str = field(repr=False)
    number: int
    base_sha: str = field(repr=False)
    head_sha: str = field(repr=False)


@dataclass(frozen=True)
class MetadataSummary:
    changed_count: int
    # Metadata verification alone never approves a clone or a checkout.
    checkout_authorized: bool = field(default=False, init=False)
    backup_receipt_verified: bool = field(default=False, init=False)
    historical_areas_inspected: bool = field(default=False, init=False)
    exact_base_head_comparison_verified: bool = field(default=False, init=False)
    upstream_changed_paths_complete: bool = field(default=False, init=False)

    def __bool__(self) -> bool:
        return False


def _valid_path(path: object) -> bool:
    if not isinstance(path, str) or len(path) > 1024 or not VALID_PATH.fullmatch(path):
        return False
    parts = path.split('/')
    return bool(parts) and all(
        part not in ('', '.', '..') and not part.endswith((' ', '.'))
        and part.casefold() != '.git' and not WINDOWS_RESERVED.fullmatch(part)
        for part in parts
    )


def validate_identity(identity: PRIdentity) -> None:
    if not isinstance(identity, PRIdentity) or not isinstance(identity.repository, str):
        raise MetadataError('invalid PR identity')
    if not REPOSITORY.fullmatch(identity.repository):
        raise MetadataError('invalid PR identity')
    owner, name = identity.repository.split('/')
    if owner in ('.', '..') or name in ('.', '..'):
        raise MetadataError('invalid PR identity')
    if type(identity.number) is not int or not 0 < identity.number < 2**31:
        raise MetadataError('invalid PR identity')
    if (not isinstance(identity.base_sha, str) or not OID.fullmatch(identity.base_sha)
            or not isinstance(identity.head_sha, str) or not OID.fullmatch(identity.head_sha)):
        raise MetadataError('invalid PR identity')


def identity_from_event_env(env: dict[str, str]) -> PRIdentity:
    """Consume explicitly passed PR event fields; do not parse PR body or patches."""
    if env.get('GITHUB_ACTIONS') != 'true' or env.get('GITHUB_EVENT_NAME') != 'pull_request':
        raise MetadataError('an exact PR event is required')
    number = env.get('PR_NUMBER', '')
    if (not isinstance(number, str) or len(number) > 10 or not number.isascii()
            or not number.isdecimal() or number.startswith('0')):
        raise MetadataError('invalid PR identity')
    identity = PRIdentity(env.get('GITHUB_REPOSITORY', ''), int(number),
                          env.get('PR_BASE_SHA', ''), env.get('PR_HEAD_SHA', ''))
    validate_identity(identity)
    return identity


def _object_without_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise MetadataError('duplicate metadata field')
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    raise MetadataError('invalid metadata value')


def decode_api_response(raw: bytes) -> dict:
    if not isinstance(raw, bytes) or len(raw) > MAX_RESPONSE_BYTES:
        raise MetadataError('metadata response unavailable or over budget')
    try:
        decoded = json.loads(raw.decode('utf-8'), object_pairs_hook=_object_without_duplicates,
                             parse_constant=_reject_json_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise MetadataError('invalid metadata response') from None
    if not isinstance(decoded, dict) or decoded.get('errors'):
        raise MetadataError('metadata response unavailable')
    return decoded


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def github_page_fetcher(identity: PRIdentity, token: str) -> Callable[[str | None], dict]:
    """Create a fixed-origin metadata-only GraphQL transport.

    The endpoint, query and selected fields are fixed. Proxy environment
    variables and redirects are disabled, and neither credentials nor response
    data are printed or included in errors.
    """
    validate_identity(identity)
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise MetadataError('metadata access unavailable')
    owner, name = identity.repository.split('/')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                         urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def fetch(after: str | None) -> dict:
        if after is not None and (not isinstance(after, str) or not 0 < len(after) <= 1024):
            raise MetadataError('invalid pagination metadata')
        variables = {'owner': owner, 'name': name, 'number': identity.number, 'after': after}
        body = json.dumps({'query': GRAPHQL_QUERY, 'variables': variables}, separators=(',', ':')).encode('utf-8')
        request = urllib.request.Request(GRAPHQL_URL, data=body, method='POST', headers={
            'Authorization': 'Bearer ' + token,
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'User-Agent': 'repository-safe-pr-metadata',
        })
        try:
            with opener.open(request, timeout=30) as response:
                if response.status != 200:
                    raise MetadataError('metadata access unavailable')
                length = response.headers.get('Content-Length')
                if length is not None and (not length.isdecimal() or int(length) > MAX_RESPONSE_BYTES):
                    raise MetadataError('metadata response over budget')
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except (OSError, urllib.error.URLError, ValueError):
            raise MetadataError('metadata access unavailable') from None
        return decode_api_response(raw)

    return fetch


def _validate_policy(allowed_paths: Iterable[str]) -> frozenset[str]:
    # Runtime callers must supply an explicitly reviewed list, not a pattern or
    # a current-tree scan. A successful list check is not source approval.
    if (not isinstance(allowed_paths, (set, frozenset)) or not allowed_paths
            or len(allowed_paths) > scope.MAX_PATHS):
        raise MetadataError('reviewed allowlist is unavailable')
    allowed = frozenset(allowed_paths)
    if any(not _valid_path(path) for path in allowed):
        raise MetadataError('invalid reviewed allowlist')
    folded = {path.casefold() for path in allowed}
    excluded = {path.casefold() for path in scope.EXCLUDED_PATHS}
    if len(folded) != len(allowed) or not folded.isdisjoint(excluded):
        raise MetadataError('invalid reviewed allowlist')
    if any(path.lower().endswith(scope.ARCHIVE_SUFFIXES) for path in allowed):
        raise MetadataError('invalid reviewed allowlist')
    return allowed


def _pr_from_page(page: object, identity: PRIdentity) -> dict:
    try:
        if not isinstance(page, dict) or set(page) != {'data'}:
            raise MetadataError('metadata response unavailable')
        data = page['data']; repository = data['repository']; pr = repository['pullRequest']
        fields = {'number', 'state', 'isCrossRepository', 'baseRefOid', 'headRefOid',
                  'baseRepository', 'headRepository', 'changedFiles', 'files', 'baseRef', 'headRef'}
        if (not isinstance(data, dict) or set(data) != {'repository'}
                or not isinstance(repository, dict) or set(repository) != {'pullRequest'}
                or not isinstance(pr, dict) or set(pr) != fields
                or not isinstance(pr['baseRepository'], dict) or set(pr['baseRepository']) != {'nameWithOwner'}
                or not isinstance(pr['headRepository'], dict) or set(pr['headRepository']) != {'nameWithOwner'}):
            raise MetadataError('metadata response unavailable')
        for ref_name, expected_oid in (('baseRef', identity.base_sha), ('headRef', identity.head_sha)):
            ref = pr[ref_name]
            if (not isinstance(ref, dict) or set(ref) != {'target'}
                    or not isinstance(ref['target'], dict) or set(ref['target']) != {'__typename', 'oid'}
                    or ref['target']['__typename'] != 'Commit' or ref['target']['oid'] != expected_oid):
                raise MetadataError('branch reference does not match event identity')
        if (type(pr['number']) is not int or pr['number'] != identity.number
                or pr['state'] != 'OPEN' or pr['isCrossRepository'] is not False
                or pr['baseRefOid'] != identity.base_sha or pr['headRefOid'] != identity.head_sha
                or pr['baseRepository']['nameWithOwner'] != identity.repository
                or pr['headRepository']['nameWithOwner'] != identity.repository):
            raise MetadataError('PR identity changed or is not authorized')
        return pr
    except (KeyError, TypeError, AttributeError):
        raise MetadataError('metadata response incomplete') from None


def _collect_once(identity: PRIdentity, fetch_page: Callable[[str | None], dict],
                  allowed: frozenset[str]) -> tuple[tuple[str, str], ...]:
    cursor: str | None = None
    seen_cursors: set[str] = set()
    seen_paths: set[str] = set()
    changes: list[tuple[str, str]] = []
    expected_count: int | None = None
    excluded = {path.casefold() for path in scope.EXCLUDED_PATHS}
    for _ in range(MAX_PAGES):
        try:
            try:
                page = fetch_page(cursor)
            except Exception:
                raise MetadataError('metadata access unavailable') from None
            pr = _pr_from_page(page, identity)
            total = pr['changedFiles']; files = pr['files']
            if (type(total) is not int or not 0 <= total <= MAX_CHANGED_FILES
                    or not isinstance(files, dict) or set(files) != {'totalCount', 'nodes', 'pageInfo'}
                    or type(files['totalCount']) is not int or files['totalCount'] != total):
                raise MetadataError('changed-path metadata is incomplete')
            if expected_count is None:
                expected_count = total
            elif total != expected_count:
                raise MetadataError('changed-path metadata changed')
            nodes = files['nodes']; page_info = files['pageInfo']
            if (not isinstance(nodes, list) or len(nodes) > PAGE_SIZE
                    or not isinstance(page_info, dict) or set(page_info) != {'hasNextPage', 'endCursor'}
                    or type(page_info['hasNextPage']) is not bool):
                raise MetadataError('changed-path metadata is incomplete')
            for node in nodes:
                if not isinstance(node, dict) or set(node) != {'path', 'changeType'}:
                    raise MetadataError('changed-path metadata is ambiguous')
                path, change_type = node['path'], node['changeType']
                if not _valid_path(path) or not isinstance(change_type, str) or change_type not in ALLOWED_CHANGE_TYPES:
                    # Renames and copies are rejected: GraphQL does not expose
                    # the previous path, so their boundary cannot be proven.
                    raise MetadataError('changed-path metadata is ambiguous')
                folded = path.casefold()
                if folded in seen_paths or folded in excluded or path not in allowed:
                    raise MetadataError('changed path is duplicated or outside approved scope')
                seen_paths.add(folded)
                changes.append((path, change_type))
                if len(changes) > total:
                    raise MetadataError('changed-path metadata is incomplete')
            has_next = page_info['hasNextPage']
            next_cursor = page_info['endCursor']
            if next_cursor is not None and (not isinstance(next_cursor, str) or not 0 < len(next_cursor) <= 1024):
                raise MetadataError('invalid pagination metadata')
            if not has_next:
                if len(changes) != total:
                    raise MetadataError('changed-path metadata is incomplete')
                return tuple(sorted(changes))
            if (not nodes or not isinstance(next_cursor, str) or not 0 < len(next_cursor) <= 1024
                    or next_cursor in seen_cursors):
                raise MetadataError('invalid pagination metadata')
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        except (KeyError, TypeError, AttributeError):
            raise MetadataError('metadata response incomplete') from None
    raise MetadataError('metadata page budget exceeded')


def verify_pr_metadata(identity: PRIdentity, fetch_page: Callable[[str | None], dict],
                       allowed_paths: Iterable[str]) -> MetadataSummary:
    """Require two complete, identical exact-identity metadata snapshots."""
    validate_identity(identity)
    allowed = _validate_policy(allowed_paths)
    first = _collect_once(identity, fetch_page, allowed)
    second = _collect_once(identity, fetch_page, allowed)
    if first != second:
        raise MetadataError('changed-path metadata changed')
    return MetadataSummary(changed_count=len(first))


def verify_checked_out_head(root: Path, identity: PRIdentity) -> None:
    """Compare current HEAD only; deny Git transport and replacement objects."""
    validate_identity(identity)
    try:
        head = scope._git_metadata(root, 'rev-parse', '--verify', 'HEAD').decode('ascii').strip()
    except (OSError, UnicodeError, scope.ScopeError, subprocess.SubprocessError):
        raise MetadataError('checked-out HEAD unavailable') from None
    if not OID.fullmatch(head) or head != identity.head_sha:
        raise MetadataError('checked-out HEAD does not match PR event')


def verify_exact_head_metadata(root: Path, identity: PRIdentity, fetch_page: Callable[[str | None], dict],
                               allowed_paths: Iterable[str]) -> MetadataSummary:
    """Bind complete PR metadata to HEAD before and after the API checks.

    This does not inspect worktree contents or authorize their checkout.
    """
    verify_checked_out_head(root, identity)
    summary = verify_pr_metadata(identity, fetch_page, allowed_paths)
    verify_checked_out_head(root, identity)
    return summary
