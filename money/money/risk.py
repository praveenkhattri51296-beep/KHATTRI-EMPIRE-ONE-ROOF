"""Risk management — the 1% rule, ATR stop, daily circuit breaker."""
from __future__ import annotations


class RiskManager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.equity = cfg.paper_equity
        self.daily_start = cfg.paper_equity
        self.stop_trading_today = False

    def can_trade(self) -> bool:
        if self.stop_trading_today:
            return False
        loss = self.equity - self.daily_start
        if loss <= -self.daily_start * self.cfg.daily_loss_limit_pct / 100:
            self.stop_trading_today = True
            return False
        return True

    def position_size(self, price: float, atr_stop: float) -> float:
        """USDT amount such that a stop hit loses exactly risk_per_trade_pct of equity."""
        risk_usdt = self.equity * self.cfg.risk_per_trade_pct / 100
        stop_dist = price - atr_stop
        if stop_dist <= 0:
            return 0.0
        qty = risk_usdt / stop_dist
        # cap notional at 3x equity (no leverage by default, but keep sane)
        return min(qty, self.equity * 3.0)

    def on_trade_result(self, pnl_usdt: float) -> None:
        self.equity += pnl_usdt
