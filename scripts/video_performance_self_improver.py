#!/usr/bin/env python3
"""Video Performance Self-Improvement Grader & Underperformer Unlist-Staging Gate.

Evaluates published video performance metrics (CTR, avg view duration %, retention)
to classify each video as MASTERPIECE, SOLID, or UNDERPERFORMER_GHATIYA:
  - Extracts concrete self-improvement lessons (what hook/topic won vs failed).
  - Stages UNDERPERFORMER_GHATIYA videos as `UNLIST_CANDIDATE` with evidence.
  - Fail-closed safety: NEVER unlists live YouTube videos automatically without
    explicit owner opt-in/grant (`auto_unlist_live_youtube: false`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def grade_video_performance(metric: dict[str, Any]) -> dict[str, Any]:
    vid = str(metric.get("video_id") or "")
    title = str(metric.get("title") or "")
    ctr_pct = float(metric.get("ctr_pct") or 0.0)
    avg_retention_pct = float(metric.get("avg_retention_pct") or 0.0)
    views = int(metric.get("views") or 0)

    if views < 100:
        return {
            "video_id": vid,
            "title": title,
            "verdict": "INSUFFICIENT_DATA",
            "recommended_action": "WAIT_FOR_SAMPLE_WINDOW",
            "lessons": ["Under 100 views; keep public during discovery window."],
        }

    lessons: list[str] = []
    if ctr_pct < 3.0:
        lessons.append("Weak packaging: upgrade thumbnail contrast and curiosity-gap title.")
    if avg_retention_pct < 28.0:
        lessons.append("Early drop-off: tighten first 15s hook and cut slow intro beats.")

    if ctr_pct >= 6.5 and avg_retention_pct >= 45.0:
        verdict = "MASTERPIECE"
        action = "CLONE_WINNING_FORMULA"
        lessons.append("High CTR + strong retention: reuse hook pacing and topic cluster.")
    elif ctr_pct >= 3.5 and avg_retention_pct >= 30.0:
        verdict = "SOLID"
        action = "KEEP_AND_ITERATE"
    else:
        verdict = "UNDERPERFORMER_GHATIYA"
        action = "STAGE_UNLIST_FOR_OWNER_APPROVAL"

    return {
        "video_id": vid,
        "title": title,
        "ctr_pct": ctr_pct,
        "avg_retention_pct": avg_retention_pct,
        "views": views,
        "verdict": verdict,
        "recommended_action": action,
        "lessons": lessons,
    }


def evaluate_batch(metrics: list[dict[str, Any]]) -> dict[str, Any]:
    graded = [grade_video_performance(m) for m in metrics]
    unlist_candidates = [g for g in graded if g["verdict"] == "UNDERPERFORMER_GHATIYA"]
    winners = [g for g in graded if g["verdict"] == "MASTERPIECE"]
    return {
        "schema": "KHATTRI_VIDEO_SELF_IMPROVE_V1",
        "evaluated_count": len(graded),
        "masterpieces": len(winners),
        "underperformer_unlist_candidates": len(unlist_candidates),
        "results": graded,
        "unlist_queue": unlist_candidates,
        "honesty_boundaries": {
            "auto_unlist_live_youtube": False,
            "requires_explicit_owner_unlist_approval": True,
        },
    }


def main() -> int:
    # Default safe local summary when no external YouTube Analytics export is mounted
    analytics_path = ROOT / "runtime" / "analytics" / "video-metrics.json"
    metrics = json.loads(analytics_path.read_text(encoding="utf-8")) if analytics_path.is_file() else []
    print(json.dumps(evaluate_batch(metrics), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
