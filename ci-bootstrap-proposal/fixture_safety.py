"""Verify fixture inputs against trusted-base *tree metadata* before testing.

Only the explicitly listed current working files are read; no protected file or
historical blob is materialized. Git blob IDs bind bytes, not safety or review.
"""
from __future__ import annotations

import ast
import hashlib
import stat
import subprocess
from pathlib import Path

BASE = 'e881ac15e04655d2e4cf9601bc1e523a503e5cb4'
VERIFIER = 'scripts/scoped_pr_validation.py'


def verify_base_files(root: Path, names) -> None:
    paths = sorted(set(names))
    if not paths or any(not isinstance(p, str) or Path(p).is_absolute()
                        or '..' in Path(p).parts for p in paths):
        raise RuntimeError('Invalid scoped input paths')
    result = subprocess.run(['git', 'ls-tree', '-r', '-z', BASE, '--', *paths],
                            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=20, check=False)
    if result.returncode:
        raise RuntimeError('Trusted-base tree metadata unavailable')
    rows = {}
    for entry in result.stdout.split(b'\0'):
        if not entry:
            continue
        metadata, name = entry.split(b'\t', 1)
        mode, kind, oid = metadata.decode('ascii').split()
        path = name.decode('utf-8')
        if path in rows:
            raise RuntimeError('Ambiguous base tree metadata')
        rows[path] = (mode, kind, oid)
    if set(rows) != set(paths):
        raise RuntimeError('Incomplete base tree metadata')
    for name in paths:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise RuntimeError('A scoped input is missing or not a regular file')
        mode, kind, oid = rows[name]
        raw = path.read_bytes()
        blob_id = hashlib.sha1(b'blob ' + str(len(raw)).encode('ascii') + b'\0' + raw).hexdigest()
        executable = bool(path.stat().st_mode & stat.S_IXUSR)
        if (kind != 'blob' or mode not in ('100644', '100755') or blob_id != oid
                or executable != (mode == '100755')):
            raise RuntimeError('A scoped fixture input differs from trusted-base metadata')


def scoped_paths(root: Path) -> frozenset[str]:
    # Verify the file before parsing its literal path set; do not execute it.
    verify_base_files(root, (VERIFIER,))
    tree = ast.parse((root / VERIFIER).read_text(encoding='utf-8'))
    assignments = [n for n in tree.body if isinstance(n, ast.Assign)
                   and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                   and n.targets[0].id == 'SCOPED_PATHS']
    if len(assignments) != 1:
        raise RuntimeError('Unexpected scoped-path declaration')
    value = assignments[0].value
    if (not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name)
            or value.func.id != 'frozenset' or len(value.args) != 1 or value.keywords):
        raise RuntimeError('Unexpected scoped-path declaration')
    literal = ast.literal_eval(value.args[0])
    if type(literal) is not set or len(literal) != 55 or any(type(p) is not str for p in literal):
        raise RuntimeError('Unexpected scoped-path set')
    paths = frozenset(literal)
    if paths.intersection({'AGENTS.md', 'CLAUDE.md'}):
        raise RuntimeError('Instruction files cannot be copied to this fixture')
    verify_base_files(root, paths)
    return paths
