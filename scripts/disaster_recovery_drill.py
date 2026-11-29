#!/usr/bin/env python3
"""Owner-gated Disaster-Recovery (DR) plan validator and isolated synthetic drill.

This module validates ``config/disaster-recovery-plan.json`` and exercises the
archive integrity, zip-slip/symlink rejection, isolated extraction, and SHA-256
manifest verification mechanics exclusively on fabricated synthetic data inside
a disposable ``0700`` temporary directory.

It NEVER reads protected backup receipts (``EXCLUDED_PATHS``), NEVER accesses
Google Drive/Dropbox, NEVER touches the live repository, NEVER executes
extracted files, and NEVER claims full disaster recovery is proven.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

PLAN_REL = Path("config/disaster-recovery-plan.json")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
GIT_SHA_RE = re.compile(r"^[a-f0-9]{40}$")
MAX_SYNTHETIC_ENTRIES = 64
MAX_SYNTHETIC_BYTES = 1_000_000
EXPECTED_STEPS = [
    "declare_incident_and_scope",
    "authorize_protected_source_read",
    "prepare_empty_isolation",
    "verify_source_metadata",
    "verify_archive_before_extract",
    "extract_without_execution",
    "verify_manifest_and_count",
    "run_offline_repository_gates",
    "record_privacy_minimal_receipt",
    "owner_disposition",
]
SYNTHETIC_FILES: dict[str, bytes] = {
    "README.md": b"# Synthetic DR Drill Fixture\nNo live or protected content.\n",
    "config/sample-contract.json": b'{"synthetic":true,"external_publish":false}\n',
    "scripts/sample_gate.py": b"\"\"\"Synthetic non-executed placeholder.\"\"\"\nOK = True\n",
}


class DrillError(ValueError):
    """Fail-closed error raised when a DR plan or synthetic archive fails checks."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_safe_archive_member(name: str) -> bool:
    if not name or name.startswith(("/", "\\")) or "\\" in name or "\x00" in name:
        return False
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    # Synthetic fixtures must be portable to the Windows recovery target:
    # refuse ADS, reserved devices and names Windows silently normalizes.
    for part in parts:
        if (part.endswith((' ', '.')) or any(ord(ch) < 32 or ch in '<>:"|?*' for ch in part)
                or re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])',
                                part.split('.')[0], re.IGNORECASE)):
            return False
    return True


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    unix_mode = info.external_attr >> 16
    return stat.S_ISLNK(unix_mode)


def validate_plan(plan: dict[str, Any]) -> list[str]:
    """Validate DR plan schema and owner-gated boundaries without reading excluded receipts."""
    failures: list[str] = []
    if not isinstance(plan, dict):
        return ["disaster-recovery plan must be a JSON object"]

    if plan.get("mode") != "PLAN_ONLY_OWNER_GATED":
        failures.append("plan mode must remain PLAN_ONLY_OWNER_GATED")

    source = plan.get("source")
    if not isinstance(source, dict):
        failures.append("plan source metadata missing")
    else:
        if source.get("provider") != "google_drive":
            failures.append("unexpected recovery source provider")
        if not isinstance(source.get('source_commit'), str) or not GIT_SHA_RE.fullmatch(source['source_commit']):
            failures.append("invalid source_commit pin")
        if not isinstance(source.get('package_sha256'), str) or not SHA256_RE.fullmatch(source['package_sha256']):
            failures.append("invalid package_sha256 pin")
        if type(source.get("tracked_file_count")) is not int or source["tracked_file_count"] <= 0:
            failures.append("invalid tracked_file_count")

    steps = plan.get("rehearsal_steps")
    if not isinstance(steps, list) or not (
        [row.get("order") for row in steps if isinstance(row, dict)] == list(range(1, len(EXPECTED_STEPS) + 1))
        and [row.get("id") for row in steps if isinstance(row, dict)] == EXPECTED_STEPS
        and all(isinstance(row, dict) and type(row.get("order")) is int
                and row.get("automatic") is False for row in steps)
        and all(isinstance(row.get("action"), str) and row["action"].strip() for row in steps)
    ):
        failures.append("isolated recovery step order or owner gate drift")

    boundaries = plan.get("boundaries")
    if not isinstance(boundaries, dict) or not boundaries or not all(v is False for v in boundaries.values()):
        failures.append("recovery plan boundary overclaim drift")

    required = plan.get("required_before_execution")
    if (not isinstance(required, list) or not all(isinstance(row, str) for row in required)) or not (
        any("fresh exact owner permission" in str(row) for row in required)
        and any("empty isolated destination" in str(row) for row in required)
        and any("external publishing" in str(row) for row in required)
    ):
        failures.append("recovery execution prerequisites drift")

    gaps = plan.get("known_gaps")
    if not isinstance(gaps, list) or len(gaps) < 5 or "full disaster recovery remains unproven" not in str(plan.get("success_scope", "")):
        failures.append("recovery gaps or scoped-success truth drift")

    return failures


def build_synthetic_bundle(files: dict[str, bytes] | None = None) -> tuple[bytes, dict[str, Any]]:
    """Create a deterministic synthetic ZIP archive and matching SHA-256 manifest in memory."""
    payload = SYNTHETIC_FILES if files is None else files
    buf = io.BytesIO()
    manifest_files: dict[str, str] = {}
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in sorted(payload):
            data = payload[rel]
            info = zipfile.ZipInfo(filename=rel, date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            zf.writestr(info, data)
            manifest_files[rel] = _sha256_bytes(data)
    archive_bytes = buf.getvalue()
    manifest = {
        "schema_version": 1,
        "synthetic_drill_only": True,
        "archive_sha256": _sha256_bytes(archive_bytes),
        "tracked_file_count": len(manifest_files),
        "files": manifest_files,
    }
    return archive_bytes, manifest


def execute_isolated_restore(
    archive_bytes: bytes,
    manifest: dict[str, Any],
    destination: Path,
) -> dict[str, Any]:
    """Verify archive + manifest and extract safely into a brand-new empty destination."""
    if destination.exists() or destination.is_symlink():
        raise DrillError("destination already exists; refusing to overwrite or merge")
    parent = destination.parent
    if not parent.is_dir() or parent.is_symlink():
        raise DrillError("destination parent is missing or unsafe")

    expected_archive_sha = str(manifest.get("archive_sha256", ""))
    actual_archive_sha = _sha256_bytes(archive_bytes)
    if not SHA256_RE.fullmatch(expected_archive_sha) or actual_archive_sha != expected_archive_sha:
        raise DrillError("archive SHA-256 mismatch")

    expected_files = manifest.get("files")
    expected_count = manifest.get("tracked_file_count")
    if not isinstance(expected_files, dict) or type(expected_count) is not int or expected_count != len(expected_files):
        raise DrillError("manifest file count or map invalid")

    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
        # Inspect all central-directory bounds/names before any decompression.
        # Reading validated members below already verifies their ZIP CRCs.
        infos = zf.infolist()
        if len(infos) > MAX_SYNTHETIC_ENTRIES:
            raise DrillError("archive entry count exceeds synthetic drill bound")
        seen: set[str] = set()
        portable_names: set[str] = set()
        total_bytes = 0
        staged: list[tuple[str, bytes]] = []
        for info in infos:
            if info.is_dir():
                raise DrillError("unexpected directory entry in tracked-file archive")
            if _is_symlink_info(info):
                raise DrillError("symlink entry blocked in archive")
            if stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG):
                raise DrillError('non-regular archive entry blocked')
            if not _is_safe_archive_member(info.filename):
                raise DrillError("unsafe path in archive")
            portable = info.filename.casefold()
            if portable in portable_names:
                raise DrillError("duplicate archive entry blocked")
            portable_names.add(portable)
            seen.add(info.filename)
            total_bytes += info.file_size
            if total_bytes > MAX_SYNTHETIC_BYTES:
                raise DrillError("archive uncompressed size exceeds synthetic drill bound")
        if seen != set(expected_files.keys()):
            raise DrillError("archive entries do not match manifest file list")
        for name in portable_names:
            parts = name.split('/')
            if any('/'.join(parts[:i]) in portable_names for i in range(1, len(parts))):
                raise DrillError("archive file-directory path conflict")
        for info in infos:
            try:
                with zf.open(info) as stream:
                    data = stream.read(info.file_size + 1)
            except zipfile.BadZipFile as exc:
                raise DrillError("corrupt archive entry") from exc
            if len(data) != info.file_size:
                raise DrillError("archive member size mismatch")
            if _sha256_bytes(data) != expected_files[info.filename]:
                raise DrillError("archive member SHA-256 mismatch")
            staged.append((info.filename, data))

    destination.mkdir(mode=0o700, parents=False, exist_ok=False)
    dest_resolved = destination.resolve()
    restored_hashes: dict[str, str] = {}
    for rel, data in staged:
        target = (destination / rel).resolve()
        try:
            target.relative_to(dest_resolved)
        except ValueError as exc:
            raise DrillError("resolved extraction path escaped destination") from exc
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            remaining = memoryview(data)
            while remaining:
                written = os.write(fd, remaining)
                if type(written) is not int or not 0 < written <= len(remaining):
                    raise DrillError("restore write made invalid progress")
                remaining = remaining[written:]
        finally:
            os.close(fd)
        restored_sha = _sha256_bytes(target.read_bytes())
        if restored_sha != expected_files[rel]:
            raise DrillError("restored file SHA-256 mismatch")
        restored_hashes[rel] = restored_sha

    if len(restored_hashes) != expected_count:
        raise DrillError("restored file count mismatch")

    return {
        "archive_sha256": actual_archive_sha,
        "restored_file_count": len(restored_hashes),
        "verified_hashes": restored_hashes,
        "executed_extracted_code": False,
    }


def run_synthetic_drill(root: Path = ROOT) -> tuple[dict[str, Any], list[str]]:
    """Validate DR plan and execute one disposable synthetic restore rehearsal."""
    from scripts.v1_release_evidence import _read, _object
    plan_path = (root / PLAN_REL).absolute()
    plan = {}
    try:
        raw, _ = _read(plan_path, 128_000)
        plan = _object(raw)
        failures = validate_plan(plan)
    except (OSError, ValueError, TypeError, RecursionError):
        failures = ['disaster-recovery plan is missing, unsafe, oversized or invalid']
    drill_detail: dict[str, Any] | None = None
    if not failures:
        archive_bytes, manifest = build_synthetic_bundle()
        with tempfile.TemporaryDirectory(prefix="dr-synthetic-drill-") as tmp:
            os.chmod(tmp, 0o700)
            dest = Path(tmp) / "isolated-restore"
            try:
                drill_detail = execute_isolated_restore(archive_bytes, manifest, dest)
            except DrillError as exc:
                failures.append(str(exc))

    receipt = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": not failures,
        "state": "SYNTHETIC_DRILL_PASS_OWNER_GATED" if not failures else "BLOCKED",
        "plan_mode": plan.get("mode") if isinstance(plan, dict) else None,
        "steps_verified": len(plan['rehearsal_steps']) if isinstance(plan.get('rehearsal_steps'), list) else 0,
        "synthetic_drill_only": True,
        "protected_source_read": False,
        "live_restore_performed": False,
        "full_disaster_recovery_proven": False,
        "drill_result": {
            "archive_sha256": drill_detail["archive_sha256"],
            "restored_file_count": drill_detail["restored_file_count"],
            "executed_extracted_code": drill_detail["executed_extracted_code"],
        } if drill_detail else None,
        "failures": failures,
        "truth": (
            "Synthetic drill verified isolated archive integrity, path-traversal/symlink "
            "rejection, and manifest SHA-256 verification on fabricated fixtures only. "
            "No protected backup was read, no live restore was executed, and full disaster "
            "recovery remains unproven until a fresh owner-authorized rehearsal is run."
        ),
    }
    return receipt, failures


def format_summary_line(receipt: dict[str, Any]) -> str:
    """Render a scanner-safe single-line drill summary without raw hex digests."""
    restored = receipt["drill_result"]["restored_file_count"] if receipt.get("drill_result") else 0
    return (
        f"DR_SYNTHETIC_DRILL_{'OK' if receipt.get('ok') else 'BLOCKED'} "
        f"state={receipt.get('state')} "
        f"steps={receipt.get('steps_verified')} "
        f"restored={restored} "
        f"protected_source_read={str(bool(receipt.get('protected_source_read'))).lower()} "
        f"live_restore_performed={str(bool(receipt.get('live_restore_performed'))).lower()}"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    summary_only = "--summary-only" in args
    receipt, failures = run_synthetic_drill(ROOT)
    if summary_only:
        print(format_summary_line(receipt))
    else:
        print(json.dumps(receipt, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
