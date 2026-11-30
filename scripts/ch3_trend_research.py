#!/usr/bin/env python3
"""CH3 trend-research engine — ranks whatever real trend signal exists.

Honesty constraint: this sandbox cannot browse YouTube/Instagram/Facebook
directly (see docs/MULTI-CHANNEL-VOICE-CONTENT-ALIGNMENT.md section 0), so
this script does not invent trend data. It reads a local signal feed
(`config/ch3-trend-signals.json`) that a future scraper job — running on the
owner's own machine with real platform access — is meant to populate, and
it ranks whatever is actually there with a real, tested scoring formula. If
the feed is empty or missing, it says so honestly instead of fabricating a
recommendation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SIGNALS_REL = Path("config/ch3-trend-signals.json")
MAX_RECENCY_DAYS = 30  # signal older than this contributes zero recency weight


def _load_signals(root: Path) -> list[dict[str, Any]]:
    path = root / SIGNALS_REL
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(doc, dict):
        return []
    signals = doc.get("signals")
    if not isinstance(signals, list):
        return []
    valid = []
    for row in signals:
        if (
            isinstance(row, dict)
            and isinstance(row.get("topic"), str) and row["topic"].strip()
            and isinstance(row.get("format"), str) and row["format"].strip()
            and type(row.get("recency_days")) in (int, float) and row["recency_days"] >= 0
            and type(row.get("engagement_score")) in (int, float) and 0 <= row["engagement_score"] <= 100
            and isinstance(row.get("source"), str) and row["source"].strip()
        ):
            valid.append(row)
    return valid


def _recency_weight(recency_days: float) -> float:
    return max(0.0, 1.0 - (recency_days / MAX_RECENCY_DAYS))


def rank_signals(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranked = []
    for row in signals:
        composite = round(row["engagement_score"] * _recency_weight(row["recency_days"]), 2)
        ranked.append({**row, "composite_score": composite})
    ranked.sort(key=lambda r: r["composite_score"], reverse=True)
    return ranked


def research(root: Path = ROOT) -> dict[str, Any]:
    signals = _load_signals(root)
    if not signals:
        return {
            "schema": "CH3_TREND_RESEARCH_V1",
            "channel": "CH3",
            "signals_available": 0,
            "recommendation": None,
            "honesty_caveat": (
                "No live trend-signal feed is configured yet; this sandbox cannot browse "
                "YouTube/Instagram/Facebook directly. Populate config/ch3-trend-signals.json "
                "from a job with real platform access (owner's own machine) to activate ranking."
            ),
        }
    ranked = rank_signals(signals)
    return {
        "schema": "CH3_TREND_RESEARCH_V1",
        "channel": "CH3",
        "signals_available": len(signals),
        "recommendation": ranked[0],
        "ranked": ranked,
    }


def main() -> int:
    print(json.dumps(research(ROOT), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
