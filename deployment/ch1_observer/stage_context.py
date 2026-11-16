#!/usr/bin/env python3
"""Prepare one new minimal local CH1 observer build context; never deploy.

Only the exact source paths below are read. The pinned selection file contains
owner metadata, not media; it is included in the result and must be reviewed
before any later upload. No real media, archives, credentials, provider API,
controller, dashboard, cleanup or publication is touched. Filesystem checks
reduce accidental overwrites but are not a sandbox against another process with
the same OS identity. A failed write may leave a partial NEW directory; this
script never deletes it or replaces an existing path.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN_SHA256 = "49f347561879a0a334b8ceabdfaaf1bc0df2c507a3e37e6d7f27b6f49f68550e"
MAX_SOURCE_BYTES = 2_000_000
SOURCES = (
    ("deployment/ch1_observer/Dockerfile", "Dockerfile"),
    ("deployment/ch1_observer/.dockerignore", ".dockerignore"),
    ("autopilot/__init__.py", "autopilot/__init__.py"),
    ("autopilot/safety.py", "autopilot/safety.py"),
    ("scripts/ch1_continuity.py", "scripts/ch1_continuity.py"),
    ("scripts/ch1_session_observer.py", "scripts/ch1_session_observer.py"),
    ("config/ch1-selected-assets.json", "config/ch1-selected-assets.json"),
)


def _support_required() -> None:
    if (not sys.platform.startswith("linux") or not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY") or not hasattr(os, "geteuid")
            or os.open not in os.supports_dir_fd or os.mkdir not in os.supports_dir_fd
            or os.stat not in os.supports_dir_fd or os.stat not in os.supports_follow_symlinks):
        raise ValueError("safe staging unavailable")


def _directory(path: Path) -> int:
    """Open absolute directories component-by-component without following links."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("absolute non-traversing directory required")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    current = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=current)
            os.close(current)
            current = child
        return current
    except BaseException:
        os.close(current)
        raise


def _read_exact(root: Path, relative: str) -> bytes:
    path = Path(relative)
    if path.is_absolute() or not path.parts or any(part in {".", ".."} for part in path.parts):
        raise ValueError("invalid source")
    directory = _directory(root)
    fd = -1
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        for part in path.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path.parts[-1], flags, dir_fd=directory)
        before = os.fstat(fd)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_mode, item.st_nlink,
                                 item.st_size, item.st_mtime_ns, item.st_ctime_ns)
        named_before = os.stat(path.parts[-1], dir_fd=directory, follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_size < 0 or before.st_size > MAX_SOURCE_BYTES
                or identity(before) != identity(named_before)):
            raise ValueError("unsafe source")
        chunks: list[bytes] = []
        size = 0
        while size <= MAX_SOURCE_BYTES:
            chunk = os.read(fd, min(65_536, MAX_SOURCE_BYTES + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        after = os.fstat(fd)
        named_after = os.stat(path.parts[-1], dir_fd=directory, follow_symlinks=False)
        if (size > MAX_SOURCE_BYTES or size != before.st_size or identity(before) != identity(after)
                or identity(before) != identity(named_after)):
            raise ValueError("source changed during read")
        return b"".join(chunks)
    finally:
        if fd >= 0:
            os.close(fd)
        os.close(directory)


def _write_new(directory: int, name: str, contents: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(name, flags, 0o600, dir_fd=directory)
    try:
        view = memoryview(contents)
        while view:
            count = os.write(fd, view)
            if count <= 0:
                raise OSError("staging write failed")
            view = view[count:]
    finally:
        os.close(fd)


def prepare(root: Path, destination: Path) -> None:
    """Create destination once from a fixed allowlist; no replace or cleanup."""
    _support_required()
    root, destination = Path(root), Path(destination)
    if (not root.is_absolute() or not destination.is_absolute() or ".." in root.parts
            or ".." in destination.parts or not destination.name
            or destination == root or root in destination.parents):
        raise ValueError("unsafe staging destination")

    # Preflight all inputs before creating any output. Only the metadata pin
    # file, not the six selected media, is read or copied.
    files = {target: _read_exact(root, source) for source, target in SOURCES}
    if (hashlib.sha256(files["config/ch1-selected-assets.json"]).hexdigest() != PIN_SHA256
            or files["scripts/ch1_continuity.py"].count(
                f'PIN_SHA256 = "{PIN_SHA256}"'.encode("ascii")) != 1):
        raise ValueError("selection baseline changed")
    files["scripts/__init__.py"] = b""  # Prevent installed-package shadowing.

    parent = _directory(destination.parent)
    output = -1
    child_dirs: dict[str, int] = {}
    try:
        info = os.fstat(parent)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("destination parent must be private and owner-controlled")
        # mkdir fails if ANY existing file, directory or symlink has this name.
        os.mkdir(destination.name, 0o700, dir_fd=parent)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        output = os.open(destination.name, flags, dir_fd=parent)
        for name in ("autopilot", "scripts", "config"):
            os.mkdir(name, 0o700, dir_fd=output)
            child_dirs[name] = os.open(name, flags, dir_fd=output)
        for relative, raw in files.items():
            parts = relative.split("/")
            directory = output if len(parts) == 1 else child_dirs[parts[0]]
            _write_new(directory, parts[-1], raw)
    finally:
        for fd in child_dirs.values():
            os.close(fd)
        if output >= 0:
            os.close(output)
        os.close(parent)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare local CH1-only staging context; never deploy")
    parser.add_argument("--output", required=True, type=Path, help="new absolute path under a private existing parent")
    args = parser.parse_args(argv)
    try:
        prepare(ROOT, args.output)
    except (OSError, ValueError):
        print("CH1_CONTEXT_BLOCKED: no existing output was replaced; a new partial folder may remain", file=sys.stderr)
        return 2
    print("CH1_CONTEXT_PREPARED_LOCAL_ONLY: no deployment or media copy occurred")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
