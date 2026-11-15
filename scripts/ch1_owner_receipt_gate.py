#!/usr/bin/env python3
"""Validate privacy-minimal CH1 read-only owner-control evidence without OAuth access."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
EXPECTED_CHANNEL = "Unfortunately Human"
EXPECTED_HANDLE = "@unfortunatelyhuman_"
EXPECTED_VERIFIER_BUILD = "ch1-portable-v10-stdlib-pkce-ephemeral-token"
REQUIRED_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
REQUIRED_EVIDENCE_FLAGS = frozenset({
    "exact_handle_verified", "exact_channel_id_pinned", "youtube_readonly_scope_verified",
    "youtube_write_scope_absent", "portable_verifier_v10_executed", "oauth_token_revoked",
})
MAX_RECEIPT_AGE_DAYS = 90
MAX_JSON_BYTES = 20_000
CONTROL_CONTRACT = Path("config/ch1-control-contract.json")
PRIVATE_RECEIPT = Path("state/ch1-owner-control-receipt.json")
PRIVATE_PIN = Path("state/ch1-independent-channel-pin.json")
LOCAL_JSON_PATHS = frozenset({CONTROL_CONTRACT, PRIVATE_RECEIPT, PRIVATE_PIN})
HAS_SAFE_DIR_FD = (
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.stat in os.supports_follow_symlinks
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
)
MISSING = object()
ALLOWED_FIELDS = {
    "schema", "observed_at", "handle", "channel_id", "verified_scopes", "exact_handle_verified",
    "exact_channel_id_pinned", "youtube_readonly_scope_verified", "youtube_write_scope_absent",
    "portable_verifier_v10_executed", "oauth_token_revoked", "verifier_build_id",
    "channel_identity_evidence_reference", "execution_evidence_reference",
}
FORBIDDEN = {
    "token", "access_token", "refresh_token", "credentials", "passphrase", "client_secret",
    "oauth_code", "authorization_header", "cookie", "private_conversation", "personal_filename",
}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def _reparse_point(info):
    return bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _check_directory(info):
    if not stat.S_ISDIR(info.st_mode) or _reparse_point(info):
        raise ValueError("unsafe directory")


def _check_file(info, private):
    if (not stat.S_ISREG(info.st_mode) or _reparse_point(info) or info.st_size > MAX_JSON_BYTES
            or (private and info.st_nlink != 1)):
        raise ValueError("unsafe, linked or oversized JSON input")


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode)


def _snapshot(info):
    return (_identity(info), info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _same_directory(expected, actual):
    _check_directory(actual)
    if _identity(expected) != _identity(actual):
        raise ValueError("directory changed while reading")


def _same_file(expected, actual, private):
    _check_file(actual, private)
    if _snapshot(expected) != _snapshot(actual):
        raise ValueError("file changed while reading")


def _read_open_fd(fd, expected, private):
    _same_file(expected, os.fstat(fd), private)
    chunks = []
    remaining = MAX_JSON_BYTES + 1
    while remaining:
        chunk = os.read(fd, remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    data = b"".join(chunks)
    if len(data) > MAX_JSON_BYTES:
        raise ValueError("JSON input exceeds size limit")
    _same_file(expected, os.fstat(fd), private)
    return data


def _read_at(root, relative):
    """Anchor each path component to a directory fd and never follow symlinks."""
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    file_flags = (os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
                  | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0))
    private = relative.parent.name == "state"
    try:
        root_fd = os.open(root, directory_flags)
    except FileNotFoundError as exc:
        raise ValueError("repository root disappeared") from exc
    try:
        # A genuinely absent state directory or file is pending, not a failure.
        parent_fd = os.open(relative.parent.name, directory_flags, dir_fd=root_fd)
        try:
            parent = os.fstat(parent_fd)
            _check_directory(parent)
            try:
                _same_directory(parent, os.stat(relative.parent.name, dir_fd=root_fd, follow_symlinks=False))
            except FileNotFoundError as exc:
                raise ValueError("directory disappeared while reading") from exc
            before = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
            _check_file(before, private)
            try:
                fd = os.open(relative.name, file_flags, dir_fd=parent_fd)
                try:
                    _same_file(before, os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False), private)
                    data = _read_open_fd(fd, before, private)
                    _same_file(before, os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False), private)
                    _same_directory(parent, os.stat(relative.parent.name, dir_fd=root_fd, follow_symlinks=False))
                    return data
                finally:
                    os.close(fd)
            except FileNotFoundError as exc:
                raise ValueError("input disappeared while reading") from exc
        finally:
            os.close(parent_fd)
    finally:
        os.close(root_fd)


def _read_portable(root, relative):
    """Fallback for platforms without directory fds; compare path and fd snapshots.

    This detects ordinary links and common substitutions, but is not a complete
    defense against an adversary concurrently controlling the filesystem.
    """
    root = Path(root)
    parent_path, path = root / relative.parent, root / relative
    try:
        root_before = root.lstat()
    except FileNotFoundError as exc:
        raise ValueError("repository root disappeared") from exc
    _check_directory(root_before)
    parent_before = parent_path.lstat()
    _check_directory(parent_before)
    before = path.lstat()
    private = relative.parent.name == "state"
    _check_file(before, private)
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0))

    def check_paths():
        _same_directory(root_before, root.lstat())
        _same_directory(parent_before, parent_path.lstat())
        _same_file(before, path.lstat(), private)

    try:
        fd = os.open(path, flags)
        try:
            check_paths()
            data = _read_open_fd(fd, before, private)
            check_paths()
            return data
        finally:
            os.close(fd)
    except FileNotFoundError as exc:
        raise ValueError("input disappeared while reading") from exc


def load_local_json(root, relative):
    if relative not in LOCAL_JSON_PATHS:
        raise ValueError("unrecognized local JSON path")
    data = _read_at(root, relative) if HAS_SAFE_DIR_FD else _read_portable(root, relative)
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)


def forbidden_keys(value: Any) -> set[str]:
    found = set()
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            found.update(key for key in item if key.lower() in FORBIDDEN)
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return found


def parse_time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def evaluate(root: Path = ROOT, now: datetime | None = None) -> tuple[dict, list[str]]:
    now = now or datetime.now(timezone.utc)
    failures = []
    base = {
        "version": 1, "generated_at": now.isoformat(), "channel": None, "expected_handle": None,
        "proves_write_authority": False, "authorizes_branding_change": False, "authorizes_publish": False,
    }
    try:
        contract = load_local_json(root, CONTROL_CONTRACT)
    except (OSError, ValueError, RecursionError):
        failures.append("owner control contract is unreadable, unsafe, invalid or has duplicate JSON object members")
        return {**base, "ok": False, "state": "BLOCKED", "present": None, "failures": failures}, failures
    if not isinstance(contract, dict) or any(
        not isinstance(contract.get(key), str) or not contract[key]
        for key in ("optional_owner_receipt", "channel", "expected_handle", "verifier_build_id")
    ):
        failures.append("owner control contract is incomplete or invalid")
        return {**base, "ok": False, "state": "BLOCKED", "present": None, "failures": failures}, failures

    if (contract["channel"], contract["expected_handle"], contract["verifier_build_id"]) != (
        EXPECTED_CHANNEL, EXPECTED_HANDLE, EXPECTED_VERIFIER_BUILD,
    ):
        failures.append("owner channel or verifier identity contract drift")
    else:
        base.update(channel=EXPECTED_CHANNEL, expected_handle=EXPECTED_HANDLE)
    if contract["optional_owner_receipt"] != PRIVATE_RECEIPT.as_posix():
        failures.append("owner receipt path differs from the fixed private location")
    required = contract.get("receipt_required_true")
    if (not isinstance(required, list) or not all(isinstance(field, str) for field in required)
            or len(required) != len(REQUIRED_EVIDENCE_FLAGS) or set(required) != REQUIRED_EVIDENCE_FLAGS):
        failures.append("owner receipt required evidence contract drift")
    if (type(contract.get("owner_receipt_maximum_age_days")) is not int
            or contract["owner_receipt_maximum_age_days"] != MAX_RECEIPT_AGE_DAYS):
        failures.append("owner receipt maximum age contract drift")
    if failures:
        return {**base, "ok": False, "state": "BLOCKED", "present": None, "failures": failures}, failures

    expected_id = contract.get("expected_channel_id")
    try:
        try:
            pin = load_local_json(root, PRIVATE_PIN)
        except FileNotFoundError:
            pin = MISSING
        if pin is not MISSING:
            if (not isinstance(pin, dict) or set(pin) != {"schema", "handle", "channel_id", "source"}
                    or type(pin["schema"]) is not int or pin["schema"] != 1
                    or pin["handle"] != contract["expected_handle"]
                    or pin["source"] != "owner-confirmed-youtube-studio-advanced-settings"
                    or not isinstance(pin["channel_id"], str) or not CHANNEL_ID.fullmatch(pin["channel_id"])):
                raise ValueError("invalid pin")
            if expected_id is not None and expected_id != pin["channel_id"]:
                raise ValueError("conflicting pins")
            expected_id = pin["channel_id"]
    except (OSError, ValueError, RecursionError):
        failures.append("independent owner pin is unreadable, unsafe, invalid, ambiguous or conflicts with contract")
    if expected_id is not None and (not isinstance(expected_id, str) or not CHANNEL_ID.fullmatch(expected_id)):
        failures.append("expected channel ID pin is malformed")
    if failures:
        return {**base, "ok": False, "state": "BLOCKED", "present": None, "failures": failures}, failures

    try:
        receipt = load_local_json(root, PRIVATE_RECEIPT)
    except FileNotFoundError:
        return {
            **base, "ok": True, "state": "PENDING_OWNER_RECEIPT", "present": False, "failures": [],
            "truth": "No owner-control receipt exists. Missing owner evidence remains pending and no OAuth or channel control is inferred.",
        }, []
    except (OSError, ValueError, RecursionError):
        failures.append("owner receipt is unreadable, unsafe, invalid or has duplicate JSON object members")
        return {**base, "ok": False, "state": "BLOCKED", "present": None, "failures": failures}, failures
    if not isinstance(receipt, dict):
        failures.append("owner receipt must be a JSON object")
        return {**base, "ok": False, "state": "BLOCKED", "present": True, "failures": failures}, failures

    if set(receipt) != ALLOWED_FIELDS:
        failures.append("owner receipt fields are incomplete or unexpected")
    if (type(receipt.get("schema")) is not int or receipt.get("schema") != 2
            or receipt.get("handle") != contract["expected_handle"]
            or receipt.get("verifier_build_id") != contract["verifier_build_id"]):
        failures.append("schema, verifier build or exact handle mismatch")
    if not CHANNEL_ID.fullmatch(str(receipt.get("channel_id", ""))):
        failures.append("exact YouTube channel ID format is invalid")
    if expected_id is not None and receipt.get("channel_id") != expected_id:
        failures.append("channel ID does not match independently configured pin")
    if receipt.get("verified_scopes") != [REQUIRED_SCOPE]:
        failures.append("verified scopes must contain only youtube.readonly")
    for field in contract["receipt_required_true"]:
        if receipt.get(field) is not True:
            failures.append(f"required owner evidence is not true: {field}")
    observed = parse_time(receipt.get("observed_at"))
    if observed is None:
        failures.append("observed_at must be timezone-aware ISO-8601")
    else:
        age = (now - observed.astimezone(timezone.utc)).total_seconds() / 86400
        if age < 0 or age > contract["owner_receipt_maximum_age_days"]:
            failures.append("owner receipt is future-dated or stale")
    for field in ("channel_identity_evidence_reference", "execution_evidence_reference"):
        if not isinstance(receipt.get(field), str) or not receipt.get(field) or len(receipt[field]) > 200:
            failures.append(f"{field} is missing or invalid")
    private_keys = forbidden_keys(receipt)
    if private_keys:
        failures.append("forbidden private fields present: " + ",".join(sorted(private_keys)))

    ok = not failures
    pinned = expected_id is not None and ok
    state = "BLOCKED" if failures else "VERIFIED_READ_ONLY_OWNER_CONTROL" if pinned else "PENDING_INDEPENDENT_CHANNEL_ID_PIN"
    return {
        **base, "ok": ok, "state": state, "present": True, "channel_id_pinned": pinned,
        "readonly_scope_only": ok, "failures": failures,
        "truth": "Receipt assertions are not independently authenticated. Verification requires a separately configured exact channel ID pin. A pending pin never permits progression, write, branding change or publishing.",
    }, failures


def main():
    report, failures = evaluate()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
