#!/usr/bin/env python3
"""Paper trading strategy + quality gate. Paper only; no live orders.

Strategy: deterministic SMA crossover on a supplied price series. A signal is only
acted on if the quality gate passes, and actions go through the paper broker, which has
its own stop-loss, cooldown and daily-stop guards.
"""
from __future__ import annotations

import json

from scripts.trading_paper_harness import LIVE_ENABLED, PaperBroker

FAST, SLOW = 3, 5
MIN_BARS = SLOW + 2


def sma(values: list[float], n: int) -> float:
    return sum(values[-n:]) / n


def signal(prices: list[float]) -> str:
    """Return BUY, SELL or HOLD for the latest bar. Pure function."""
    if len(prices) < SLOW + 1:
        return "HOLD"
    prev_fast = sum(prices[-FAST - 1:-1]) / FAST
    prev_slow = sum(prices[-SLOW - 1:-1]) / SLOW
    fast, slow = sma(prices, FAST), sma(prices, SLOW)
    if prev_fast <= prev_slow and fast > slow:
        return "BUY"
    if prev_fast >= prev_slow and fast < slow:
        return "SELL"
    return "HOLD"


def quality_gate(prices: list[float]) -> dict:
    """Fail-closed checks before any paper action is allowed."""
    failures = []
    if LIVE_ENABLED:
        failures.append("live flag must stay off")
    if len(prices) < MIN_BARS:
        failures.append(f"need at least {MIN_BARS} bars, got {len(prices)}")
    if any((not isinstance(p, (int, float))) or p <= 0 for p in prices):
        failures.append("prices must be positive numbers")
    return {"ok": not failures, "failures": failures}


def run_paper(prices: list[float], size: float = 1.0) -> dict:
    gate = quality_gate(prices)
    if not gate["ok"]:
        return {"ok": False, "gate": gate, "trades": [], "cash": None}
    broker = PaperBroker()
    open_trade = None
    for i in range(SLOW + 1, len(prices) + 1):
        window = prices[:i]
        price = window[-1]
        action = signal(window)
        if action == "BUY" and open_trade is None and broker.blocked_reason is None:
            open_trade = broker.open_trade("PAPER", price, size)
        elif action == "SELL" and open_trade is not None:
            broker.close_trade(open_trade, price)
            open_trade = None
    if open_trade is not None:
        broker.close_trade(open_trade, prices[-1])
    return {
        "ok": True,
        "gate": gate,
        "trades": [{k: t[k] for k in ("entry", "exit", "pnl", "status")} for t in broker.trades],
        "cash": round(broker.cash, 6),
    }


if __name__ == "__main__":
    demo = [10, 10, 10, 10, 10, 11, 12, 13, 12, 11, 10, 9, 8, 9, 10, 11]
    print(json.dumps(run_paper(demo), indent=2))
