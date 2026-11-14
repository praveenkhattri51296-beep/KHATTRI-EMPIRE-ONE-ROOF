#!/usr/bin/env python3
"""Import an explicitly selected YouTube Analytics CSV without network access.

The first import creates a private file; existing evidence is never replaced.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import stat
import sys
import tempfile
from pathlib import Path

try:
    from scripts import snapshot_budget_gate
except ModuleNotFoundError:
    import snapshot_budget_gate

ROOT = Path(__file__).resolve().parents[1]
MAX_INPUT = 2_000_000
MAX_OUTPUT = 4_000_000
MAX_ROWS = 10_000
MAX_FIELD = 20_000
ALIASES = {"video id": "video_id", "video_id": "video_id", "title": "title", "impressions click-through rate (%)": "ctr", "ctr": "ctr", "average percentage viewed (%)": "avg_view_percentage", "avg_view_percentage": "avg_view_percentage", "returning viewers": "returning_viewers", "returning_viewers": "returning_viewers", "slug": "slug", "published at": "published_at", "published_at": "published_at", "impressions": "impressions"}


def number(value, percent=False):
    if value is None or not str(value).strip():
        return None
    n = float(str(value).strip().replace(',', '').replace('%', ''))
    if not math.isfinite(n) or (percent and not 0 <= n <= 100):
        raise ValueError('invalid numeric field')
    return n


def parse_csv(data: bytes, source_name: str) -> bytes:
    if len(data) > MAX_INPUT:
        raise ValueError('input too large')
    rows = []
    old_limit = csv.field_size_limit()
    try:
        csv.field_size_limit(MAX_FIELD)
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''))
        if not reader.fieldnames or len(reader.fieldnames) > 100 or any(not isinstance(k, str) or not k.strip() for k in reader.fieldnames):
            raise ValueError('invalid headers')
        headers = [ALIASES.get(k.strip().lower(), k.strip().lower()) for k in reader.fieldnames]
        if len(headers) != len(set(headers)):
            raise ValueError('ambiguous headers')
        for index, values in enumerate(reader):
            if index >= MAX_ROWS or None in values:
                raise ValueError('row budget or shape exceeded')
            normalized = {ALIASES.get(k.strip().lower(), k.strip().lower()): v for k, v in values.items()}
            vid = (normalized.get('video_id') or '').strip()
            if not vid:
                continue
            rows.append({'video_id': vid, 'slug': (normalized.get('slug') or '').strip() or None,
                         'title': (normalized.get('title') or '')[:100],
                         'published_at': (normalized.get('published_at') or '').strip() or None,
                         'impressions': int(number(normalized.get('impressions')) or 0),
                         'ctr': number(normalized.get('ctr'), True),
                         'avg_view_percentage': number(normalized.get('avg_view_percentage'), True),
                         'returning_viewers': int(number(normalized.get('returning_viewers')) or 0)})
    finally:
        csv.field_size_limit(old_limit)
    payload = json.dumps({'source': source_name, 'videos': rows}, indent=2, allow_nan=False).encode('utf-8')
    if len(payload) > MAX_OUTPUT:
        raise ValueError('output too large')
    return payload


def read_source(path: Path) -> bytes:
    path = Path(os.path.abspath(path))
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('unsafe source path')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_INPUT:
            raise ValueError('unsafe or oversized source')
        with os.fdopen(fd, 'rb') as stream:
            fd = -1
            data = stream.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError('input too large')
        return data
    finally:
        if fd != -1:
            os.close(fd)


def create_output(payload: bytes, root: Path = ROOT) -> None:
    if len(payload) > MAX_OUTPUT:
        raise ValueError('output too large')
    output = root / 'state/analytics.json'
    if any(p.is_symlink() for p in (output, *output.parents)) or not output.parent.is_dir():
        raise ValueError('unsafe output path')
    _, failures = snapshot_budget_gate.evaluate(root, reserve_bytes=max(2 * len(payload), 1),
                                                 reserve_files=2, reserve_largest_file_bytes=max(len(payload), 1))
    if failures:
        raise ValueError('snapshot reservation failed')
    fd, temp = tempfile.mkstemp(prefix='.analytics-import-', dir=output.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic no-overwrite publication. Existing owner evidence is never replaced.
        os.link(temp, output, follow_symlinks=False)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('csv_file')
    args = parser.parse_args(argv)
    try:
        source = Path(args.csv_file)
        payload = parse_csv(read_source(source), source.name)
        create_output(payload)
    except (OSError, ValueError, UnicodeError, csv.Error, OverflowError):
        print('Analytics import blocked: invalid, unsafe, oversized, existing, or unavailable input/output.', file=sys.stderr)
        return 1
    print(json.dumps({'imported': len(json.loads(payload)['videos']), 'output': 'state/analytics.json'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
