#!/usr/bin/env python3
"""Synthetic archive reconstruction; the historical archive is on scope hold.

The source-checkout entrypoint refuses verification before reading protected
artifacts. Synthetic fixture reconstruction is not historical authorization,
integrity evidence, restore proof, or a publication procedure.
"""
import hashlib
import io
import json
import os
import stat
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.snapshot_budget_gate import evaluate as snapshot_preflight

HERE = ROOT / "owner-safe-archive"
OUT = HERE / "Owner-Safe-Archive-v1.zip"
PREFIX = "Owner-Safe-Archive-v1"
SOURCES = {
    "UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip": ROOT / "bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip",
    "Owner-Guardian-v4.zip": ROOT / "owner-guardian/Owner-Guardian-v4.zip",
    "Owner-Secure-Vault-v2.zip": ROOT / "personal-vault/Owner-Secure-Vault-v2.zip",
    "README.md": HERE / "README.md",
}
EXPECTED_NAMES = frozenset({"UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip", "Owner-Guardian-v4.zip", "Owner-Secure-Vault-v2.zip", "README.md"})
MANIFEST = HERE / "ARCHIVE-MANIFEST-SHA256.json"
CHECKSUM = HERE / "PACKAGE-SHA256.txt"
MAX_INPUT_BYTES = 2_000_000
MAX_ARCHIVE_BYTES = 2_500_000
MAX_MANIFEST_BYTES = 10_000


def bounded_read(path, limit):
    """Block source-root reads; an alternate root must be synthetic and isolated."""
    if ROOT.resolve() == SOURCE_ROOT:
        raise ValueError("historical owner archive reads are on protected-scope hold")
    rel = path.relative_to(ROOT)
    if path.is_symlink() or any((ROOT.joinpath(*rel.parts[:i])).is_symlink() for i in range(1, len(rel.parts))):
        raise ValueError("symlinked path is not permitted")
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("missing, unsafe or oversized input")
        with os.fdopen(fd, 'rb', closefd=False) as file:
            data = file.read(limit + 1)
        if len(data) > limit or len(data) != info.st_size:
            raise ValueError("input changed or exceeds budget")
        return data
    finally:
        os.close(fd)


def build_bytes(payload):
    if set(payload) != EXPECTED_NAMES:
        raise ValueError("archive membership differs from the three-package contract")
    if sum(map(len, payload.values())) > MAX_INPUT_BYTES:
        raise ValueError("archive input budget exceeded")
    manifest = {
        "schema": 1, "name": "Owner Safe Archive V1", "algorithm": "sha256",
        "archive_type": "storage_only_no_launcher", "packages_remain_separate": True,
        "contains_secrets": False,
        "files": {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                  for name, data in sorted(payload.items())},
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode('utf-8')
    if len(manifest_bytes) > MAX_MANIFEST_BYTES or MANIFEST.name in payload:
        raise ValueError("archive manifest budget or duplicate entry")
    entries = {**payload, MANIFEST.name: manifest_bytes}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(f"{PREFIX}/{name}", (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
            if buffer.tell() > MAX_ARCHIVE_BYTES:
                raise ValueError("archive output budget exceeded")
    archive_bytes = buffer.getvalue()
    if len(archive_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError("archive output budget exceeded")
    expected = [f"{PREFIX}/{name}" for name in sorted(entries)]
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        if archive.namelist() != expected or len(set(archive.namelist())) != len(expected) or archive.testzip() is not None:
            raise ValueError("archive structure or integrity failure")
    digest = hashlib.sha256(archive_bytes).hexdigest()
    checksum = f"{digest}  {OUT.name}\n".encode('utf-8')
    return manifest_bytes, archive_bytes, checksum


def verify():
    # Refuse the source checkout before preflight or any protected read. Tests
    # may patch ROOT and all artifact paths to exclusively synthetic fixtures.
    if ROOT.resolve() == SOURCE_ROOT:
        raise ValueError("historical owner archive verification is on protected-scope hold")
    if set(SOURCES) != EXPECTED_NAMES:
        raise ValueError("archive membership differs from the three-package contract")
    _, failures = snapshot_preflight(ROOT, reserve_bytes=MAX_ARCHIVE_BYTES + MAX_MANIFEST_BYTES + 200,
                                     reserve_files=3, reserve_largest_file_bytes=MAX_ARCHIVE_BYTES)
    if failures:
        raise ValueError("snapshot reservation blocked archive verification")
    payload = {name: bounded_read(path, MAX_INPUT_BYTES) for name, path in SOURCES.items()}
    if sum(map(len, payload.values())) > MAX_INPUT_BYTES:
        raise ValueError("archive input budget exceeded")
    result = build_bytes(payload)
    if build_bytes(payload) != result:
        raise ValueError("archive reproduction is not deterministic")
    expected = ((MANIFEST, result[0], MAX_MANIFEST_BYTES), (OUT, result[1], MAX_ARCHIVE_BYTES), (CHECKSUM, result[2], 200))
    for path, generated, limit in expected:
        if bounded_read(path, limit) != generated:
            raise ValueError("historical artifact mismatch; no output was modified")
    return hashlib.sha256(result[1]).hexdigest()


def main():
    try:
        print(verify())
        return 0
    except (OSError, ValueError, zipfile.BadZipFile):
        print("archive verification blocked; no historical artifact was modified", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
