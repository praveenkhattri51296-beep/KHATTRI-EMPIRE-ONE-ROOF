#!/usr/bin/env python3
"""Verify only reviewed, exact-HEAD source in a sparse disposable checkout.

The checks here use current-tree metadata and read only explicitly pinned
non-protected source files. They do not inspect history and cannot rule out
historical aliases. A successful check is therefore not, by itself, a checkout
or protected-backup authorization.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
from types import MappingProxyType
from typing import Callable, Mapping

try:
    from scripts import pr_change_metadata as metadata
    from scripts import protected_checkout_scope as scope
except ModuleNotFoundError:
    import pr_change_metadata as metadata
    import protected_checkout_scope as scope

MAX_SOURCE_BYTES = 2_000_000
MAX_SOURCE_FILES = 1_000
MAX_POLICY_BYTES = 500_000
SHA256 = re.compile(r'[0-9a-f]{64}\Z')


class CheckoutError(ValueError):
    """The reviewed current-tree checkout could not be established safely."""


@dataclass(frozen=True)
class SourcePin:
    git_oid: str = field(repr=False)
    sha256: str = field(repr=False)
    mode: str


@dataclass(frozen=True)
class ReviewedPolicy:
    sources: Mapping[str, SourcePin] = field(repr=False)
    separately_bound_paths: frozenset[str] = field(repr=False)
    complete_for_full_validation: bool = field(default=False, init=False)
    checkout_authorized: bool = field(default=False, init=False)
    historical_aliases_checked: bool = field(default=False, init=False)

    def __bool__(self) -> bool:
        return False


@dataclass(frozen=True)
class CheckoutSummary:
    changed_path_count: int
    reviewed_source_count: int
    checkout_authorized: bool = field(default=False, init=False)
    historical_aliases_checked: bool = field(default=False, init=False)
    protected_backup_verified: bool = field(default=False, init=False)
    exact_base_head_comparison_verified: bool = field(default=False, init=False)
    upstream_changed_paths_complete: bool = field(default=False, init=False)

    def __bool__(self) -> bool:
        return False


def _validate_reviewed_sources(reviewed: Mapping[str, SourcePin]) -> dict[str, SourcePin]:
    if not isinstance(reviewed, Mapping) or not 0 < len(reviewed) <= MAX_SOURCE_FILES:
        raise CheckoutError('reviewed source allowlist unavailable')
    result = dict(reviewed)
    try:
        metadata._validate_policy(frozenset(result))
    except metadata.MetadataError:
        raise CheckoutError('reviewed source allowlist invalid') from None
    if any(not isinstance(pin, SourcePin) or not isinstance(pin.git_oid, str)
           or not scope.OID.fullmatch(pin.git_oid) or not isinstance(pin.sha256, str)
           or not SHA256.fullmatch(pin.sha256) or pin.mode not in ('100644', '100755') for pin in result.values()):
        raise CheckoutError('reviewed source pins invalid')
    return result


def parse_reviewed_policy(raw: bytes, expected_sha256: str) -> ReviewedPolicy:
    """Parse an externally pinned, explicitly incomplete source policy.

    The expected digest must come from a separately reviewed trust anchor, not
    from the same untrusted file. This parser never upgrades the incomplete
    policy to checkout authorization.
    """
    if (not isinstance(raw, bytes) or len(raw) > MAX_POLICY_BYTES or not isinstance(expected_sha256, str)
            or not SHA256.fullmatch(expected_sha256)
            or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected_sha256)):
        raise CheckoutError('reviewed policy digest mismatch')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=metadata._object_without_duplicates,
                          parse_constant=metadata._reject_json_constant)
        keys = {'schema_version', 'scope', 'complete_for_full_validation', 'checkout_authorized',
                'historical_aliases_checked', 'separately_bound_paths', 'separate_binding_verified', 'sources'}
        if (not isinstance(data, dict) or set(data) != keys or type(data['schema_version']) is not int
                or data['schema_version'] != 1 or data['scope'] != 'SYNTHETIC_REGRESSION_INPUTS_ONLY'
                or data['complete_for_full_validation'] is not False or data['checkout_authorized'] is not False
                or data['historical_aliases_checked'] is not False or data['separate_binding_verified'] is not False
                or not isinstance(data['separately_bound_paths'], list) or not isinstance(data['sources'], list)):
            raise CheckoutError('reviewed policy is incomplete or ambiguous')
        bound = data['separately_bound_paths']
        required_bound = {'.github/workflows/control-plane.yml', 'config/reviewed-source-allowlist.json'}
        if len(bound) != len(required_bound) or set(bound) != required_bound:
            raise CheckoutError('reviewed policy is incomplete or ambiguous')
        pins: dict[str, SourcePin] = {}
        for item in data['sources']:
            if not isinstance(item, dict) or set(item) != {'path', 'git_oid', 'sha256', 'mode'}:
                raise CheckoutError('reviewed policy is incomplete or ambiguous')
            path = item['path']
            if not isinstance(path, str) or path in pins:
                raise CheckoutError('reviewed policy is incomplete or ambiguous')
            pins[path] = SourcePin(git_oid=item['git_oid'], sha256=item['sha256'], mode=item['mode'])
        pins = _validate_reviewed_sources(pins)
        if not {p.casefold() for p in pins}.isdisjoint({p.casefold() for p in required_bound}):
            raise CheckoutError('reviewed policy is incomplete or ambiguous')
        return ReviewedPolicy(sources=MappingProxyType(pins), separately_bound_paths=frozenset(bound))
    except (UnicodeError, ValueError, TypeError, KeyError, RecursionError):
        raise CheckoutError('reviewed policy is incomplete or ambiguous') from None


def inspect_current_tree(entries: dict[str, tuple[str, str]], reviewed: Mapping[str, SourcePin]) -> dict[str, str]:
    """Validate current metadata and return expected source modes only."""
    pins = _validate_reviewed_sources(reviewed)
    if (not isinstance(entries, dict) or not scope.EXCLUDED_PATHS <= entries.keys()
            or not pins.keys() <= entries.keys() or len(entries) > scope.MAX_PATHS):
        raise CheckoutError('current-tree metadata incomplete')
    for path, item in entries.items():
        if (not isinstance(path, str) or not metadata._valid_path(path) or not isinstance(item, tuple)
                or len(item) != 2 or item[0] not in ('100644', '100755')
                or not isinstance(item[1], str) or not scope.OID.fullmatch(item[1])):
            raise CheckoutError('current-tree metadata ambiguous')
    if len({path.casefold() for path in entries}) != len(entries):
        raise CheckoutError('current-tree metadata ambiguous')
    excluded_oids = {entries[path][1] for path in scope.EXCLUDED_PATHS}
    modes = {}
    for path, pin in pins.items():
        mode, actual_oid = entries[path]
        if mode != pin.mode or actual_oid != pin.git_oid or actual_oid in excluded_oids:
            raise CheckoutError('reviewed source metadata does not match')
        modes[path] = mode
    return modes


def _check_materialized_names(root_fd: int, expected: set[str]) -> None:
    """Check names only, using no-follow directory descriptors."""
    directories = {''}
    for path in expected:
        parts = path.split('/')
        directories.update('/'.join(parts[:i]) for i in range(1, len(parts)))
    found: set[str] = set()
    pending = [('', os.dup(root_fd))]
    try:
        while pending:
            prefix, directory_fd = pending.pop()
            try:
                with os.scandir(directory_fd) as iterator:
                    for entry in iterator:
                        relative = prefix + '/' + entry.name if prefix else entry.name
                        if not prefix and entry.name == '.git':
                            if not entry.is_dir(follow_symlinks=False):
                                raise CheckoutError('checkout metadata directory is invalid')
                            continue
                        if relative in directories:
                            child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                            dir_fd=directory_fd)
                            pending.append((relative, child))
                        elif relative in expected:
                            if not entry.is_file(follow_symlinks=False):
                                raise CheckoutError('reviewed source entry is invalid')
                            found.add(relative)
                        else:
                            # Do not follow or open an unexpected or protected name.
                            raise CheckoutError('checkout contains an unapproved entry')
            finally:
                os.close(directory_fd)
    except OSError:
        raise CheckoutError('checkout names unavailable') from None
    finally:
        for _, directory_fd in pending:
            os.close(directory_fd)
    if found != expected:
        raise CheckoutError('reviewed source entries are incomplete')


def _hash_source_beneath(root_fd: int, path: str, mode: str) -> SourcePin:
    """Hash one reviewed file via no-follow directory descriptors."""
    if not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY'):
        raise CheckoutError('safe source access unavailable')
    parts = path.split('/')
    parent = os.dup(root_fd)
    file_fd = None
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent)
            parent = child
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        before = os.fstat(file_fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > MAX_SOURCE_BYTES
                or (bool(before.st_mode & 0o111) != (mode == '100755'))):
            raise CheckoutError('reviewed source entry is invalid')
        git_digest = hashlib.sha1(b'blob ' + str(before.st_size).encode('ascii') + b'\0')
        source_digest = hashlib.sha256()
        total = 0
        while True:
            chunk = os.read(file_fd, min(65_536, MAX_SOURCE_BYTES + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_SOURCE_BYTES:
                raise CheckoutError('reviewed source entry exceeds budget')
            git_digest.update(chunk)
            source_digest.update(chunk)
        after = os.fstat(file_fd)
        if (total != before.st_size or after.st_size != before.st_size
                or after.st_mtime_ns != before.st_mtime_ns or after.st_ctime_ns != before.st_ctime_ns
                or after.st_ino != before.st_ino or after.st_dev != before.st_dev):
            raise CheckoutError('reviewed source entry changed during verification')
        return SourcePin(git_oid=git_digest.hexdigest(), sha256=source_digest.hexdigest(), mode=mode)
    except OSError:
        raise CheckoutError('reviewed source entry unavailable') from None
    finally:
        if file_fd is not None:
            os.close(file_fd)
        os.close(parent)


def verify_reviewed_worktree(root: Path, reviewed: Mapping[str, SourcePin], modes: Mapping[str, str]) -> None:
    pins = _validate_reviewed_sources(reviewed)
    if not isinstance(modes, dict) or set(modes) != set(pins):
        raise CheckoutError('reviewed source metadata incomplete')
    if any(mode not in ('100644', '100755') for mode in modes.values()):
        raise CheckoutError('reviewed source metadata ambiguous')
    root = Path(root)
    if not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY'):
        raise CheckoutError('safe source access unavailable')
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise CheckoutError('checkout root unavailable') from None
    try:
        _check_materialized_names(root_fd, set(pins))
        for path, pin in pins.items():
            if _hash_source_beneath(root_fd, path, modes[path]) != pin:
                raise CheckoutError('reviewed source does not match exact HEAD')
        _check_materialized_names(root_fd, set(pins))
    finally:
        os.close(root_fd)


def verify_exact_head_checkout(root: Path, identity: metadata.PRIdentity,
                               fetch_page: Callable[[str | None], dict],
                               allowed_changes: frozenset[str],
                               reviewed_sources: Mapping[str, SourcePin]) -> CheckoutSummary:
    """Bind PR metadata, HEAD, current tree and pinned source; never authorize checkout."""
    try:
        summary = metadata.verify_exact_head_metadata(root, identity, fetch_page, allowed_changes)
        if (not isinstance(summary, metadata.MetadataSummary)
                or summary.exact_base_head_comparison_verified is not True
                or summary.upstream_changed_paths_complete is not True):
            raise CheckoutError('exact base-to-head metadata is not proven')
        raw = scope._git_metadata(root, 'ls-tree', '-r', '-z', identity.head_sha)
        entries = scope.parse_tree(raw)
        modes = inspect_current_tree(entries, reviewed_sources)
        verify_reviewed_worktree(root, reviewed_sources, modes)
        metadata.verify_checked_out_head(root, identity)
    except (OSError, scope.ScopeError, metadata.MetadataError, CheckoutError):
        raise CheckoutError('exact-HEAD checkout validation blocked') from None
    return CheckoutSummary(changed_path_count=summary.changed_count, reviewed_source_count=len(reviewed_sources))
