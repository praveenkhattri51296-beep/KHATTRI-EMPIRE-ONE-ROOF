#!/usr/bin/env python3
"""200-Team Unlist-vs-Keep quorum evaluator — dry-run only.

Evaluates mature, low-performing video metrics under strict safety checks. This
module never changes platform visibility, writes learning state, or sends
notifications. A qualifying row is reported as ``WOULD_UNLIST_DRY_RUN`` only.
Callers may narrow an evaluation to a channel and fallback candidates; this is
used for synthetic Facebook fallback validation without treating owner-published
CH3 videos as evidence.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_telegram_unlist_gate  # noqa: E402


def _measured_percentage(value: Any) -> float | None:
    """Accept only finite JSON numeric percentages, not booleans or coercible strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return number if math.isfinite(number) and 0.0 <= number <= 100.0 else None


def evaluate_unlist_quorum(
    metric: dict[str, Any],
    *,
    learnings_path: Path = ch1_telegram_unlist_gate.LEARNINGS_PATH,
    channel_filter: str | None = None,
    fallback_only: bool = False,
) -> dict[str, Any]:
    """Evaluate one row without side effects; ``learnings_path`` is legacy-only."""
    # Retain the old keyword for callers, but the dry-run contract never writes it.
    _ = learnings_path
    if not isinstance(metric, dict):
        metric = {}
    vid = str(metric.get("video_id") or "")
    title = str(metric.get("title") or vid)
    channel = str(metric.get("channel") or metric.get("platform") or "")
    candidate_type = str(metric.get("candidate_type") or "")
    evidence_source = str(metric.get("evidence_source") or "")
    try:
        views = int(metric.get("views") or 0)
    except (TypeError, ValueError, OverflowError):
        views = 0
    try:
        age_hours = float(metric.get("age_hours") or 0.0)
    except (TypeError, ValueError, OverflowError):
        age_hours = 0.0
    ctr_value = _measured_percentage(metric.get("ctr_pct"))
    ctr_measured = ctr_value is not None
    ctr_pct = ctr_value if ctr_value is not None else 0.0
    retention_value = _measured_percentage(metric.get("avg_retention_pct"))
    retention_measured = retention_value is not None
    retention_pct = retention_value if retention_value is not None else 0.0
    campaign_unlocked_verified = metric.get("campaign_locked") is False
    is_fallback = (
        metric.get("fallback_candidate") is True
        or metric.get("is_fallback") is True
        or candidate_type.casefold() == "fallback"
    )

    checks = {
        "mature_sample_views_1000": views >= 1000,
        "mature_age_72h": age_hours >= 72.0,
        "ctr_measurement_present": ctr_measured,
        "low_ctr_below_2_5": ctr_measured and ctr_pct < 2.5,
        "retention_measurement_present": retention_measured,
        "low_retention_below_22": retention_measured and retention_pct < 22.0,
        "no_campaign_or_sponsor_lock": campaign_unlocked_verified,
    }
    if channel_filter is not None:
        checks["channel_matches_filter"] = channel.casefold() == channel_filter.casefold()
    if fallback_only:
        checks["fallback_candidate"] = is_fallback

    quorum_candidate = all(checks.values())
    return {
        "video_id": vid,
        "title": title,
        "channel": channel or "UNSPECIFIED",
        "candidate_type": candidate_type or "UNSPECIFIED",
        "evidence_source": evidence_source or "UNSPECIFIED",
        "decision": "WOULD_UNLIST_DRY_RUN" if quorum_candidate else "KEEP_PUBLIC",
        "checks": checks,
        "dry_run": True,
        "external_unlist_performed": False,
        "learning_write_performed": False,
        "destructive_delete": False,
        "notification_text": None,
    }


def run_quorum_batch(
    metrics: list[dict[str, Any]],
    *,
    learnings_path: Path = ch1_telegram_unlist_gate.LEARNINGS_PATH,
    channel_filter: str | None = None,
    fallback_only: bool = False,
) -> dict[str, Any]:
    """Return dry-run candidates only; no platform or filesystem mutation occurs."""
    decisions = [
        evaluate_unlist_quorum(
            metric,
            learnings_path=learnings_path,
            channel_filter=channel_filter,
            fallback_only=fallback_only,
        )
        for metric in metrics
    ]
    candidates = [d for d in decisions if d["decision"] == "WOULD_UNLIST_DRY_RUN"]
    scope_filtered = sum(
        1
        for row in decisions
        if row["checks"].get("channel_matches_filter") is False
        or row["checks"].get("fallback_candidate") is False
    )
    return {
        "schema": "KHATTRI_200_TEAM_UNLIST_QUORUM_V1",
        "mode": "DRY_RUN_ONLY",
        "dry_run": True,
        "evaluated": len(decisions),
        "scope_filtered_count": scope_filtered,
        "would_unlist_count": len(candidates),
        "auto_unlisted_count": 0,
        "unlisted_count": 0,
        "kept_public_count": len(decisions) - len(candidates),
        "decisions": decisions,
        "dry_run_candidates": candidates,
        "notifications": [],
        "boundaries": {
            "permanent_delete_allowed": False,
            "stalls_auto_publish": False,
            "external_unlist_performed": False,
            "learning_write_performed": False,
            "publishing_authorized": False,
        },
    }


def main() -> int:
    analytics_path = ROOT / "runtime" / "analytics" / "video-metrics.json"
    metrics = json.loads(analytics_path.read_text(encoding="utf-8")) if analytics_path.is_file() else []
    print(json.dumps(run_quorum_batch(metrics), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
