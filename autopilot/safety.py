"""Fail-closed local/CI safety controls."""
from __future__ import annotations

import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

try:
    import fcntl
except ImportError:  # Unsupported platforms fail closed rather than run unlocked.
    fcntl = None


class CycleBlocked(RuntimeError):
    """The requested local cycle cannot run safely.

    ``actions_started`` is false only when the caller can establish a stop
    before its action phase; None means partial activity cannot be excluded.
    """

    def __init__(self, message: str, *, actions_started: bool | None = None):
        super().__init__(message)
        self.actions_started = actions_started


class CycleStopped(CycleBlocked):
    """A STOP signal prevents starting a new cycle."""


def hold_cycle_writes() -> None:
    """Unconditionally hold the current shared-root write cycle.

    The existing controller runs agents in one process with shared access; a
    configuration flag, fixture marker, or advisory lock cannot establish the
    requested cross-channel isolation.  There is intentionally no runtime
    switch to release this hold.  A future change needs separate review and
    evidence for the actual workload and deployment.
    """
    raise CycleBlocked("cycle writes held: isolation and verification are not established")


@contextmanager
def exclusive_cycle(root: Path) -> Iterator[None]:
    """Serialize cooperating Linux processes using the existing root directory.

    The lock is advisory, local-filesystem behavior must be validated, and old
    or noncooperating processes do not honor it. It never creates or removes a
    lock file. It is not a cross-host lease or a defense against a hostile user
    replacing the directory after the initial identity check.
    """
    if (not sys.platform.startswith('linux') or fcntl is None or not hasattr(os, 'geteuid')
            or not hasattr(os, 'O_DIRECTORY') or not hasattr(os, 'O_NOFOLLOW')):
        raise CycleBlocked('safe cross-process cycle locking is unavailable')
    fd = -1
    try:
        try:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)
            fd = os.open(root, flags)
            opened = os.fstat(fd)
            if (not stat.S_ISDIR(opened.st_mode) or opened.st_uid != os.geteuid()
                    or stat.S_IMODE(opened.st_mode) & 0o022):
                raise CycleBlocked('cycle directory ownership or permissions are unsafe')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current = os.stat(root, follow_symlinks=False)
            if (not stat.S_ISDIR(current.st_mode) or current.st_uid != os.geteuid()
                    or stat.S_IMODE(current.st_mode) & 0o022
                    or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)):
                raise CycleBlocked('cycle directory changed during lock acquisition')
        except OSError as exc:
            raise CycleBlocked('another cycle is running or safe locking is unavailable') from exc
        yield
    finally:
        # Close on every exception, including interruption during acquisition.
        # No shared lock pathname is removed or overwritten.
        if fd >= 0:
            os.close(fd)


def stop_requested(root: Path) -> tuple[bool, str | None]:
    # Missing or redirected workspace roots cannot establish the absence of
    # their STOP entry. This is an observation, not a filesystem lease.
    try:
        info = root.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            return True, 'workspace root is unsafe'
    except OSError:
        return True, 'workspace root could not be inspected'
    # A directory, broken symlink, or inaccessible STOP entry is not permission
    # to run. Do not follow the entry or assume it is a regular file.
    try:
        (root / "STOP").lstat()
        return True, "STOP entry present"
    except FileNotFoundError:
        pass
    except OSError:
        return True, "STOP entry could not be inspected"
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        return True, "CONTROL_PLANE_STOP requested"
    return False, None


def ensure_not_stopped(root: Path) -> None:
    stopped, reason = stop_requested(root)
    if stopped:
        raise CycleStopped(reason or "STOP requested")
