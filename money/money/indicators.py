"""Pure-numpy indicators — no external TA library, fully offline-testable."""
from __future__ import annotations

import numpy as np


def ema(close: np.ndarray, period: int) -> np.ndarray:
    alpha = 2.0 / (period + 1)
    out = np.empty_like(close)
    prev = close[0]
    for i in range(len(close)):
        prev = close[i] if i < period and i == 0 else alpha * close[i] + (1 - alpha) * prev
        out[i] = prev
    # proper seeding: SMA of first `period` then EMA
    if len(close) >= period:
        prev = close[:period].mean()
        out[:period] = prev
        for i in range(period, len(close)):
            prev = alpha * close[i] + (1 - alpha) * prev
            out[i] = prev
    return out


def rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    out = np.full_like(close, 50.0)
    if len(close) < period + 1:
        return out
    delta = np.diff(close)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    avg_gain = gain[:period].mean()
    avg_loss = loss[:period].mean()
    out[period] = 100.0 - 100.0 / (1 + avg_gain / (avg_loss or 1e-9))
    for i in range(period, len(delta)):
        avg_gain = (avg_gain * (period - 1) + gain[i]) / period
        avg_loss = (avg_loss * (period - 1) + loss[i]) / period
        rs = avg_gain / (avg_loss or 1e-9)
        out[i + 1] = 100.0 - 100.0 / (1 + rs)
    return out


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    out = np.zeros_like(close)
    if len(close) < period + 1:
        return out
    prev_close = close[0]
    trs = []
    for i in range(1, len(close)):
        tr = max(high[i] - low[i], abs(high[i] - prev_close), abs(low[i] - prev_close))
        trs.append(tr)
        prev_close = close[i]
    trs = np.array(trs)
    out[period] = trs[:period].mean()
    for i in range(period, len(trs)):
        out[i + 1] = (out[i] * (period - 1) + trs[i]) / period
    return out
