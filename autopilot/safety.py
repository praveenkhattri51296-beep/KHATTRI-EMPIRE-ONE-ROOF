"""Fail-closed local/CI safety controls."""
from __future__ import annotations

import os
from pathlib import Path


class CycleBlocked(RuntimeError):
    """The requested local cycle cannot run safely."""


class CycleStopped(CycleBlocked):
    """A STOP signal prevents starting a new cycle."""


def stop_requested(root: Path) -> tuple[bool, str | None]:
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
