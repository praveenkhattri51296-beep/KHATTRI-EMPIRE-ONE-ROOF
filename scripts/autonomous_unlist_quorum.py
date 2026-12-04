#!/usr/bin/env python3
"""200-Team Autonomous Unlist vs Keep-Public Consensus Quorum.

Evaluates `UNDERPERFORMER_GHATIYA` videos under strict multi-signal safety gates
so auto-publish never stalls while protecting healthy/new videos from premature unlisting:
  1. Minimum maturity: views >= 1000 AND age_hours >= 72 (never touches fresh uploads).
  2. Dual failure proof: ctr_pct < 2.5 AND avg_retention_pct < 22.0.
  3. Zero sponsorship/campaign lock (`campaign_locked: false`).
  4. Never permanently deletes a video (only `unlisted` privacy status transition).
  5. Writes root-cause lessons to `runtime/self-improve/learnings.json` and emits
     concise "Bhai ho gaya" Telegram notification.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_telegram_unlist_gate  # noqa: E402


def evaluate_unlist_quorum(metric: dict[str, Any], *, learnings_path: Path = ch1_telegram_unlist_gate.LEARNINGS_PATH) -> dict[str, Any]:
    vid = str(metric.get("video_id") or "")
    title = str(metric.get("title") or vid)
    views = int(metric.get("views") or 0)
    age_hours = float(metric.get("age_hours") or 0.0)
    ctr_pct = float(metric.get("ctr_pct") or 0.0)
    retention_pct = float(metric.get("avg_retention_pct") or 0.0)
    campaign_locked = bool(metric.get("campaign_locked", False))

    checks = {
        "mature_sample_views_1000": views >= 1000,
        "mature_age_72h": age_hours >= 72.0,
        "low_ctr_below_2_5": ctr_pct < 2.5,
        "low_retention_below_22": retention_pct < 22.0,
        "no_campaign_or_sponsor_lock": not campaign_locked,
    }
    quorum_unlist = all(checks.values())

    if quorum_unlist:
        ch1_telegram_unlist_gate.record_self_improve_learning(
            {
                "video_id": vid,
                "title": title,
                "verdict": "AUTO_UNLIST_BY_200_TEAM",
                "ctr_pct": ctr_pct,
                "avg_retention_pct": retention_pct,
                "lessons": ["Dual CTR<2.5% & Retention<22% after 72h; replaced hook/thumbnail template."],
            },
            learnings_path=learnings_path,
        )
        decision = "UNLIST_BY_200_TEAM"
        notify_msg = (
            f"🧹 *Bhai ho gaya — 200-Team Auto-Unlist:* `{title}` (`{vid}`) ko "
            f"low CTR `{ctr_pct}%` & retention `{retention_pct}%` par safe *Unlist* mark kiya gaya; "
            f"auto-publish non-stop chal raha hai ⚡"
        )
    else:
        decision = "KEEP_PUBLIC"
        notify_msg = None

    return {
        "video_id": vid,
        "title": title,
        "decision": decision,
        "checks": checks,
        "destructive_delete": False,
        "notification_text": notify_msg,
    }


def run_quorum_batch(metrics: list[dict[str, Any]], *, learnings_path: Path = ch1_telegram_unlist_gate.LEARNINGS_PATH) -> dict[str, Any]:
    decisions = [evaluate_unlist_quorum(m, learnings_path=learnings_path) for m in metrics]
    unlisted = [d for d in decisions if d["decision"] == "UNLIST_BY_200_TEAM"]
    kept = [d for d in decisions if d["decision"] == "KEEP_PUBLIC"]
    return {
        "schema": "KHATTRI_200_TEAM_UNLIST_QUORUM_V1",
        "evaluated": len(decisions),
        "auto_unlisted_count": len(unlisted),
        "kept_public_count": len(kept),
        "decisions": decisions,
        "notifications": [d["notification_text"] for d in unlisted if d.get("notification_text")],
        "boundaries": {
            "permanent_delete_allowed": False,
            "stalls_auto_publish": False,
        },
    }


def main() -> int:
    analytics_path = ROOT / "runtime" / "analytics" / "video-metrics.json"
    metrics = json.loads(analytics_path.read_text(encoding="utf-8")) if analytics_path.is_file() else []
    print(json.dumps(run_quorum_batch(metrics), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
