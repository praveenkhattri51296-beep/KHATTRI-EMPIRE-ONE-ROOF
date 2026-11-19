#!/usr/bin/env python3
"""Check a historical archive receipt without accessing Drive or asserting a restore."""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / 'state/tracked-archive-provenance-2026-11-13.json'
RECORD_SHA256 = 'b64d95cdcf2165ce36cc3689acffedffc8f300979afc9478f9e4522a6d914ae3'
SOURCE_COMMIT = '1a6e8e722cc35b2f47dd3fa3525e998525d92b46'


def evaluate(path=RECORD, root=ROOT):
    try:
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file() or path.stat().st_size > 10_000:
            raise ValueError('unsafe record')
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != RECORD_SHA256:
            raise ValueError('record drift')
        record = json.loads(data)
        if record['source_commit'] != SOURCE_COMMIT:
            raise ValueError('source drift')
        run = subprocess.run(['git', 'merge-base', '--is-ancestor', SOURCE_COMMIT, 'HEAD'], cwd=root,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        if run.returncode != 0:
            raise ValueError('source not ancestor')
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return {'ok': False, 'state': 'BLOCKED', 'failures': ['historical archive record invalid, unavailable or not an ancestor']}
    return {'ok': True, 'state': 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED', 'record_sha256': RECORD_SHA256,
            'source_commit': SOURCE_COMMIT, 'tracked_files': record['tracked_files'],
            'archive': record['archive'], 'manifest': record['manifest'],
            'recorded_date_utc': record['recorded_date_utc'], 'scope': record['scope'],
            'limitations': record['limitations'], 'failures': []}


def main():
    # The recorded archive and manifest metadata include owner-private Drive
    # identifiers.  The CLI is used in CI and by the owner view, so expose only
    # the historical state; detailed evaluation remains available in-process.
    report = evaluate()
    ok = report.get('ok') is True and report.get('state') == 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED'
    safe = {'ok': ok, 'state': 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED' if ok else 'BLOCKED',
            'restore_verified': False,
            'truth': 'Historical receipt only; neither current Drive access nor a restore was verified.'}
    print(json.dumps(safe, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
