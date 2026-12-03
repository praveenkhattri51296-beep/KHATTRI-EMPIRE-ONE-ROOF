#!/usr/bin/env python3
"""Trading readiness gate: evidence-only score out of 100. Paper only.

The score counts only verifiable repo evidence. Live readiness needs an owner
authorization receipt, which this gate never fabricates; without it the live
component stays at 0 and the overall score is capped below 100.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_RECEIPT = ROOT / "config" / "trading-owner-live-receipt.json"
COMPONENTS = {
    "paper_harness": ("scripts/trading_paper_harness.py", "tests/test_trading_paper_harness.py", 25),
    "paper_strategy": ("scripts/trading_strategy_paper.py", "tests/test_trading_strategy_paper.py", 25),
    "readiness_gate": ("scripts/trading_readiness_gate.py", "tests/test_trading_readiness_gate.py", 15),
}
LIVE_WEIGHT = 35  # reserved for owner-authorized live path; 0 without receipt
PAPER_MAX = sum(v[2] for v in COMPONENTS.values())


def _present(rel: str) -> bool:
    return (ROOT / rel).is_file()


def evaluate(root: Path = ROOT) -> dict:
    parts = {}
    for name, (src, test, weight) in COMPONENTS.items():
        ok = (root / src).is_file() and (root / test).is_file()
        parts[name] = {"score": weight if ok else 0, "max": weight, "evidence": [src, test]}
    live_receipt = (root / "config" / "trading-owner-live-receipt.json").is_file()
    parts["live_owner_receipt"] = {
        "score": LIVE_WEIGHT if live_receipt else 0,
        "max": LIVE_WEIGHT,
        "evidence": ["config/trading-owner-live-receipt.json"],
    }
    total = sum(p["score"] for p in parts.values())
    if not live_receipt:
        total = min(total, 100 - LIVE_WEIGHT)
    return {
        "score": total,
        "out_of": 100,
        "live_enabled": False,
        "state": "PAPER_READY" if not live_receipt else "LIVE_CANDIDATE",
        "components": parts,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
