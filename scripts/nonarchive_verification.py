#!/usr/bin/env python3
"""Bounded, verification-only support for selected historical non-archive builders.

This module never publishes or changes an artifact. Callers must bound their
own intermediate structures as well as their input and output bytes.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

MAX_INPUT_BYTES = 2_000_000
MAX_OUTPUT_BYTES = 2_000_000
MAX_OUTPUTS = 8


def read_bounded(path: Path, limit: int = MAX_INPUT_BYTES) -> bytes:
    path = Path(os.path.abspath(path))
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError('symlinked path')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            raise ValueError('unsafe or oversized file')
        with os.fdopen(fd, 'rb') as stream:
            fd = -1
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError('file grew beyond limit')
        return data
    finally:
        if fd != -1:
            os.close(fd)


def verify_outputs(outputs: dict[Path, bytes]) -> None:
    if not 1 <= len(outputs) <= MAX_OUTPUTS:
        raise ValueError('invalid output count')
    if any(not isinstance(value, bytes) or len(value) > MAX_OUTPUT_BYTES for value in outputs.values()):
        raise ValueError('invalid output size')
    for path, expected in outputs.items():
        if read_bounded(path, MAX_OUTPUT_BYTES) != expected:
            raise ValueError('historical artifact differs; reviewed publication required')
