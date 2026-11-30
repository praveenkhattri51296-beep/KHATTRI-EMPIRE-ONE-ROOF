#!/usr/bin/env python3
"""Estimate cumulative workspace patch size without reading contents or deleting files."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Conservative margins below Arena's best-effort ~128 MB / 10,000 file cap.
MAX_BYTES = 100_000_000
MAX_FILES = 8_000
MAX_FILE_BYTES = 10_000_000
MAX_REPORT_BYTES = 2_000_000
MAX_REPORT_TOTAL_BYTES = 10_000_000
MAX_REPORT_FILES = 256
# Workspace snapshot exclusions are name-based and apply at any depth.
EXCLUDED_DIRS = frozenset({'.git', '.arena', '.cache', '.local', '.mypy_cache',
    '.next', '.nox', '.npm', '.nuxt', '.output', '.parcel-cache', '.playwright-cli',
    '.pytest_cache', '.ruff_cache', '.svelte-kit', '.tox', '.turbo', '.venv', '.vite',
    '__pycache__', 'build', 'coverage', 'dist', 'node_modules', 'out', 'target'})


def git(root: Path, *args: str, input_data: bytes | None = None, allow_no_match: bool = False) -> bytes:
    try:
        from scripts.safe_improvement_runner import _task_environment
    except ModuleNotFoundError:
        from safe_improvement_runner import _task_environment
    # Fixed-size metadata commands only. Never inherit terminal input, private
    # environment, interactive Git prompts or automatic lazy-fetch authority.
    streams = {'stdin': subprocess.DEVNULL} if input_data is None else {'input': input_data}
    result = subprocess.run(['git', *args], cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=_task_environment(), timeout=2, **streams)
    if result.returncode not in ((0, 1) if allow_no_match else (0,)):
        raise subprocess.CalledProcessError(result.returncode, result.args)
    return result.stdout


def names(data: bytes) -> set[str]:
    return {os.fsdecode(x) for x in data.split(b'\0') if x}


def evaluate(root: Path = ROOT, base: str | None = None, *, reserve_bytes: int = 0,
             reserve_files: int = 0, reserve_largest_file_bytes: int | None = None) -> tuple[dict, list[str]]:
    root = root.resolve()
    failures: list[str] = []
    if reserve_largest_file_bytes is None:
        reserve_largest_file_bytes = reserve_bytes
    if (type(reserve_bytes) is not int or type(reserve_files) is not int or type(reserve_largest_file_bytes) is not int
            or reserve_bytes < 0 or reserve_files < 0 or reserve_largest_file_bytes < 0
            or reserve_largest_file_bytes > reserve_bytes or (reserve_bytes > 0 and reserve_files == 0)
            or (reserve_files > 0 and reserve_bytes == 0)):
        return {'ok': False, 'failures': ['invalid artifact reservation'], 'paths_disclosed': False,
                'automatic_deletion_performed': False}, ['invalid artifact reservation']
    try:
        if base is not None and (not isinstance(base, str) or not base
                                 or base.startswith('-') or '\x00' in base):
            raise ValueError('invalid Git base')
        if base is None:
            try:
                base = git(root, 'merge-base', 'HEAD', 'origin/main').decode().strip()
            except subprocess.CalledProcessError:
                base = 'HEAD'
        # Only a resolved commit ID reaches diff. Never let a configuration value
        # become an option such as --output, or an ambiguous path/range argument.
        base = git(root, 'rev-parse', '--verify', '--end-of-options', base + '^{commit}').decode('ascii').strip()
        if re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', base) is None:
            raise ValueError('invalid resolved Git base')
        # Diff directly against the base includes committed, staged, and unstaged changes.
        tracked = names(git(root, 'ls-files', '-z'))
        changed = names(git(root, 'diff', '--no-renames', '--name-only', '-z', base, '--'))
        status = git(root, 'status', '--porcelain', '--untracked-files=normal')
        tracked_count = tracked_bytes = tracked_large = 0
        for rel in tracked:
            path = Path(rel)
            if path.is_absolute() or '..' in path.parts or any((root / Path(*path.parts[:i])).is_symlink() for i in range(1, len(path.parts))):
                raise ValueError('unsafe tracked path')
            try:
                size = (root / path).lstat().st_size
            except FileNotFoundError:
                continue
            tracked_count += 1; tracked_bytes += size; tracked_large += size > MAX_FILE_BYTES
        candidates = set(changed)
        excluded_dirs = 0
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False,
                                             onerror=lambda e: (_ for _ in ()).throw(e)):
            excluded_dirs += sum(d in EXCLUDED_DIRS and d != '.git' for d in dirs)
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
            # Symlinked directories are entries, not traversed.
            for name in files + [d for d in dirs if (Path(current) / d).is_symlink()]:
                rel = (Path(current) / name).relative_to(root).as_posix()
                if rel not in tracked:
                    candidates.add(rel)
        untracked = candidates - tracked
        ignored = set()
        if untracked:
            ignored = names(git(root, 'check-ignore', '--stdin', '-z', allow_no_match=True,
                                input_data=b''.join(os.fsencode(name) + b'\0' for name in sorted(untracked))))
        count = total = report_count = report_bytes = 0
        ignored_count = ignored_bytes = untracked_count = untracked_bytes = 0
        archive_count = archive_bytes = staged_download_count = staged_download_bytes = 0
        large_count = 0
        oversized = False
        for rel in candidates:
            path = Path(rel)
            if path.is_absolute() or '..' in path.parts or any(p in EXCLUDED_DIRS for p in path.parts[:-1]):
                continue
            try:
                stat = (root / path).lstat()
            except FileNotFoundError:  # deleted tracked files have no persisted contents
                continue
            count += 1
            total += stat.st_size
            if rel in untracked:
                if rel in ignored:
                    ignored_count += 1; ignored_bytes += stat.st_size
                else:
                    untracked_count += 1; untracked_bytes += stat.st_size
            if path.name.lower().endswith(('.zip', '.tar', '.tar.gz', '.tgz', '.7z')):
                archive_count += 1; archive_bytes += stat.st_size
            if path.parts[0] == 'google_drive':
                staged_download_count += 1; staged_download_bytes += stat.st_size
            if stat.st_size > MAX_FILE_BYTES:
                oversized = True; large_count += 1
            if path.parts[0] == 'reports' or path.suffix.lower() == '.log':
                report_count += 1
                report_bytes += stat.st_size
                if stat.st_size > MAX_REPORT_BYTES:
                    oversized = True
        if oversized or report_count > MAX_REPORT_FILES or report_bytes > MAX_REPORT_TOTAL_BYTES:
            failures.append('generated file or report budget exceeded')
        if count + reserve_files > MAX_FILES or total + reserve_bytes > MAX_BYTES:
            failures.append('snapshot budget exceeded')
        if reserve_largest_file_bytes > MAX_FILE_BYTES:
            failures.append('reserved artifact exceeds single-file budget')
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError):
        count = total = report_count = report_bytes = None
        tracked_count = tracked_bytes = tracked_large = None
        ignored_count = ignored_bytes = untracked_count = untracked_bytes = None
        archive_count = archive_bytes = staged_download_count = staged_download_bytes = large_count = excluded_dirs = None
        status = None
        failures.append('snapshot estimate unavailable; check Git base and workspace access')
    return ({'ok': not failures, 'estimated_files': count, 'estimated_bytes': total,
             'tracked_files_present': tracked_count, 'tracked_bytes': tracked_bytes, 'tracked_large_files': tracked_large,
             'untracked_nonignored_files': untracked_count, 'untracked_nonignored_bytes': untracked_bytes,
             'ignored_snapshot_files': ignored_count, 'ignored_snapshot_bytes': ignored_bytes,
             'candidate_archives': archive_count, 'candidate_archive_bytes': archive_bytes,
             'drive_staging_files': staged_download_count, 'drive_staging_bytes': staged_download_bytes,
             'oversized_candidate_files': large_count, 'excluded_cache_or_build_directories': excluded_dirs,
             'clean_nonignored_worktree': None if status is None else not bool(status),
             'reserved_bytes': reserve_bytes, 'reserved_files': reserve_files, 'reserved_largest_file_bytes': reserve_largest_file_bytes,
             'max_files': MAX_FILES, 'max_bytes': MAX_BYTES, 'max_file_bytes': MAX_FILE_BYTES,
             'report_files': report_count, 'report_bytes': report_bytes,
             'max_report_files': MAX_REPORT_FILES, 'max_report_total_bytes': MAX_REPORT_TOTAL_BYTES,
             'max_report_file_bytes': MAX_REPORT_BYTES, 'paths_disclosed': False,
             'automatic_deletion_performed': False, 'failures': failures,
             'truth': 'Conservative estimate of changed and untracked workspace files, including Git-ignored files; not a guarantee of snapshot persistence.'}, failures)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default=os.environ.get('SNAPSHOT_BASE') or None,
                        help='Git base commit for the cumulative patch (default: merge-base with origin/main, or HEAD)')
    parser.add_argument('--reserve-bytes', type=int, default=0, help='conservative maximum bytes of planned new artifacts')
    parser.add_argument('--reserve-files', type=int, default=0, help='number of planned new artifacts')
    parser.add_argument('--reserve-largest-file-bytes', type=int, default=None, help='largest planned file; defaults to all reserved bytes')
    args = parser.parse_args()
    report, failures = evaluate(ROOT, args.base, reserve_bytes=args.reserve_bytes,
                                reserve_files=args.reserve_files, reserve_largest_file_bytes=args.reserve_largest_file_bytes)
    print(json.dumps(report, indent=2))
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
