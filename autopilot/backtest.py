"""Read-only, leakage-resistant calibration of cached creative hypotheses."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

MAX_SNAPSHOT_BYTES = 2_000_000
MIN_MATCHED = 5
_EXPLICIT_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-5][0-9])\Z"
)
def _unique_snapshot_fields(pairs: list[tuple[str, object]]) -> dict:
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("duplicate snapshot field")
    return doc


def _rows(path: Path, field: str) -> list:
    # Only the two fixed local snapshot paths are read. A missing, replaced,
    # linked or ambiguous snapshot is not evidence and is never repaired in place.
    try:
        from scripts.v1_release_evidence import _read
        raw, _ = _read(path.absolute(), MAX_SNAPSHOT_BYTES)
        # Keep row-level metric deferral: one invalid numeric observation must
        # not discard unrelated valid rows. Duplicate fields still reject input.
        doc = json.loads(raw, object_pairs_hook=_unique_snapshot_fields)
    except (OSError, ValueError, RecursionError):
        return []
    rows = doc.get(field) if isinstance(doc, dict) else None
    return rows if isinstance(rows, list) else []


def _time(value: object) -> datetime:
    if not isinstance(value, str) or not _EXPLICIT_TIME.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError("explicit known UTC offset required")
    return datetime.fromisoformat(value.removesuffix("Z") + "+00:00" if value.endswith("Z") else value).astimezone(
        timezone.utc
    )


def _video_id(row: dict) -> str | None:
    value = row.get("video_id")
    return value if isinstance(value, str) and value.strip() else None


def _index(rows: list) -> tuple[dict[str, dict], set[str]]:
    index: dict[str, dict] = {}
    repeated: set[str] = set()
    video_counts: Counter[str] = Counter()
    for row in rows:
        if not isinstance(row, dict):
            continue
        video_id = _video_id(row)
        if video_id is not None:
            video_counts[video_id] += 1
        key = row.get("slug") or video_id
        if isinstance(key, str) and key.strip():
            if key in index:
                repeated.add(key)
            else:
                index[key] = row
    # Different slugs are not independent evidence for one exact video ID.
    repeated.update(key for key, row in index.items()
                    if (video_id := _video_id(row)) is not None and video_counts[video_id] > 1)
    return index, repeated


def _number(value: object) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    # Match the current importer/summary percentage contract, not an arbitrary
    # nonnegative quantity. Invalid pairs cannot establish calibration.
    return number if math.isfinite(number) and 0 <= number <= 100 else None


def backtest(root: Path) -> dict[str, Any]:
    """Compare the same exact cached inputs with or without network access."""
    hypotheses, duplicated_hypotheses = _index(_rows(root / "state/creative-hypotheses.json", "hypotheses"))
    observed, duplicated_observations = _index(_rows(root / "state/analytics.json", "videos"))
    ambiguous = duplicated_hypotheses | duplicated_observations
    rejected = []
    errors = []
    matched = 0
    for key, item in hypotheses.items():
        actual = observed.get(key)
        if actual is None:
            continue
        if key in ambiguous:
            rejected.append({"key": key, "reason": "duplicate hypothesis or observation identity"})
            continue
        registered_id, observed_id = _video_id(item), _video_id(actual)
        if registered_id is not None and observed_id is not None and registered_id != observed_id:
            rejected.append({"key": key, "reason": "matched key refers to different video IDs"})
            continue
        try:
            if _time(item.get("registered_at")) >= _time(actual.get("published_at")):
                rejected.append({"key": key, "reason": "look-ahead: hypothesis was not registered before publication"})
                continue
        except (ValueError, OverflowError):
            rejected.append({"key": key, "reason": "timestamp evidence missing or invalid"})
            continue
        prediction = item.get("prediction")
        if not isinstance(prediction, dict):
            continue
        row_errors = []
        for name in ("ctr", "avg_view_percentage"):
            expected, value = _number(prediction.get(name)), _number(actual.get(name))
            if expected is not None and value is not None:
                row_errors.append(round(abs(expected - value), 3))
        if row_errors:
            matched += 1
            errors.extend(row_errors)
    return {
        "status": "calibrated" if matched >= MIN_MATCHED else "waiting-data",
        "matched": matched,
        "rejected": rejected,
        "mean_absolute_error": round(mean(errors), 3) if errors else None,
        "minimum_matched_for_calibration": MIN_MATCHED,
        "rule": "No view forecast; only timestamped hypothesis error against owner/official observations.",
    }
