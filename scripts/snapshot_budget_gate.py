#!/usr/bin/env python3
"""Estimate cumulative workspace patch size without reading contents or deleting files."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Conservative margins below Arena's best-effort ~128 MB / 10,000 file cap.
MAX_BYTES = 100_000_000
MAX_FILES = 8_000
# Workspace snapshot exclusions are name-based and apply at any depth.
EXCLUDED_DIRS = frozenset({'.git', '.arena', '.cache', '.local', '.mypy_cache',
    '.next', '.nox', '.npm', '.nuxt', '.output', '.parcel-cache', '.playwright-cli',
    '.pytest_cache', '.ruff_cache', '.svelte-kit', '.tox', '.turbo', '.venv', '.vite',
    '__pycache__', 'build', 'coverage', 'dist', 'node_modules', 'out', 'target'})


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(['git', *args], cwd=root, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE).stdout


def names(data: bytes) -> set[str]:
    return {os.fsdecode(x) for x in data.split(b'\0') if x}


def evaluate(root: Path = ROOT, base: str | None = None) -> tuple[dict, list[str]]:
    root = root.resolve()
    failures: list[str] = []
    try:
        if base is None:
            try:
                base = git(root, 'merge-base', 'HEAD', 'origin/main').decode().strip()
            except subprocess.CalledProcessError:
                base = 'HEAD'
        # Diff directly against the base includes committed, staged, and unstaged changes.
        tracked = names(git(root, 'ls-files', '-z'))
        changed = names(git(root, 'diff', '--no-renames', '--name-only', '-z', base, '--'))
        candidates = set(changed)
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False,
                                             onerror=lambda e: (_ for _ in ()).throw(e)):
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
            # Symlinked directories are entries, not traversed.
            for name in files + [d for d in dirs if (Path(current) / d).is_symlink()]:
                rel = (Path(current) / name).relative_to(root).as_posix()
                if rel not in tracked:
                    candidates.add(rel)
        count = total = 0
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
        if count > MAX_FILES or total > MAX_BYTES:
            failures.append('snapshot budget exceeded')
    except (OSError, subprocess.CalledProcessError, ValueError):
        count = total = None
        failures.append('snapshot estimate unavailable; check Git base and workspace access')
    return ({'ok': not failures, 'estimated_files': count, 'estimated_bytes': total,
             'max_files': MAX_FILES, 'max_bytes': MAX_BYTES, 'paths_disclosed': False,
             'automatic_deletion_performed': False, 'failures': failures,
             'truth': 'Conservative estimate of changed and untracked workspace files, including Git-ignored files; not a guarantee of snapshot persistence.'}, failures)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default=os.environ.get('SNAPSHOT_BASE') or None,
                        help='Git base commit for the cumulative patch (default: merge-base with origin/main, or HEAD)')
    args = parser.parse_args()
    report, failures = evaluate(ROOT, args.base)
    print(json.dumps(report, indent=2))
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
