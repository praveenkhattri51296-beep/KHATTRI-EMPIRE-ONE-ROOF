"""Signal logic. Pure function of OHLCV frame -> list of signals."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd

from .indicators import ema, rsi, atr


@dataclass
class Signal:
    ts: int           # unix seconds of the candle
    side: str          # "long" | "exit"
    price: float
    reason: str
    atr_stop: float    # ATR-based stop level for entries


def generate_signals(df: pd.DataFrame, cfg) -> list[Signal]:
    """df: columns open/high/low/close/volume, sorted by time asc."""
    close = df["close"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()

    ema_fast = ema(close, cfg.ema_fast)
    ema_slow = ema(close, cfg.ema_slow)
    rsi_v = rsi(close, cfg.rsi_period)
    atr_v = atr(high, low, close, cfg.atr_period)

    signals: list[Signal] = []
    for i in range(1, len(df)):
        ts = int(df["ts"].iloc[i].timestamp())
        # fast EMA crosses above slow EMA -> potential long entry
        crossed_up = ema_fast[i - 1] <= ema_slow[i - 1] and ema_fast[i] > ema_slow[i]
        if crossed_up and rsi_v[i] >= cfg.rsi_min and atr_v[i] > 0:
            stop = close[i] - cfg.atr_stop_mult * atr_v[i]
            signals.append(Signal(ts, "long", close[i],
                                  f"EMA{cfg.ema_fast}>EMA{cfg.ema_slow}, RSI {rsi_v[i]:.0f}", stop))
        # exit when fast crosses back down
        if ema_fast[i - 1] >= ema_slow[i - 1] and ema_fast[i] < ema_slow[i]:
            signals.append(Signal(ts, "exit", close[i], "EMA cross down", 0.0))
    return signals
