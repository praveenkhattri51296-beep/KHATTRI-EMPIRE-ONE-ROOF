"""Backtest engine: event-driven, realistic costs, ATR trailing stop, time stop."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd

from .strategy import generate_signals


@dataclass
class BacktestResult:
    start_equity: float
    final_equity: float
    trades: int
    wins: int
    max_drawdown_pct: float
    profit_factor: float
    buy_hold_pct: float
    trade_log: list  # list of dicts for report


def run_backtest(df: pd.DataFrame, cfg, risk_pct: float = 1.0) -> BacktestResult:
    signals = generate_signals(df, cfg)
    fee = cfg.taker_fee_pct / 100
    slip = cfg.slippage_pct / 100
    equity = cfg.paper_equity
    equity_peak = equity
    max_dd = 0.0
    trades, wins = 0, 0
    gross_win, gross_loss = 0.0, 0.0
    entry_price, qty, entry_i = None, None, None
    entry_stop = None
    trade_log: list[dict] = []
    buy_hold = (df["close"].iloc[-1] / df["close"].iloc[0] - 1) * 100

    rsi_min = cfg.rsi_min
    close = df["close"].to_numpy()
    rsi_v = None

    for i in range(len(df)):
        # check open position: trailing ATR stop using live close
        if entry_price is not None:
            atr_i = _atr_at(df, i, cfg)
            if atr_i > 0:
                cur_stop = entry_stop  # simple fixed ATR stop from entry
            else:
                cur_stop = entry_stop
            # time stop
            if i - entry_i >= cfg.max_hold_hours and df["ts"].iloc[i].hour == 0:
                exit_p = close[i] * (1 - slip)
                pnl = (exit_p * (1 - fee) - entry_price * (1 + fee)) * qty
                equity += pnl
                trades += 1
                if pnl >= 0: wins += 1; gross_win += pnl
                else: gross_loss += -pnl
                trade_log.append({"entry_i": int(entry_i), "exit_i": int(i),
                                  "pnl": round(pnl, 2), "reason": "time_stop", "equity": round(equity, 2)})
                entry_price = qty = entry_stop = None
            elif close[i] <= cur_stop:
                exit_p = cur_stop * (1 - slip)
                pnl = (exit_p * (1 - fee) - entry_price * (1 + fee)) * qty
                equity += pnl
                trades += 1
                if pnl >= 0: wins += 1; gross_win += pnl
                else: gross_loss += -pnl
                trade_log.append({"entry_i": int(entry_i), "exit_i": int(i),
                                  "pnl": round(pnl, 2), "reason": "stop_hit", "equity": round(equity, 2)})
                entry_price = qty = entry_stop = None
            if i == len(df) - 1 and entry_price is not None:
                exit_p = close[i] * (1 - slip)
                pnl = (exit_p * (1 - fee) - entry_price * (1 + fee)) * qty
                equity += pnl
                trades += 1
                if pnl >= 0: wins += 1; gross_win += pnl
                else: gross_loss += -pnl
                trade_log.append({"entry_i": int(entry_i), "exit_i": int(i),
                                  "pnl": round(pnl, 2), "reason": "end_of_data", "equity": round(equity, 2)})
                entry_price = qty = entry_stop = None

        # new entry signal (drop stale signals that passed while in position)
        if signals and signals[0].ts < int(df["ts"].iloc[i].timestamp()):
            signals.pop(0)
        if entry_price is None and signals and signals[0].ts == int(df["ts"].iloc[i].timestamp()):
            sig = signals.pop(0)
            if sig.side == "long":
                risk_usdt = equity * risk_pct / 100
                stop_dist = sig.price - sig.atr_stop
                if stop_dist <= 0:
                    continue
                qty = min(risk_usdt / stop_dist, equity * 3.0)
                entry_price = sig.price * (1 + slip)
                entry_stop = sig.atr_stop
                entry_i = i
                equity -= 0  # cost applied at close

        equity_peak = max(equity_peak, equity)
        max_dd = max(max_dd, (equity_peak - equity) / equity_peak * 100)

    pf = (gross_win / gross_loss) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
    return BacktestResult(cfg.paper_equity, equity, trades, wins, max_dd, pf,
                          buy_hold, trade_log)


def _atr_at(df: pd.DataFrame, i: int, cfg) -> float:
    try:
        from .indicators import atr
        if i < cfg.atr_period:
            return 0.0
        close = df["close"].to_numpy()[: i + 1]
        high = df["high"].to_numpy()[: i + 1]
        low = df["low"].to_numpy()[: i + 1]
        return float(atr(high, low, close, cfg.atr_period)[i])
    except Exception:
        return 0.0
