from __future__ import annotations
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

DEFAULTS = {
    "version": 1,
    "autonomy": {"safe_actions": True, "external_publish": False, "destructive_actions": False,
                 "max_retries": 3, "cycle_seconds": 900},
    "content": {"min_ready_days": 14, "daily_longs": 1, "daily_shorts": 2},
    "security": {"bind": "127.0.0.1", "port": 8787, "redact_secrets": True},
    "channels": [{"id": "toonbaazi", "platform": "youtube", "bank": "toonbaazi/episodes.json", "output": "toonbaazi/output", "primary": True}],
}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate configuration field")
        result[key] = value
    return result


def _read_config(root: Path) -> bytes:
    """Read only the exact bounded configuration without following links."""
    if (not sys.platform.startswith("linux") or not hasattr(os, "geteuid")
            or not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW")
            or os.open not in os.supports_dir_fd):
        raise ValueError("safe configuration reads unavailable")
    descriptors: list[int] = []
    try:
        dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        root_fd = os.open(root, dir_flags)
        descriptors.append(root_fd)
        metadata = os.fstat(root_fd)
        if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or stat.S_IMODE(metadata.st_mode) & 0o022):
            raise ValueError("configuration directory is unsafe")
        config_fd = os.open("config", dir_flags, dir_fd=root_fd)
        descriptors.append(config_fd)
        metadata = os.fstat(config_fd)
        if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or stat.S_IMODE(metadata.st_mode) & 0o022):
            raise ValueError("configuration directory is unsafe")
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
        file_fd = os.open("control-plane.json", flags, dir_fd=config_fd)
        descriptors.append(file_fd)
        before = os.fstat(file_fd)
        limit = 256_000
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                or before.st_nlink != 1 or stat.S_IMODE(before.st_mode) & 0o022 or before.st_size > limit):
            raise ValueError("configuration file is unsafe")
        raw = bytearray()
        while True:
            chunk = os.read(file_fd, min(65536, limit + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > limit:
                raise ValueError("configuration file is too large")
        after = os.fstat(file_fd)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns,
                                 item.st_uid, stat.S_IMODE(item.st_mode), item.st_nlink)
        if identity(before) != identity(after) or len(raw) != before.st_size:
            raise ValueError("configuration changed while reading")
        return bytes(raw)
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def load_config(root: Path, *, require_explicit_safety: bool = False) -> dict[str, Any]:
    try:
        raw = _read_config(root)
    except FileNotFoundError:
        if require_explicit_safety:
            raise
        raw = b"{}"
    def invalid_constant(_value: str) -> None:
        raise ValueError("non-finite configuration field")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("control-plane configuration must be an object")
    if require_explicit_safety:
        autonomy = data.get("autonomy")
        if (not isinstance(autonomy, dict) or autonomy.get("safe_actions") is not True
                or autonomy.get("external_publish") is not False
                or autonomy.get("destructive_actions") is not False):
            raise ValueError("explicit safe-cycle settings are missing or unsafe")
    out = json.loads(json.dumps(DEFAULTS))
    for section, value in data.items():
        if isinstance(value, dict) and isinstance(out.get(section), dict):
            out[section].update(value)
        else:
            out[section] = value
    return out
