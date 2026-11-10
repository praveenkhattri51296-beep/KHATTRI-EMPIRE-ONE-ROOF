"""Offline tests — synthetic data, no network. Run: python3 -m pytest tests/ -q"""
import numpy as np
import pandas as pd
import pytest

from money.config import Config
from money.indicators import ema, rsi, atr
from money.strategy import generate_signals
from money.backtest import run_backtest


def synth_df(n=400, trend=1.0, seed=7, swing=0.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    drift = np.cumsum(rng.normal(trend * 0.0008, 0.004, n))
    if swing > 0:  # add cyclic swings -> more EMA crosses -> more trades
        cycle = swing * np.sin(np.linspace(0, 20 * np.pi, n))
    else:
        cycle = 0.0
    close = 30000 * np.exp(drift + cycle)
    open_ = close * (1 + rng.normal(0, 0.001, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.002, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.002, n)))
    ts = pd.date_range("2024-01-01", periods=n, freq="h")
    return pd.DataFrame({"ts": ts, "open": open_, "high": high,
                         "low": low, "close": close, "volume": 1.0})


def test_indicator_shapes():
    df = synth_df()
    close = df["close"].to_numpy()
    assert len(ema(close, 9)) == len(close)
    assert len(rsi(close, 14)) == len(close)
    assert len(atr(df["high"].to_numpy(), df["low"].to_numpy(), close, 14)) == len(close)


def test_rsi_bounds():
    close = np.array([100, 101, 99, 102, 101, 103, 102, 104.0])
    r = rsi(close, 3)
    assert 0 <= r.min() and r.max() <= 100


def test_strategy_emits_signals_on_trend():
    cfg = Config()
    up = synth_df(600, trend=1.0, seed=1)
    signals = generate_signals(up, cfg)
    assert any(s.side == "long" for s in signals)
    down = synth_df(600, trend=-1.0, seed=2)
    assert not any(s.side == "long" for s in generate_signals(down, cfg))


def test_backtest_runs_and_computes_metrics():
    cfg = Config(paper_equity=1000.0)
    df = synth_df(800, trend=0.4, seed=3, swing=0.12)  # swings -> many crosses
    res = run_backtest(df, cfg)
    assert res.trades >= 5
    assert 0 <= res.max_drawdown_pct <= 100
    assert res.start_equity == 1000.0
    assert abs(res.final_equity - 1000) < 5000  # sanity: no explosion


def test_risk_manager_1_percent():
    from money.risk import RiskManager
    cfg = Config(paper_equity=1000.0, risk_per_trade_pct=1.0)
    rm = RiskManager(cfg)
    size = rm.position_size(price=30000, atr_stop=29700)  # 1% risk = 10 USDT
    assert abs(size * 300 - 10) < 1.0
    rm.on_trade_result(-60)  # -6% daily
    assert rm.can_trade() is False  # circuit breaker trips
