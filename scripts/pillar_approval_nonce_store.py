#!/usr/bin/env python3
"""Small local, fail-closed replay store for non-CH1 owner approvals.

This is a local prototype for tests and owner-operated workflows, not a managed
or multi-host nonce service. It requires an existing owner-only directory and
uses O_EXCL so concurrent processes cannot claim the same pillar/nonce twice.
Claims are intentionally never auto-deleted; deleting one could re-enable a
replayed approval. Production callers should provide a durable transactional
store with equivalent or stronger semantics.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Any

APPROVABLE_PILLARS = frozenset({"CH2", "FACEBOOK", "INSTAGRAM", "CH3"})
HEX64 = re.compile(r"^[a-f0-9]{64}$")
UTC_SECONDS = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


class NonceStoreError(RuntimeError):
    """The local nonce store could not safely provide durable replay protection."""


def _open_private_directory(path: Path) -> int:
    """Open an existing private directory by descriptor without following links."""
    if (
        os.name != "posix"
        or not hasattr(os, "geteuid")
        or not all(hasattr(os, name) for name in ("O_NOFOLLOW", "O_DIRECTORY"))
        or os.open not in os.supports_dir_fd
    ):
        raise NonceStoreError("safe local nonce storage is unavailable")
    try:
        requested = Path(path)
        if ".." in requested.parts:
            raise NonceStoreError("nonce-store parent traversal is not permitted")
        absolute = requested if requested.is_absolute() else Path.cwd() / requested
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        directory_fd = os.open("/", flags)
        try:
            for component in absolute.parts[1:]:
                child_fd = os.open(component, flags, dir_fd=directory_fd)
                os.close(directory_fd)
                directory_fd = child_fd
            info = os.fstat(directory_fd)
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise NonceStoreError("nonce-store directory must be owner-only and mode 0700")
            result = directory_fd
            directory_fd = -1
            return result
        finally:
            if directory_fd >= 0:
                os.close(directory_fd)
    except NonceStoreError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise NonceStoreError("nonce-store directory is missing or unsafe") from exc


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_uid,
        info.st_gid,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


class FileNonceStore:
    """Atomically claim a nonce once per pillar in a protected local directory."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def claim(self, pillar: str, nonce: str, expires_at: str) -> bool:
        """Persist a replay marker; return False for any pre-existing marker.

        Any failure after creation leaves the marker in place. That can make an
        approval unusable, but cannot turn an uncertain write into a replayable
        approval. A store outage always fails closed at the caller.
        """
        if (
            type(pillar) is not str
            or pillar not in APPROVABLE_PILLARS
            or type(nonce) is not str
            or not HEX64.fullmatch(nonce)
        ):
            raise NonceStoreError("nonce claim fields are invalid")
        if type(expires_at) is not str or not UTC_SECONDS.fullmatch(expires_at):
            raise NonceStoreError("nonce expiration is invalid")
        try:
            from datetime import datetime

            datetime.strptime(expires_at, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise NonceStoreError("nonce expiration is invalid") from exc

        # Include the pillar in the path so two pillars cannot share a replay
        # namespace even if an operator points both at one directory.
        opaque_nonce = hashlib.sha256(bytes.fromhex(nonce)).hexdigest()
        name = f"{pillar.lower()}-{opaque_nonce}.claim"
        document: dict[str, Any] = {
            "schema": "PILLAR_OWNER_APPROVAL_NONCE_V1",
            "pillar": pillar,
            "nonce": nonce,
            "expires_at": expires_at,
        }
        encoded = (json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
        directory_fd = _open_private_directory(self.directory)
        claim_fd = -1
        created: os.stat_result | None = None
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
            try:
                claim_fd = os.open(name, flags, 0o600, dir_fd=directory_fd)
            except FileExistsError:
                return False
            os.fchmod(claim_fd, 0o600)
            created = os.fstat(claim_fd)
            if (
                not stat.S_ISREG(created.st_mode)
                or created.st_uid != os.geteuid()
                or created.st_nlink != 1
                or stat.S_IMODE(created.st_mode) != 0o600
            ):
                raise NonceStoreError("new nonce marker is unsafe")
            view = memoryview(encoded)
            while view:
                written = os.write(claim_fd, view)
                if written <= 0:
                    raise NonceStoreError("nonce marker write failed")
                view = view[written:]
            os.fsync(claim_fd)
            after = os.fstat(claim_fd)
            current = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if (
                _identity(created)[:6] != _identity(after)[:6]
                or after.st_size != len(encoded)
                or after.st_nlink != 1
                or _identity(after) != _identity(current)
            ):
                raise NonceStoreError("nonce marker changed during claim")
            os.fsync(directory_fd)
            return True
        except NonceStoreError:
            raise
        except OSError as exc:
            raise NonceStoreError("durable nonce claim failed") from exc
        finally:
            if claim_fd >= 0:
                os.close(claim_fd)
            os.close(directory_fd)
