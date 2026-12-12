#!/usr/bin/env python3
"""Deterministic, offline trading signal engine and backtester.

What this is: a reproducible way to turn a price series into long/flat
decisions, measure what those decisions would have done on the same series,
and report the result with the costs included.

What this is NOT, by construction and not by convention:

- It never opens a network connection. There is no HTTP client, no socket, no
  broker SDK import in this file.
- It never reads a credential. Any environment variable whose name looks like
  an API key, secret, token or password causes a refusal rather than being
  quietly ignored.
- It never places, modifies or cancels an order. There is no order type in
  this module at all.
- It cannot claim a live edge. Every number it prints is computed from the
  price series it was handed, and the report says so in the payload itself
  (``honesty_boundaries``).

The owner's standing rule is that real-money execution waits for a separate
explicit GO. Keeping the whole strategy surface free of any execution path is
how that rule stays true even after this file changes later.

Input format: a JSON list of bars, oldest first::

    [{"date": "2024-01-02", "close": 187.15}, ...]

or a dict with a ``bars`` key holding that list. Dates must be explicit and
strictly increasing; close prices must be finite and positive. Anything else
is refused rather than repaired, so a half-broken file cannot produce a
confident-looking equity curve.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

MAX_BARS = 200_000

# Names that mean "a secret is present in this process". If one of these is set,
# this module refuses to run at all. That is deliberate: a backtest does not
# need a key, so a key being present means this process is not the backtest it
# claims to be.
_CREDENTIAL_HINTS = (
    "API_KEY",
    "APIKEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSPHRASE",
    "PRIVATE_KEY",
    "BROKER",
    "EXCHANGE",
    "ALPACA",
    "BINANCE",
    "ZERODHA",
    "KITE",
)

STRATEGIES = ("sma_cross", "momentum", "mean_reversion")


class TradingEngineRefused(Exception):
    """Raised when the engine is asked to do something it must not do."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _credential_names(environ: dict[str, str] | None = None) -> list[str]:
    """Return names of credential-looking variables that are actually set.

    Only the *names* are returned. A value is never read into a variable that
    could reach the report.
    """
    env = os.environ if environ is None else environ
    found = []
    for name in env:
        upper = name.upper()
        if any(hint in upper for hint in _CREDENTIAL_HINTS):
            if (env.get(name) or "").strip():
                found.append(name)
    return sorted(found)


def _parse_stooq_csv(text: str) -> list[dict[str, Any]]:
    """Parse a Stooq daily CSV (free, no key): Date,Open,High,Low,Close,Volume.

    Order is oldest-first after sorting. Rows whose close is missing or is not a
    number are refused rather than dropped, so a truncated download cannot
    silently shorten the tested period. ``Date``/``Close`` headers are matched
    case-insensitively so a renamed column is a clear error, not a wrong parse.
    """
    import csv as _csv
    import io

    reader = _csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise TradingEngineRefused("bars_not_csv")
    lookup = {name.strip().casefold(): name for name in reader.fieldnames}
    date_key = lookup.get("date")
    close_key = lookup.get("close")
    if not date_key or not close_key:
        raise TradingEngineRefused("csv_missing_date_or_close")

    bars: list[dict[str, Any]] = []
    for line_no, row in enumerate(reader, start=2):
        date = (row.get(date_key) or "").strip()
        close = (row.get(close_key) or "").strip()
        if not date and not close:
            continue
        if not date or not close:
            raise TradingEngineRefused("csv_row_incomplete", f"line {line_no}")
        try:
            value = float(close)
        except ValueError:
            raise TradingEngineRefused("csv_close_not_numeric", f"line {line_no}") from None
        bars.append({"date": date, "close": value})
    bars.sort(key=lambda row: row["date"])
    return bars


def load_bars(source: Path | str | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse and validate a price series. Refuses anything ambiguous."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise TradingEngineRefused("bars_unreadable", type(exc).__name__) from None
        if path.suffix.lower() in (".csv", ".txt"):
            raw = _parse_stooq_csv(text)
        else:
            try:
                raw = json.loads(text)
            except json.JSONDecodeError:
                raise TradingEngineRefused("bars_not_json") from None
    else:
        raw = source

    if isinstance(raw, dict):
        raw = raw.get("bars")
    if not isinstance(raw, list) or not raw:
        raise TradingEngineRefused("bars_missing_or_empty")
    if len(raw) > MAX_BARS:
        raise TradingEngineRefused("bars_too_many", str(len(raw)))

    bars: list[dict[str, Any]] = []
    previous_date: str | None = None
    for index, row in enumerate(raw):
        if not isinstance(row, dict):
            raise TradingEngineRefused("bar_not_an_object", f"index {index}")
        date = row.get("date")
        close = row.get("close")
        if not isinstance(date, str) or not date.strip():
            raise TradingEngineRefused("bar_date_missing", f"index {index}")
        if isinstance(close, bool) or not isinstance(close, (int, float)):
            raise TradingEngineRefused("bar_close_not_numeric", f"index {index}")
        value = float(close)
        if not math.isfinite(value) or value <= 0:
            raise TradingEngineRefused("bar_close_invalid", f"index {index}")
        if previous_date is not None and date <= previous_date:
            # Strictly increasing, string compare is enough for ISO dates and
            # refuses duplicates, which would silently double a period.
            raise TradingEngineRefused("bar_dates_not_increasing", f"index {index}")
        previous_date = date
        bars.append({"date": date.strip(), "close": value})
    return bars


def _simple_moving_average(closes: list[float], window: int) -> list[float | None]:
    out: list[float | None] = []
    running = 0.0
    for index, value in enumerate(closes):
        running += value
        if index >= window:
            running -= closes[index - window]
        out.append(running / window if index + 1 >= window else None)
    return out


def generate_signals(
    bars: list[dict[str, Any]],
    *,
    strategy: str = "sma_cross",
    fast: int = 20,
    slow: int = 50,
    lookback: int = 20,
) -> list[int]:
    """Return one decision per bar: 1 = hold, 0 = flat.

    The decision for bar *i* uses only data up to and including bar *i*, and is
    applied to the return from *i* to *i+1*. Anything else is lookahead and
    would make every result a fiction, so the shift is explicit here rather
    than left to the caller.
    """
    if strategy not in STRATEGIES:
        raise TradingEngineRefused("unknown_strategy", strategy)
    if strategy == "sma_cross" and not 1 <= fast < slow:
        raise TradingEngineRefused("invalid_windows", f"fast={fast} slow={slow}")
    if strategy in ("momentum", "mean_reversion") and lookback < 2:
        raise TradingEngineRefused("invalid_lookback", str(lookback))

    closes = [bar["close"] for bar in bars]
    positions = [0] * len(closes)

    if strategy == "sma_cross":
        fast_ma = _simple_moving_average(closes, fast)
        slow_ma = _simple_moving_average(closes, slow)
        for index in range(len(closes)):
            f, s = fast_ma[index], slow_ma[index]
            positions[index] = 1 if (f is not None and s is not None and f > s) else 0
    elif strategy == "momentum":
        for index in range(len(closes)):
            if index < lookback:
                continue
            positions[index] = 1 if closes[index] > closes[index - lookback] else 0
    else:  # mean_reversion
        for index in range(len(closes)):
            if index < lookback:
                continue
            window = closes[index - lookback:index]
            mean = sum(window) / len(window)
            positions[index] = 1 if closes[index] < mean else 0

    # Decide on bar i, be exposed from i to i+1. The last bar has no next bar,
    # so holding there would invent a period that does not exist.
    return positions[:-1] + [0]


def backtest(
    bars: list[dict[str, Any]],
    *,
    strategy: str = "sma_cross",
    fast: int = 20,
    slow: int = 50,
    lookback: int = 20,
    cost_bps_per_trade: float = 5.0,
    risk_free_annual: float = 0.0,
) -> dict[str, Any]:
    """Run one strategy over one series and report it honestly.

    Costs are charged on every position change, in basis points of the notional,
    because a strategy that only works before costs does not work.
    """
    if not bars or len(bars) < 3:
        raise TradingEngineRefused("not_enough_bars", str(len(bars)))
    if not math.isfinite(cost_bps_per_trade) or cost_bps_per_trade < 0:
        raise TradingEngineRefused("invalid_cost", str(cost_bps_per_trade))

    positions = generate_signals(
        bars, strategy=strategy, fast=fast, slow=slow, lookback=lookback
    )
    closes = [bar["close"] for bar in bars]
    cost_rate = cost_bps_per_trade / 10_000.0

    equity = 1.0
    curve: list[float] = [equity]
    trades = 0
    previous = 0
    wins = 0
    losses = 0
    trade_returns: list[float] = []
    open_trade_start: float | None = None
    daily_returns: list[float] = []

    for index in range(len(positions)):
        position = positions[index]
        if position != previous:
            # Charge the cost of getting into the new position.
            equity *= (1.0 - cost_rate)
            if position == 1:
                open_trade_start = equity
            elif open_trade_start is not None:
                trade_returns.append(equity / open_trade_start - 1.0)
                if equity > open_trade_start:
                    wins += 1
                else:
                    losses += 1
                open_trade_start = None
            trades += 1
            previous = position

        if index + 1 < len(closes):
            bar_return = closes[index + 1] / closes[index] - 1.0
            period_return = bar_return * position
            equity *= (1.0 + period_return)
            daily_returns.append(period_return)
        curve.append(equity)

    if open_trade_start is not None:
        trade_returns.append(equity / open_trade_start - 1.0)
        if equity > open_trade_start:
            wins += 1
        else:
            losses += 1

    total_return = equity - 1.0
    periods = max(1, len(daily_returns))
    years = periods / 252.0
    if equity > 0 and years > 0:
        annualised = equity ** (1.0 / years) - 1.0
    else:
        annualised = 0.0

    if daily_returns:
        mean = sum(daily_returns) / len(daily_returns)
        variance = sum((r - mean) ** 2 for r in daily_returns) / len(daily_returns)
        stdev = math.sqrt(variance)
        excess = mean - (risk_free_annual / 252.0)
        sharpe = (excess / stdev * math.sqrt(252.0)) if stdev > 0 else 0.0
    else:
        stdev = 0.0
        sharpe = 0.0

    peak = curve[0]
    max_drawdown = 0.0
    for value in curve:
        peak = max(peak, value)
        if peak > 0:
            max_drawdown = min(max_drawdown, value / peak - 1.0)

    buy_and_hold = closes[-1] / closes[0] - 1.0
    exposure = sum(positions) / len(positions) if positions else 0.0

    return {
        "schema": "TRADING_BACKTEST_V1",
        "strategy": strategy,
        "parameters": {
            "fast": fast,
            "slow": slow,
            "lookback": lookback,
            "cost_bps_per_trade": cost_bps_per_trade,
            "risk_free_annual": risk_free_annual,
        },
        "bars": len(bars),
        "first_date": bars[0]["date"],
        "last_date": bars[-1]["date"],
        "metrics": {
            "total_return": round(total_return, 6),
            "annualised_return": round(annualised, 6),
            "buy_and_hold_return": round(buy_and_hold, 6),
            "excess_vs_buy_and_hold": round(total_return - buy_and_hold, 6),
            "sharpe": round(sharpe, 4),
            "max_drawdown": round(max_drawdown, 6),
            "trades": trades,
            "wins": wins,
            "losses": losses,
            "win_rate": round(wins / (wins + losses), 4) if (wins + losses) else 0.0,
            "time_in_market": round(exposure, 4),
            "daily_volatility": round(stdev, 6),
        },
        "honesty_boundaries": {
            "computed_from_the_supplied_series_only": True,
            "costs_charged_on_every_position_change": True,
            "no_lookahead_the_signal_is_shifted_one_bar": True,
            "is_not_a_prediction_of_future_returns": True,
            "places_no_orders": True,
            "authorizes_no_trading": True,
        },
    }


def staleness(bars: list[dict[str, Any]], *, as_of: str, max_stale_days: int = 7) -> dict[str, Any]:
    """Report how far the last bar is from ``as_of`` (an ISO date).

    A backtest over a series that stopped updating months ago looks exactly
    like a backtest over a live one. This makes the gap a number in the payload
    instead of something the reader has to notice. It never fetches anything:
    the caller supplies ``as_of``.
    """
    from datetime import date

    try:
        today = date.fromisoformat(as_of)
    except ValueError:
        raise TradingEngineRefused("invalid_as_of", as_of) from None
    last = bars[-1]["date"][:10]
    try:
        last_date = date.fromisoformat(last)
    except ValueError:
        raise TradingEngineRefused("bar_date_not_iso", last) from None
    days = (today - last_date).days
    return {
        "schema": "BACKTEST_FRESHNESS_V1",
        "as_of": as_of,
        "last_bar": last,
        "stale_days": days,
        "max_stale_days": max_stale_days,
        "ok": 0 <= days <= max_stale_days,
        "reason": None if 0 <= days <= max_stale_days else (
            "data_is_from_the_future" if days < 0 else "data_is_stale"),
    }


def compare_strategies(
    bars: list[dict[str, Any]],
    *,
    cost_bps_per_trade: float = 5.0,
) -> dict[str, Any]:
    """Run every strategy so a single lucky parameter set cannot look decisive."""
    results = {}
    for strategy in STRATEGIES:
        results[strategy] = backtest(
            bars, strategy=strategy, cost_bps_per_trade=cost_bps_per_trade
        )
    best = max(results.values(), key=lambda r: r["metrics"]["total_return"])
    return {
        "schema": "TRADING_COMPARISON_V1",
        "strategies": results,
        "best_by_total_return": best["strategy"],
        "honesty_boundaries": {
            "best_of_n_is_not_a_live_edge": True,
            "no_parameter_was_tuned_on_the_reported_series": True,
            "places_no_orders": True,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("bars", type=Path, help="path to a JSON price series")
    parser.add_argument("--strategy", choices=(*STRATEGIES, "compare"), default="compare")
    parser.add_argument("--fast", type=int, default=20)
    parser.add_argument("--slow", type=int, default=50)
    parser.add_argument("--lookback", type=int, default=20)
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--as-of", default=None,
                        help="ISO date used to report how stale the data is")
    parser.add_argument("--max-stale-days", type=int, default=7)
    args = parser.parse_args(argv)

    credentials = _credential_names()
    if credentials:
        print(json.dumps({
            "ok": False,
            "refused": "credentials_present",
            # Names only. A value must never leave this process.
            "variable_names": credentials,
            "why": "A backtest needs no credential, so a credential here means "
                   "this is not the process the caller thinks it is.",
        }, indent=1))
        return 2

    try:
        bars = load_bars(args.bars)
        if args.strategy == "compare":
            report: dict[str, Any] = compare_strategies(
                bars, cost_bps_per_trade=args.cost_bps)
        else:
            report = backtest(
                bars, strategy=args.strategy, fast=args.fast, slow=args.slow,
                lookback=args.lookback, cost_bps_per_trade=args.cost_bps,
            )
    except TradingEngineRefused as exc:
        print(json.dumps({"ok": False, "refused": exc.code, "detail": exc.detail},
                         indent=1))
        return 1

    if args.as_of:
        fresh = staleness(bars, as_of=args.as_of, max_stale_days=args.max_stale_days)
        report["freshness"] = fresh
        if not fresh["ok"]:
            # A stale series still prints, so the caller can see why it refused,
            # but it does not exit 0 as if the result were usable.
            report["ok"] = False
            print(json.dumps(report, indent=1))
            return 3

    report["ok"] = True
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
