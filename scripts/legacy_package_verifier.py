#!/usr/bin/env python3
"""Bounded reconstruction for synthetic legacy-package fixtures.

Historical protected or unclassified ZIPs and manifests are on scope hold;
default verification stops before reading them. Pure synthetic reconstruction is
not an authorization, historical integrity check or publication procedure.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import zipfile
from pathlib import Path

try:
    from scripts.snapshot_budget_gate import evaluate as snapshot_preflight
except ModuleNotFoundError:
    from snapshot_budget_gate import evaluate as snapshot_preflight

ROOT = Path(__file__).resolve().parents[1]
# All historical packages below are protected or not yet classified for this
# scope. Pure in-memory reconstruction and isolated synthetic fixtures remain
# testable; this guard is not authorization to inspect other paths or histories.
SOURCE_ROOT = ROOT
MAX_INPUT = 2_000_000
MAX_ZIP = 2_500_000
MAX_MANIFEST = 20_000


def paths(directory, names):
    return tuple(f'{directory}/{name}' for name in names)


SPECS = {
    'ch1-policy-diagnostic': {
        'directory': 'bridge/ch1-policy-diagnostic', 'prefix': 'UnfortunatelyHuman-Policy-Diagnostic-v1',
        'sources': paths('bridge/ch1-policy-diagnostic', ('START-DIAGNOSTIC.cmd', 'README.md')),
        'manifest': 'sums', 'mode': 0o100600, 'entry_level': 9, 'year': 2026, 'nested': ()},
    'ch1-verifier-v9': {
        'directory': 'bridge/ch1-verifier', 'prefix': 'UnfortunatelyHuman-ReadOnly-Verifier-v9',
        'sources': paths('bridge/ch1-verifier', ('verifier.ps1', 'install.ps1', 'remove.ps1', 'README.md', 'START-HERE.cmd', 'Run-Once.cmd', 'Disable-Bridge.cmd', 'Remove-Bridge.cmd')),
        'manifest': 'sums', 'mode': 0o100600, 'entry_level': 9, 'year': 2026, 'nested': ()},
    'ch1-verifier-v10': {
        'directory': 'bridge/ch1-verifier-v10', 'prefix': 'UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10',
        'sources': paths('bridge/ch1-verifier-v10', ('APPROVE-READONLY.cmd', 'README.md', 'RUN-READONLY.cmd', 'START-HERE.cmd', 'verifier.py')),
        'manifest': 'json', 'mode': 0o644, 'entry_level': None, 'year': 2026, 'nested': ()},
    'owner-guardian': {
        'directory': 'owner-guardian', 'prefix': 'Owner-Guardian-v4',
        'sources': paths('owner-guardian', ('guardian.ps1', 'storage-inventory.ps1', 'storage-plan.ps1', 'install.ps1', 'remove.ps1', 'README.md', 'START-HERE.cmd', 'Disable-Guardian.cmd', 'Remove-Guardian.cmd')),
        'manifest': 'sums', 'mode': 0o100600, 'entry_level': 9, 'year': 2026, 'nested': ()},
    'owner-vault': {
        'directory': 'personal-vault', 'prefix': 'Owner-Secure-Vault-v2',
        'sources': paths('personal-vault', tuple(sorted(('START-HERE.cmd', 'vault-gui.ps1', 'auto-backup.ps1', 'vault.js', 'Disable-Auto-Backup.cmd', 'Remove-Automation.cmd', 'README.md', 'SECURITY.txt')))),
        'manifest': None, 'mode': 0o100600, 'entry_level': None, 'year': 2026, 'nested': ()},
    'owner-control-center': {
        'directory': 'owner-control-center', 'prefix': 'Owner-Secure-Control-Center-v1.9',
        'sources': ('owner-control-center/START-HERE.cmd', 'owner-control-center/control-center.ps1', 'owner-control-center/README.md',
                    'bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip', 'personal-vault/Owner-Secure-Vault-v2.zip', 'owner-guardian/Owner-Guardian-v4.zip'),
        'manifest': None, 'mode': 0o100644, 'entry_level': None, 'year': 2025,
        'nested': ('UnfortunatelyHuman-ReadOnly-Verifier-v9.zip', 'Owner-Secure-Vault-v2.zip', 'Owner-Guardian-v4.zip')},
}


def read_bounded(path, limit):
    if ROOT.resolve() == SOURCE_ROOT:
        raise ValueError('historical package reads are on protected-scope hold')
    rel = path.relative_to(ROOT)
    if '..' in rel.parts or path.is_symlink() or any(ROOT.joinpath(*rel.parts[:i]).is_symlink() for i in range(1, len(rel.parts))):
        raise ValueError('symlink input blocked')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('unsafe or oversized input')
        with os.fdopen(fd, 'rb', closefd=False) as f:
            data = f.read(limit + 1)
        if len(data) != info.st_size or len(data) > limit:
            raise ValueError('input changed or oversized')
        return data
    finally:
        os.close(fd)


def build(spec, payload):
    names = [Path(path).name for path in spec['sources']]
    if len(set(names)) != len(names) or list(payload) != names:
        raise ValueError('duplicate or unexpected archive member')
    if tuple(name for name in names if name.lower().endswith('.zip')) != spec['nested']:
        raise ValueError('unexpected nested archive')
    if sum(map(len, payload.values())) > MAX_INPUT:
        raise ValueError('package input budget exceeded')
    manifest_name = None
    manifest = None
    if spec['manifest'] == 'sums':
        manifest_name = 'SHA256SUMS.txt'
        manifest = ''.join(f"{hashlib.sha256(payload[name]).hexdigest()}  {name}\n" for name in names).encode('utf-8')
    elif spec['manifest'] == 'json':
        manifest_name = 'PACKAGE-CONTENTS-SHA256.json'
        body = {'schema': 1, 'algorithm': 'sha256', 'files': {name: hashlib.sha256(payload[name]).hexdigest() for name in names}}
        manifest = (json.dumps(body, indent=2, sort_keys=True) + '\n').encode('utf-8')
    elif spec['manifest'] is not None:
        raise ValueError('unknown manifest policy')
    if manifest_name is not None:
        if manifest_name in payload or len(manifest) > MAX_MANIFEST:
            raise ValueError('duplicate or oversized manifest')
        payload = {**payload, manifest_name: manifest}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in payload.items():
            info = zipfile.ZipInfo(f"{spec['prefix']}/{name}", (spec['year'], 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = spec['mode'] << 16
            archive.writestr(info, data, compresslevel=spec['entry_level'])
            if buffer.tell() > MAX_ZIP:
                raise ValueError('package output budget exceeded')
    result = buffer.getvalue()
    if len(result) > MAX_ZIP:
        raise ValueError('package output budget exceeded')
    expected = [f"{spec['prefix']}/{name}" for name in payload]
    with zipfile.ZipFile(io.BytesIO(result)) as archive:
        if archive.namelist() != expected or len(set(expected)) != len(expected) or archive.testzip() is not None:
            raise ValueError('package membership or integrity failure')
    return result, manifest_name, manifest


def verify(package_id):
    if package_id not in SPECS:
        raise ValueError('unknown package')
    # Guard before preflight, reads or construction. A different ROOT is used
    # only by explicit synthetic tests; it is not proof that other trees are safe.
    if ROOT.resolve() == SOURCE_ROOT:
        raise ValueError('historical package verification is on protected-scope hold')
    spec = SPECS[package_id]
    _, failures = snapshot_preflight(ROOT, reserve_bytes=MAX_ZIP + MAX_MANIFEST + 200,
                                     reserve_files=3, reserve_largest_file_bytes=MAX_ZIP)
    if failures:
        raise ValueError('package preflight blocked')
    names = [Path(path).name for path in spec['sources']]
    if len(names) != len(set(names)):
        raise ValueError('duplicate source names')
    payload = {Path(path).name: read_bounded(ROOT / path, MAX_INPUT) for path in spec['sources']}
    result = build(spec, payload)
    if build(spec, payload) != result:
        raise ValueError('package is not reproducible')
    zip_bytes, manifest_name, manifest = result
    package = ROOT / spec['directory'] / (spec['prefix'] + '.zip')
    expected = [(package, zip_bytes, MAX_ZIP),
                (ROOT / spec['directory'] / 'PACKAGE-SHA256.txt',
                 f"{hashlib.sha256(zip_bytes).hexdigest()}  {package.name}\n".encode('utf-8'), 200)]
    if manifest_name is not None:
        expected.append((ROOT / spec['directory'] / manifest_name, manifest, MAX_MANIFEST))
    for path, contents, limit in expected:
        if read_bounded(path, limit) != contents:
            raise ValueError('historical package or manifest differs; nothing modified')
    return hashlib.sha256(zip_bytes).hexdigest()


def run(package_id):
    try:
        print(verify(package_id))
        return 0
    except (OSError, ValueError, zipfile.BadZipFile):
        print('package verification blocked; historical files were not modified', file=sys.stderr)
        return 1
