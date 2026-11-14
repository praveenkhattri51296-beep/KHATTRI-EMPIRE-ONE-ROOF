#!/usr/bin/env python3
"""Measure the committed backup-to-HEAD delta without disclosing its contents.

The owner authorized local protected-receipt reads and history verification for
PR #64. This gate does not contact Drive, restore a backup, publish paths, or
claim that full disaster recovery has been verified.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECEIPT_PATH = "state/google-drive-owner-vault-backup-2026-11-13.json"
SHA = re.compile(r"^[0-9a-f]{40}$")
STATUSES = frozenset({"A", "C", "D", "M", "R", "T", "U", "X", "B"})
POLICY = {"include_repository_paths": False, "include_file_contents": False,
          "include_credentials": False, "include_only_counts_and_delta_digest": True}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _load_json(root: Path, rel: str) -> dict:
    parts = rel.split("/")
    if not parts or any(part in ("", ".", "..", ".git") for part in parts):
        raise ValueError("unsafe input path")
    descriptors = []
    try:
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(directory)
        for part in parts[:-1]:
            directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            descriptors.append(directory)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        descriptors.append(fd)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 1_000_000:
            raise ValueError("unsafe input")
        with os.fdopen(fd, "rb", closefd=False) as file:
            raw = file.read(1_000_001)
        after = os.fstat(fd)
        named = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if (len(raw) != before.st_size or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
                                           before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_size,
                                                                   after.st_mtime_ns, after.st_ctime_ns)
                or (named.st_dev, named.st_ino) != (after.st_dev, after.st_ino)):
            raise ValueError("input changed")
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                           parse_constant=lambda _x: (_ for _ in ()).throw(ValueError("invalid JSON")))
        if type(value) is not dict:
            raise ValueError("invalid input")
        return value
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
           "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
           "GIT_OPTIONAL_LOCKS": "0", "GIT_ALLOW_PROTOCOL": ""}
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                           "-c", "core.hooksPath=/dev/null", *args], cwd=root, env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=30, check=False)


def _tree(root: Path, commit: str) -> dict[bytes, tuple[bytes, bytes, bytes]]:
    result = _git(root, "ls-tree", "-r", "-z", "--full-tree", commit)
    if result.returncode or len(result.stdout) > 10_000_000:
        raise ValueError("tree metadata unavailable")
    entries = {}
    for row in result.stdout.split(b"\0"):
        if not row:
            continue
        header, path = row.split(b"\t", 1)
        mode, kind, oid = header.split(b" ")
        if (not path or path in entries
                or (kind, mode) not in ((b"blob", b"100644"), (b"blob", b"100755"),
                                        (b"blob", b"120000"), (b"commit", b"160000"))
                or re.fullmatch(rb"[0-9a-f]{40}", oid) is None):
            raise ValueError("ambiguous tree entry")
        entries[path] = (mode, kind, oid)
    return entries


def _frame(value: bytes) -> bytes:
    """Length-prefix arbitrary Git path bytes so newlines cannot blur records."""
    return len(value).to_bytes(8, "big") + value


def _delta(root: Path, source: str, head: str, statuses: set[str]) -> tuple[dict, str, int]:
    diff = _git(root, "diff", "--name-status", "-z", "--find-renames", "--no-ext-diff",
                "--no-textconv", source, head, "--")
    if diff.returncode or len(diff.stdout) > 10_000_000:
        raise ValueError("committed delta unavailable")
    before, after = _tree(root, source), _tree(root, head)
    pieces = diff.stdout.split(b"\0")
    if pieces[-1] != b"":
        raise ValueError("ambiguous delta")
    pieces.pop()
    counts = {status: 0 for status in statuses}
    records = []
    i = 0
    while i < len(pieces):
        raw_status = pieces[i]; i += 1
        if re.fullmatch(rb"[ACDMRTUXB](?:[0-9]{1,3})?", raw_status) is None:
            raise ValueError("unexpected delta status")
        status = chr(raw_status[0])
        if status not in counts or i >= len(pieces):
            raise ValueError("unexpected delta status")
        first = pieces[i]; i += 1
        second = b""
        if status in ("R", "C"):
            if i >= len(pieces):
                raise ValueError("incomplete rename")
            second = pieces[i]; i += 1
        previous = before.get(first)
        current = after.get(second or first)
        if (not first or (status in ("R", "C") and not second)
                or (status != "A" and previous is None) or (status != "D" and current is None)
                or (status == "A" and previous is not None) or (status == "D" and current is not None)):
            raise ValueError("delta path unavailable")
        counts[status] += 1
        fields = (raw_status, first, second, *(previous or (b"", b"", b"")),
                  *(current or (b"", b"", b"")))
        records.append(b"".join(_frame(field) for field in fields))
    # Bind both commits, modes, object types and old/new object IDs. Framing is
    # unambiguous even for Git paths containing tabs or newlines.
    digest = hashlib.sha256(b"recovery-delta/v3\0" + _frame(source.encode("ascii"))
                            + _frame(head.encode("ascii"))
                            + b"".join(_frame(record) for record in sorted(records))).hexdigest()
    return {key: value for key, value in counts.items() if value}, digest, len(records)


def evaluate(root: Path = ROOT) -> tuple[dict, list[str]]:
    failures = []
    counts, digest, changed, ahead, ancestor, current, attention = {}, None, None, None, False, False, False
    receipt_read = history_inspected = False
    try:
        contract = _load_json(root, "config/recovery-delta-contract.json")
        if contract.get("version") != 1 or contract.get("backup_receipt") != RECEIPT_PATH:
            raise ValueError("invalid recovery contract")
        if contract.get("report_policy") != POLICY:
            raise ValueError("privacy policy drift")
        boundaries = contract.get("boundaries")
        if type(boundaries) is not dict or not boundaries or any(value is not False for value in boundaries.values()):
            raise ValueError("recovery boundary drift")
        statuses = contract.get("required_statuses")
        if type(statuses) is not list or len(statuses) != len(STATUSES) or set(statuses) != STATUSES:
            raise ValueError("status policy drift")
        threshold = contract.get("owner_attention_threshold_commits")
        if type(threshold) is not int or threshold < 1:
            raise ValueError("invalid attention threshold")
        receipt = _load_json(root, RECEIPT_PATH)
        receipt_read = True
        source = contract.get("expected_source_commit")
        if type(source) is not str or SHA.fullmatch(source) is None or receipt.get("source_commit") != source:
            raise ValueError("locked backup source mismatch")
        head_result = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
        head = head_result.stdout.decode("ascii", errors="strict").strip()
        if head_result.returncode or SHA.fullmatch(head) is None:
            raise ValueError("current head unavailable")
        history_inspected = True
        ancestor = _git(root, "merge-base", "--is-ancestor", source, head).returncode == 0
        if not ancestor:
            raise ValueError("backup is not an ancestor")
        count = _git(root, "rev-list", "--count", source + ".." + head)
        if count.returncode or not count.stdout.strip().isdigit():
            raise ValueError("commit count unavailable")
        ahead = int(count.stdout.strip())
        counts, digest, changed = _delta(root, source, head, set(statuses))
        final_head = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if final_head.returncode or final_head.stdout.strip() != head.encode("ascii"):
            raise ValueError("head changed during evaluation")
        current = source == head
        attention = not current and ahead >= threshold
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError, subprocess.SubprocessError):
        failures.append("protected receipt or committed recovery delta unavailable or invalid")
    ok = not failures
    report = {
        "version": 2, "generated_at_utc": datetime.now(timezone.utc).isoformat(), "ok": ok,
        "state": "BLOCKED" if not ok else "CURRENT" if current else
                 "ATTENTION_BACKUP_REFRESH_OWNER_GATED" if attention else "DELTA_TRACKED",
        "backup_commit_is_current": current, "source_is_ancestor": ancestor,
        "commits_after_backup": ahead, "changed_tracked_paths": changed,
        "status_counts": counts, "delta_manifest_sha256": digest,
        "protected_local_receipt_read": receipt_read, "historical_areas_inspected": history_inspected,
        "paths_or_contents_disclosed": False, "protected_drive_read": False, "cloud_mutation": False,
        "backup_refresh_performed": False, "full_disaster_recovery_proven": False,
        "owner_attention_required": attention, "failures": failures,
        "truth": "Committed Git drift only; no live cloud access, backup refresh or full restore was verified.",
    }
    return report, failures


def main() -> int:
    report, failures = evaluate()
    print(json.dumps(report, sort_keys=True))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
