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
import re
import sys
import tempfile
from pathlib import Path
from decimal import Decimal, InvalidOperation

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autopilot.safety import stop_requested
from scripts.ci_artifact_secret_gate import MAX_FILE as MAX_OUTPUT

try:
    from scripts import snapshot_budget_gate
except ModuleNotFoundError:
    import snapshot_budget_gate

ROOT = Path(__file__).resolve().parents[1]
MAX_INPUT = 2_000_000
# Output must fit the existing summary reader's shared MAX_FILE bound.
MAX_ROWS = 10_000
MAX_FIELD = 20_000
ALIASES = {"video id": "video_id", "video_id": "video_id", "title": "title", "impressions click-through rate (%)": "ctr", "ctr": "ctr", "average percentage viewed (%)": "avg_view_percentage", "avg_view_percentage": "avg_view_percentage", "returning viewers": "returning_viewers", "returning_viewers": "returning_viewers", "slug": "slug", "published at": "published_at", "published_at": "published_at", "impressions": "impressions"}


def _numeric_text(value, percent=False):
    """Validate export notation before removing allowed display punctuation."""
    text = str(value).strip()
    if percent and text.endswith('%'):
        text = text[:-1].rstrip()
    if not re.fullmatch(r'[+-]?(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', text):
        raise ValueError('invalid numeric notation')
    return text.replace(',', '')


def number(value, percent=False):
    if value is None or not str(value).strip():
        return None
    n = float(_numeric_text(value, percent))
    if not math.isfinite(n) or (percent and not 0 <= n <= 100):
        raise ValueError('invalid numeric field')
    return n


def count(value) -> int:
    """Exact nonnegative count, bounded for JSON/JavaScript interoperability."""
    if value is None or not str(value).strip():
        return 0  # Preserve existing missing-count behavior; not observed zero proof.
    try:
        n = Decimal(_numeric_text(value))
        if (not n.is_finite() or not 0 <= n <= 2**53 - 1
                or n != n.to_integral_value()):
            raise ValueError('invalid count field')
        return int(n)
    except InvalidOperation as exc:
        raise ValueError('invalid count field') from exc


def parse_csv(data: bytes, source_name: str) -> bytes:
    if len(data) > MAX_INPUT:
        raise ValueError('input too large')
    rows = []
    seen_ids = set()
    returning_total = 0
    old_limit = csv.field_size_limit()
    try:
        csv.field_size_limit(MAX_FIELD)
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
        if not reader.fieldnames or len(reader.fieldnames) > 100 or any(not isinstance(k, str) or not k.strip() for k in reader.fieldnames):
            raise ValueError('invalid headers')
        headers = [ALIASES.get(k.strip().lower(), k.strip().lower()) for k in reader.fieldnames]
        if len(headers) != len(set(headers)) or 'video_id' not in headers:
            raise ValueError('ambiguous or missing headers')
        for index, values in enumerate(reader):
            if index >= MAX_ROWS or None in values or any(v is None for v in values.values()):
                raise ValueError('row budget or shape exceeded')
            normalized = {ALIASES.get(k.strip().lower(), k.strip().lower()): v for k, v in values.items()}
            vid = (normalized.get('video_id') or '').strip()
            if not vid:
                continue
            if vid in seen_ids:
                raise ValueError('duplicate video identity')
            seen_ids.add(vid)
            returning = count(normalized.get('returning_viewers'))
            returning_total += returning
            # Match the existing summary's interoperable aggregate domain before
            # creating immutable first-import evidence that it cannot consume.
            if returning_total > 2**53 - 1:
                raise ValueError('aggregate returning count exceeded')
            rows.append({'video_id': vid, 'slug': (normalized.get('slug') or '').strip() or None,
                         'title': (normalized.get('title') or '')[:100],
                         'published_at': (normalized.get('published_at') or '').strip() or None,
                         'impressions': count(normalized.get('impressions')),
                         'ctr': number(normalized.get('ctr'), True),
                         'avg_view_percentage': number(normalized.get('avg_view_percentage'), True),
                         'returning_viewers': returning})
    finally:
        csv.field_size_limit(old_limit)
    payload = json.dumps({'source': source_name, 'videos': rows}, indent=2, allow_nan=False).encode('utf-8')
    if len(payload) > MAX_OUTPUT:
        raise ValueError('output too large')
    return payload


def read_source(path: Path) -> bytes:
    # Share descriptor/ancestor/reparse/link and bounded-read checks with
    # existing evidence consumers instead of maintaining a weaker second reader.
    from scripts.v1_release_evidence import _read
    data, _ = _read(Path(path).absolute(), MAX_INPUT)
    return data


def create_output(payload: bytes, root: Path = ROOT) -> None:
    if stop_requested(root)[0]:
        raise ValueError('STOP active')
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
        # Recheck after writing/fsync, before the no-overwrite publication.
        if stop_requested(root)[0]:
            raise ValueError('STOP active')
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
        if stop_requested(ROOT)[0]:
            raise ValueError('STOP active')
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
