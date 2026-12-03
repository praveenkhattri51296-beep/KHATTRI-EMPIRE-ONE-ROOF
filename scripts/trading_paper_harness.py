#!/usr/bin/env python3
"""Trading paper harness: deterministic paper ledger with fail-closed risk rules.

Paper only. Live order placement is hard-disabled in code (LIVE_ENABLED is False and
cannot be switched by config). Rules mirror the owner's written trading rules:
per-trade stop-loss, 2-loss cooldown, and a daily loss stop.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_ENABLED = False  # hard-off; no config path can enable live orders here.
DEFAULT_RULES = {
    "starting_cash": 1000.0,
    "risk_per_trade": 0.02,      # max 2% of equity lost per trade (stop distance)
    "stop_loss_pct": 0.01,       # 1% adverse move closes the position
    "max_consecutive_losses": 2,  # 2 losses in a row -> entries blocked (cooldown)
    "daily_loss_limit": 0.05,    # 5% equity lost in a day -> no new entries that day
}


class LiveTradingDisabled(RuntimeError):
    pass


@dataclass
class PaperBroker:
    rules: dict = field(default_factory=lambda: dict(DEFAULT_RULES))
    cash: float = 0.0
    equity_day_start: float = 0.0
    consecutive_losses: int = 0
    blocked_reason: str | None = None
    trades: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.cash = float(self.rules["starting_cash"])
        self.equity_day_start = self.cash

    def start_day(self) -> None:
        self.equity_day_start = self.cash
        if self.blocked_reason == "daily_loss_limit":
            self.blocked_reason = None

    def _check_entry(self) -> None:
        if self.blocked_reason:
            raise PermissionError(f"entries blocked: {self.blocked_reason}")

    def open_trade(self, symbol: str, price: float, size: float) -> dict:
        self._check_entry()
        if price <= 0 or size <= 0:
            raise ValueError("price and size must be positive")
        cost = price * size
        if cost > self.cash:
            raise ValueError("insufficient paper cash")
        self.cash -= cost
        trade = {"symbol": symbol, "entry": price, "size": size, "status": "open"}
        self.trades.append(trade)
        return trade

    def close_trade(self, trade: dict, exit_price: float) -> dict:
        if trade.get("status") != "open":
            raise ValueError("trade is not open")
        stop = trade["entry"] * (1 - self.rules["stop_loss_pct"])
        # Stop-loss: a price below the stop closes at the stop, never worse.
        fill = max(exit_price, stop)
        pnl = (fill - trade["entry"]) * trade["size"]
        self.cash += fill * trade["size"]
        trade.update(status="closed", exit=fill, pnl=round(pnl, 6))
        if pnl < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0
        self._apply_guards()
        return trade

    def _apply_guards(self) -> None:
        if self.consecutive_losses >= self.rules["max_consecutive_losses"]:
            self.blocked_reason = "cooldown_after_losses"
        loss_today = (self.equity_day_start - self.cash) / self.equity_day_start
        if loss_today >= self.rules["daily_loss_limit"]:
            self.blocked_reason = "daily_loss_limit"

    def place_live_order(self, *args, **kwargs):
        raise LiveTradingDisabled("live trading is disabled in this harness")


def evaluate(rules: dict | None = None) -> dict:
    """Run a fixed deterministic paper scenario and report pass/fail."""
    broker = PaperBroker(rules=dict(rules or DEFAULT_RULES))
    failures: list[str] = []

    t1 = broker.open_trade("PAPER-A", 100.0, 1.0)
    broker.close_trade(t1, 99.0)  # loss -> stopped at 99.0
    if t1["pnl"] >= 0:
        failures.append("stop-loss did not close at a loss")

    t2 = broker.open_trade("PAPER-B", 100.0, 1.0)
    broker.close_trade(t2, 90.0)  # gap down, still capped at stop
    if t2["exit"] != 99.0:
        failures.append("gap-down exit was not capped at stop")
    if broker.blocked_reason != "cooldown_after_losses":
        failures.append("2-loss cooldown did not engage")

    try:
        broker.open_trade("PAPER-C", 100.0, 1.0)
        failures.append("entry allowed during cooldown")
    except PermissionError:
        pass

    try:
        broker.place_live_order()
        failures.append("live order path reachable")
    except LiveTradingDisabled:
        pass

    return {
        "ok": not failures,
        "mode": "PAPER_ONLY",
        "live_enabled": LIVE_ENABLED,
        "cash": round(broker.cash, 6),
        "blocked_reason": broker.blocked_reason,
        "failures": failures,
    }


def main() -> int:
    report = evaluate()
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
