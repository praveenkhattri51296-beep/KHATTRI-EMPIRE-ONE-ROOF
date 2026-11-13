#!/usr/bin/env python3
"""Fail-closed path authorization primitives for *explicitly scoped* secret review.

A positive decision is not a secret-scan result. An exact reviewed allowlist is
required; it must never be derived automatically from arbitrary historical
paths. These helpers do not enumerate history or archives and do not print data.
"""
from __future__ import annotations

import io
import os
import re
import stat
import zipfile
from pathlib import Path

BLOCKED = 'BLOCKED_UNAUTHORIZED_SCOPE'
AUTHORIZED = 'AUTHORIZED_EXACT_PATH'
MAX_BYTES = 2_000_000
# Defense in depth only. These patterns cannot identify every ambiguous item;
# exact human-reviewed allowlists and separate archive-member lists are mandatory.
EXCLUDED = re.compile(r'(trading|finance|financial|money|bank|tax|jarvis)', re.IGNORECASE)
SAFE_CHARS = re.compile(r'[A-Za-z0-9_./-]+\Z')


def safe_relative(path: object) -> bool:
    if not isinstance(path, str) or not path or len(path) > 1024 or not SAFE_CHARS.fullmatch(path):
        return False
    parts = path.split('/')
    return all(part not in ('', '.', '..') for part in parts) and not EXCLUDED.search(path)


def authorize_file(path: object, approved_paths: object) -> str:
    if (not safe_relative(path) or not isinstance(approved_paths, frozenset)
            or not all(safe_relative(p) for p in approved_paths)):
        return BLOCKED
    return AUTHORIZED if path in approved_paths else BLOCKED


def authorize_archive_chain(archive: object, members: object, approved_chains: object) -> str:
    # Every nested member, not just its outer ZIP, requires an exact reviewed tuple.
    if (not safe_relative(archive) or not isinstance(members, tuple) or not 1 <= len(members) <= 4
            or not all(safe_relative(member) for member in members)
            or not isinstance(approved_chains, frozenset)):
        return BLOCKED
    chain = (archive, *members)
    return AUTHORIZED if chain in approved_chains else BLOCKED


def read_approved(root: Path, relative: str, approved_paths: frozenset[str], limit: int = MAX_BYTES) -> bytes:
    """Read one explicitly approved regular file; reject symlinks and hardlinks.

    Directory descriptors and O_NOFOLLOW prevent path components being swapped
    to symlinks during traversal on supported POSIX systems. Concurrent edits to
    an already open file are not authenticated. No paths or values are logged.
    """
    if (authorize_file(relative, approved_paths) != AUTHORIZED or type(limit) is not int
            or not 0 <= limit <= MAX_BYTES or not hasattr(os, 'O_NOFOLLOW')
            or not hasattr(os, 'O_DIRECTORY')):
        raise PermissionError(BLOCKED)
    root = Path(os.path.abspath(root))
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise PermissionError(BLOCKED)
    descriptors = []
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(fd)
        parts = relative.split('/')
        for part in parts[:-1]:
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            descriptors.append(fd)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0), dir_fd=fd)
        descriptors.append(fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise PermissionError(BLOCKED)
        chunks = bytearray()
        while len(chunks) <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - len(chunks)))
            if not chunk:
                break
            chunks.extend(chunk)
        if len(chunks) > limit:
            raise PermissionError(BLOCKED)
        return bytes(chunks)
    except OSError as exc:
        raise PermissionError(BLOCKED) from exc
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def read_approved_archive_member(root: Path, archive: str, members: tuple[str, ...],
                                 approved_paths: frozenset[str], approved_chains: frozenset[tuple[str, ...]],
                                 limit: int = MAX_BYTES) -> bytes:
    """Read only the exact approved nested member, entirely in memory; never extract."""
    if (authorize_archive_chain(archive, members, approved_chains) != AUTHORIZED
            or type(limit) is not int or not 0 <= limit <= MAX_BYTES):
        raise PermissionError(BLOCKED)
    data = read_approved(root, archive, approved_paths)
    try:
        for member in members:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = z.infolist()
                if len(infos) > 4096:
                    raise PermissionError(BLOCKED)
                matches = [info for info in infos if info.filename == member]
                if len(matches) != 1:
                    raise PermissionError(BLOCKED)
                info = matches[0]
                mode = (info.external_attr >> 16) & 0o170000
                if (info.is_dir() or info.flag_bits & 1 or mode not in (0, stat.S_IFREG)
                        or info.file_size > limit or info.file_size > max(1, info.compress_size) * 200):
                    raise PermissionError(BLOCKED)
                with z.open(info) as stream:
                    data = stream.read(limit + 1)
                if len(data) != info.file_size or len(data) > limit:
                    raise PermissionError(BLOCKED)
        return data
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError) as exc:
        raise PermissionError(BLOCKED) from exc
