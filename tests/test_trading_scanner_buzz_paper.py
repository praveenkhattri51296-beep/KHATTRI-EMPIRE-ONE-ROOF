"""Tests for scripts/trading_scanner_buzz_paper.py (guide-derived paper trio).

Pins every numeric rule from Claude_AI_Trading_Team_Setup.pdf:
scanner3%/2x, buzz>=7 gate,1% risk cap, stop/take, fees, max10/day,
plus the pure/no-network/no-order safety contract.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import trading_scanner_buzz_paper as trio  # noqa: E402


def _snap(symbol, move, vol, avg, at="2026-12-07T00:00:00Z"):
    return {"symbol": symbol, "move_1h_pct": move, "volume": vol,
            "avg_volume_24h": avg, "scanned_at_utc": at}


class TestScanner(unittest.TestCase):
    def test_flags_when_both_conditions_met(self):
        out = trio.scan_coins([_snap("BTC", 3.5, 210, 100), _snap("ETH", 4.0, 150, 100)])
        self.assertEqual([f["symbol"] for f in out], ["BTC"])  # ETH vol1.5x <2x

    def test_move_only_is_not_enough(self):
        self.assertEqual(trio.scan_coins([_snap("X", 9.9, 100, 100)]), [])

    def test_volume_only_is_not_enough(self):
        self.assertEqual(trio.scan_coins([_snap("X", 1.0, 500, 100)]), [])

    def test_negative_big_move_flags_too(self):
        out = trio.scan_coins([_snap("DUMP", -5.2, 300, 100)])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["move_1h_pct"], -5.2)

    def test_bad_rows_skipped_not_flagged(self):
        # Bad market data (avg=0) is skipped; a missing symbol is a caller bug -> loud.
        out = trio.scan_coins([_snap("BAD", 9.0, 999, 0)])
        self.assertEqual(out, [])
        with self.assertRaises(ValueError):
            trio.scan_coins([{"symbol": "", "move_1h_pct": 9,
                              "volume": 9, "avg_volume_24h": 1}])

    def test_threshold_validation(self):
        with self.assertRaises(ValueError):
            trio.scan_coins([], move_pct=0)


class TestBuzz(unittest.TestCase):
    def test_top_trending_plus_headlines(self):
        score, reason = trio.buzz_score(trending_rank=0, headline_hits=2)
        self.assertEqual(score, 9)          # trend5 + headlines4
        self.assertIn("trending#0", reason)

    def test_no_signal_is_zero(self):
        score, reason = trio.buzz_score(None, 0)
        self.assertEqual(score, 0)
        self.assertEqual(reason, "no signal")

    def test_score_capped_at_ten(self):
        score, _ = trio.buzz_score(0, 5, x_mentions=99)
        self.assertEqual(score, 10)

    def test_negative_counts_raise(self):
        with self.assertRaises(ValueError):
            trio.buzz_score(None, -1)
        with self.assertRaises(ValueError):
            trio.buzz_score(-3, 0)


class TestPaperDecide(unittest.TestCase):
    def _buzz(self, score):
        return {"BTC": (score, "test signal")}

    def test_requires_flag_and_buzz7(self):
        flags = [_snap("BTC", 5.0, 300, 100)]
        decision = trio.paper_decide(flags, self._buzz(6), 1000.0, day_trade_count=0)
        self.assertEqual(decision["intents"], [])
        self.assertIn("buzz 6 < 7", decision["skipped"][0]["why"])

        decision = trio.paper_decide(flags, self._buzz(7), 1000.0, day_trade_count=0)
        self.assertEqual(len(decision["intents"]), 1)

    def test_risk_capped_at_one_percent(self):
        decision = trio.paper_decide([_snap("BTC", 5.0, 300, 100)],
                                     self._buzz(9), 1000.0, day_trade_count=0)
        intent = decision["intents"][0]
        self.assertLessEqual(intent["risk_amount"], 10.0)          #1% of1000
        self.assertLessEqual(intent["notional"], 1000.0)           # never exceed balance
        # notional = risk / stop_distance =10 /0.02 =500
        self.assertAlmostEqual(intent["notional"], 500.0, places=2)
        self.assertEqual(intent["stop_loss_pct"], trio.STOP_LOSS_PCT)
        self.assertEqual(intent["take_profit_pct"], trio.TAKE_PROFIT_PCT)

    def test_daily_cap_of_ten(self):
        flags = [_snap(f"C{i}", 5.0, 300, 100) for i in range(15)]
        buzz = {f"C{i}": (8, "hot") for i in range(15)}
        decision = trio.paper_decide(flags, buzz, 1000.0, day_trade_count=0)
        self.assertEqual(len(decision["intents"]), trio.MAX_TRADES_PER_DAY)
        self.assertTrue(decision["daily_limit_hit"])
        # Already9 done -> only one slot left.
        decision = trio.paper_decide(flags, buzz, 1000.0, day_trade_count=9)
        self.assertEqual(len(decision["intents"]), 1)

    def test_fee_modelled_per_side(self):
        decision = trio.paper_decide([_snap("BTC", 5.0, 300, 100)],
                                     self._buzz(9), 1000.0, day_trade_count=0)
        intent = decision["intents"][0]
        self.assertAlmostEqual(intent["fee_per_side"],
                               intent["notional"] * trio.DEFAULT_FEE_BPS / 10_000.0,
                               places=4)

    def test_paper_only_and_zero_live_orders(self):
        decision = trio.paper_decide([_snap("BTC", 5.0, 300, 100)],
                                     self._buzz(9), 1000.0, day_trade_count=0)
        self.assertIs(decision["paper_only"], True)
        self.assertEqual(decision["live_orders"], 0)
        self.assertEqual(decision["intents"][0]["live_orders"], 0)
        self.assertEqual(decision["intents"][0]["mode"], "PAPER_ONLY")

    def test_validation(self):
        with self.assertRaises(ValueError):
            trio.paper_decide([], {}, -1.0, day_trade_count=0)
        with self.assertRaises(ValueError):
            trio.paper_decide([], {}, 100.0, day_trade_count=-1)


class TestSettleAndReport(unittest.TestCase):
    def _intent(self):
        return {"symbol": "BTC", "side": "BUY", "notional": 500.0,
                "fee_per_side": 0.5}

    def test_settlement_includes_fees(self):
        s = trio.settle_trade(self._intent(), entry_price=100.0, exit_price=104.0)
        # gross =500 *4% =20; fees =1.0; net =19
        self.assertAlmostEqual(s["gross"], 20.0, places=4)
        self.assertAlmostEqual(s["fees"], 1.0, places=4)
        self.assertAlmostEqual(s["net"], 19.0, places=4)

    def test_honest_report_on_empty(self):
        r = trio.honest_report([])
        self.assertEqual(r["total_trades"], 0)
        self.assertIsNone(r["win_rate_pct"])

    def test_honest_report_losing_run_is_blunt(self):
        settles = [{"net": -5.0}, {"net": -2.0}, {"net": 1.0}]
        r = trio.honest_report(settles)
        self.assertEqual(r["total_trades"], 3)
        self.assertAlmostEqual(r["win_rate_pct"], 33.33, places=2)
        self.assertAlmostEqual(r["net_pnl"], -6.0, places=4)
        self.assertAlmostEqual(r["biggest_loss"], -5.0, places=4)
        self.assertIn("loses money", r["honest_verdict"])


class TestStaticSafety(unittest.TestCase):
    def test_module_is_network_free_and_order_free(self):
        src = Path(trio.__file__).read_text(encoding="utf-8")
        for banned in ("import socket", "import requests", "import urllib",
                       "http://", "https://", "api_key", "API_KEY",
                       "place_order", "submit_order", "withdraw"):
            self.assertNotIn(banned, src, f"banned pattern {banned!r} found")

    def test_guide_thresholds_pinned(self):
        self.assertEqual(trio.SCANNER_MOVE_PCT, 3.0)
        self.assertEqual(trio.SCANNER_VOLUME_MULT, 2.0)
        self.assertEqual(trio.BUZZ_BUY_THRESHOLD, 7)
        self.assertEqual(trio.MAX_RISK_PCT, 1.0)
        self.assertEqual(trio.MAX_TRADES_PER_DAY, 10)
        self.assertEqual(trio.FAKE_START_BALANCE, 1000.0)


if __name__ == "__main__":
    unittest.main()
