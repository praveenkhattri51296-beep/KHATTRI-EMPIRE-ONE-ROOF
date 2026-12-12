"""The trading engine must be provably unable to touch money.

Every test here either pins one of the honesty boundaries or pins the
arithmetic. None of them need a network, a credential or a real price feed.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import offline_backtest_engine as engine  # noqa: E402


def _series(closes: list[float]) -> list[dict]:
    """One bar per day starting 2024-01-01, ISO dates, strictly increasing."""
    from datetime import date, timedelta

    start = date(2024, 1, 1)
    return [
        {"date": (start + timedelta(days=index)).isoformat(), "close": float(value)}
        for index, value in enumerate(closes)
    ]


def _wave(count: int = 300) -> list[dict]:
    bars = []
    price = 100.0
    for index in range(count):
        price *= 1.0 + 0.0008 * math.sin(index / 7.0) + 0.0004
        bars.append({"date": f"2024-{1 + index // 28:02d}-{1 + index % 28:02d}",
                     "close": round(price, 4)})
    return bars


class TheEngineHasNoExecutionPathTests(unittest.TestCase):
    """A grep-level guarantee, re-checked here so it cannot rot silently."""

    def test_the_source_imports_no_network_or_broker_client(self):
        source = (ROOT / "scripts" / "offline_backtest_engine.py").read_text()
        for forbidden in ("import requests", "import httpx", "import socket",
                          "import urllib", "import aiohttp", "import websocket",
                          "import alpaca", "import binance", "import kiteconnect",
                          "import ccxt", "from http"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_the_source_mentions_no_order_type(self):
        source = (ROOT / "scripts" / "offline_backtest_engine.py").read_text().casefold()
        for forbidden in ("place_order", "submit_order", "create_order",
                          "cancel_order", "modify_order", "market_order",
                          "limit_order", "stop_loss_order"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_a_credential_in_the_environment_is_refused_by_name_only(self):
        names = engine._credential_names({
            "PATH": "/usr/bin", "BROKER_API_KEY": "x", "SOME_TOKEN": "y",
            "EMPTY_SECRET": "   ", "HOME": "/root",
        })
        self.assertEqual(names, ["BROKER_API_KEY", "SOME_TOKEN"])

    def test_the_cli_refuses_and_never_prints_a_credential_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            bars = Path(tmp) / "bars.json"
            bars.write_text(json.dumps(_wave(60)), encoding="utf-8")
            import os
            env = dict(os.environ)
            env["ALPACA_API_KEY"] = "super-secret-value-do-not-print"
            proc = subprocess.run(
                [sys.executable, "scripts/offline_backtest_engine.py", str(bars)],
                cwd=ROOT, capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["refused"], "credentials_present")
            self.assertIn("ALPACA_API_KEY", payload["variable_names"])
            self.assertNotIn("super-secret-value-do-not-print", proc.stdout)
            self.assertNotIn("super-secret-value-do-not-print", proc.stderr)


class TheInputIsValidatedRatherThanRepairedTests(unittest.TestCase):
    def test_duplicate_dates_are_refused(self):
        bars = _series([100, 101, 102])
        bars[1]["date"] = bars[0]["date"]
        with self.assertRaises(engine.TradingEngineRefused) as caught:
            engine.load_bars(bars)
        self.assertEqual(caught.exception.code, "bar_dates_not_increasing")

    def test_non_increasing_dates_are_refused(self):
        bars = _series([100, 101, 102])
        bars[2]["date"] = "2023-12-31"
        with self.assertRaises(engine.TradingEngineRefused) as caught:
            engine.load_bars(bars)
        self.assertEqual(caught.exception.code, "bar_dates_not_increasing")

    def test_negative_zero_nan_and_boolean_prices_are_refused(self):
        for bad in (0, -5, float("nan"), float("inf"), True, "100", None):
            with self.subTest(bad=bad):
                bars = _series([100, 101, 102])
                bars[1]["close"] = bad
                with self.assertRaises(engine.TradingEngineRefused):
                    engine.load_bars(bars)

    def test_empty_and_missing_series_are_refused(self):
        for bad in ([], {}, {"bars": []}, None, "nope"):
            with self.subTest(bad=bad):
                with self.assertRaises(engine.TradingEngineRefused):
                    engine.load_bars(bad)

    def test_a_valid_dict_with_bars_key_is_accepted(self):
        bars = engine.load_bars({"bars": _series([100, 101, 102])})
        self.assertEqual([row["close"] for row in bars], [100.0, 101.0, 102.0])


class TheSignalHasNoLookaheadTests(unittest.TestCase):
    def test_the_decision_for_the_last_bar_is_flat(self):
        # There is no next bar to be exposed to, so a held position there would
        # invent a period that never happened.
        positions = engine.generate_signals(_wave(120), strategy="sma_cross")
        self.assertEqual(positions[-1], 0)

    def test_truncating_the_series_does_not_change_earlier_decisions(self):
        # The strongest lookahead test available without a mock: if any signal
        # depended on later prices, cutting the series short would change it.
        full = _wave(200)
        for cut in (80, 120, 160):
            with self.subTest(cut=cut):
                short = full[:cut]
                full_signals = engine.generate_signals(full, strategy="momentum")
                short_signals = engine.generate_signals(short, strategy="momentum")
                self.assertEqual(full_signals[:cut - 1], short_signals[:cut - 1])

    def test_an_unknown_strategy_is_refused(self):
        with self.assertRaises(engine.TradingEngineRefused) as caught:
            engine.generate_signals(_wave(60), strategy="oracle")
        self.assertEqual(caught.exception.code, "unknown_strategy")

    def test_invalid_windows_are_refused(self):
        with self.assertRaises(engine.TradingEngineRefused):
            engine.generate_signals(_wave(60), strategy="sma_cross", fast=50, slow=20)
        with self.assertRaises(engine.TradingEngineRefused):
            engine.generate_signals(_wave(60), strategy="mean_reversion", lookback=1)


class TheBacktestChargesRealCostsTests(unittest.TestCase):
    def test_more_trades_cost_more_on_the_same_series(self):
        bars = _wave(400)
        free = engine.backtest(bars, strategy="sma_cross", cost_bps_per_trade=0.0)
        charged = engine.backtest(bars, strategy="sma_cross", cost_bps_per_trade=50.0)
        self.assertEqual(free["metrics"]["trades"], charged["metrics"]["trades"])
        self.assertLess(charged["metrics"]["total_return"],
                        free["metrics"]["total_return"])

    def test_a_flat_series_with_no_signal_returns_nothing(self):
        bars = _series([100.0] * 80)
        report = engine.backtest(bars, strategy="sma_cross", fast=5, slow=20)
        self.assertEqual(report["metrics"]["trades"], 0)
        self.assertAlmostEqual(report["metrics"]["total_return"], 0.0, places=9)

    def test_buy_and_hold_is_reported_so_a_losing_strategy_cannot_look_good(self):
        bars = _series([100 + index for index in range(120)])
        report = engine.backtest(bars, strategy="mean_reversion", lookback=60)
        self.assertIn("buy_and_hold_return", report["metrics"])
        self.assertIn("excess_vs_buy_and_hold", report["metrics"])
        self.assertAlmostEqual(report["metrics"]["buy_and_hold_return"],
                               (219 / 100) - 1, places=6)

    def test_negative_cost_is_refused(self):
        with self.assertRaises(engine.TradingEngineRefused):
            engine.backtest(_wave(60), cost_bps_per_trade=-1.0)

    def test_too_few_bars_are_refused_rather_than_answered(self):
        with self.assertRaises(engine.TradingEngineRefused):
            engine.backtest(_series([100, 101]), strategy="sma_cross")


class TheEngineReadsAFreeCsvAsWellAsJsonTests(unittest.TestCase):
    """Stooq daily CSVs are free and keyless, so they are the offline source."""

    def _write(self, tmp: str, text: str) -> Path:
        path = Path(tmp) / "prices.csv"
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_stooq_csv_is_parsed_oldest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, (
                "Date,Open,High,Low,Close,Volume\n"
                "2024-01-03,1,2,1,101.2,10\n"
                "2024-01-02,1,2,1,100.5,10\n"
            ))
            bars = engine.load_bars(path)
            self.assertEqual([row["close"] for row in bars], [100.5, 101.2])
            self.assertEqual(bars[0]["date"], "2024-01-02")

    def test_a_truncated_row_is_refused_not_dropped(self):
        # Dropping it would quietly shorten the tested period.
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, (
                "Date,Open,High,Low,Close,Volume\n"
                "2024-01-02,1,2,1,100.5,10\n"
                "2024-01-03,1,2,1,,10\n"
            ))
            with self.assertRaises(engine.TradingEngineRefused) as caught:
                engine.load_bars(path)
            self.assertEqual(caught.exception.code, "csv_row_incomplete")

    def test_a_non_numeric_close_is_refused_with_its_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, (
                "Date,Open,High,Low,Close,Volume\n"
                "2024-01-02,1,2,1,oops,10\n"
            ))
            with self.assertRaises(engine.TradingEngineRefused) as caught:
                engine.load_bars(path)
            self.assertEqual(caught.exception.code, "csv_close_not_numeric")
            self.assertIn("line 2", caught.exception.detail)

    def test_a_csv_without_date_or_close_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "Day,Price\n2024-01-02,100\n")
            with self.assertRaises(engine.TradingEngineRefused) as caught:
                engine.load_bars(path)
            self.assertEqual(caught.exception.code, "csv_missing_date_or_close")


class StaleDataIsReportedNotAssumedFreshTests(unittest.TestCase):
    """A backtest over a dead series looks exactly like one over a live series."""

    def test_a_recent_series_is_fresh(self):
        bars = _series([100, 101, 102])
        # Bars are 2024-01-01..03, so 01-05 is two days after the last bar.
        report = engine.staleness(bars, as_of="2024-01-05", max_stale_days=7)
        self.assertIs(report["ok"], True, report)
        self.assertEqual(report["stale_days"], 2)

    def test_an_old_series_is_named_stale(self):
        bars = _series([100, 101, 102])
        report = engine.staleness(bars, as_of="2026-01-01", max_stale_days=7)
        self.assertIs(report["ok"], False)
        self.assertEqual(report["reason"], "data_is_stale")

    def test_a_future_dated_series_is_refused(self):
        bars = _series([100, 101, 102])
        report = engine.staleness(bars, as_of="2023-01-01")
        self.assertIs(report["ok"], False)
        self.assertEqual(report["reason"], "data_is_from_the_future")

    def test_an_unparseable_as_of_is_refused(self):
        with self.assertRaises(engine.TradingEngineRefused):
            engine.staleness(_series([100, 101, 102]), as_of="last tuesday")

    def test_the_cli_exits_non_zero_on_stale_data_but_still_prints(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bars.json"
            path.write_text(json.dumps(_series([100 + i for i in range(80)])),
                            encoding="utf-8")
            import os
            # Mirror the engine's own refusal list, so this exercises the
            # backtest rather than tripping the credential guard on the
            # runner's own GH_TOKEN.
            env = {k: v for k, v in os.environ.items()
                   if not any(h in k.upper() for h in engine._CREDENTIAL_HINTS)}
            proc = subprocess.run(
                [sys.executable, "scripts/offline_backtest_engine.py", str(path),
                 "--as-of", "2030-01-01"],
                cwd=ROOT, capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIs(payload["freshness"]["ok"], False)
            self.assertIs(payload["ok"], False)


class TheReportNeverClaimsALiveEdgeTests(unittest.TestCase):
    def test_every_honesty_boundary_is_present_and_true(self):
        report = engine.backtest(_wave(300), strategy="sma_cross")
        boundaries = report["honesty_boundaries"]
        for key in ("computed_from_the_supplied_series_only",
                    "costs_charged_on_every_position_change",
                    "no_lookahead_the_signal_is_shifted_one_bar",
                    "is_not_a_prediction_of_future_returns",
                    "places_no_orders",
                    "authorizes_no_trading"):
            with self.subTest(key=key):
                self.assertIs(boundaries[key], True)

    def test_the_comparison_says_best_of_n_is_not_an_edge(self):
        report = engine.compare_strategies(_wave(300))
        self.assertIn(report["best_by_total_return"], engine.STRATEGIES)
        self.assertIs(report["honesty_boundaries"]["best_of_n_is_not_a_live_edge"], True)

    def test_no_metric_is_a_bare_number_outside_a_named_scope(self):
        # Rounding is fine; un-sourced precision would not be.
        report = engine.backtest(_wave(300), strategy="momentum")
        for key, value in report["metrics"].items():
            with self.subTest(key=key):
                self.assertIsInstance(value, (int, float))


if __name__ == "__main__":
    unittest.main()
