import unittest

import scripts.trading_strategy_paper as s


class TradingStrategyPaperTests(unittest.TestCase):
    def test_gate_rejects_short_or_bad_series(self):
        self.assertFalse(s.quality_gate([1, 2, 3])["ok"])
        self.assertFalse(s.quality_gate([1, 2, 3, 4, 5, 6, 7, -1])["ok"])
        self.assertFalse(s.quality_gate([1, 2, 3, 4, 5, 6, 7, "x"])["ok"])

    def test_signal_is_hold_when_flat(self):
        self.assertEqual(s.signal([10.0] * 10), "HOLD")

    def test_buy_on_upward_cross_and_sell_on_downward_cross(self):
        up = [10, 10, 10, 10, 10, 10, 9, 9, 11, 13]
        self.assertEqual(s.signal(up), "BUY")
        down = [10, 10, 10, 10, 10, 10, 11, 11, 9, 7]
        self.assertEqual(s.signal(down), "SELL")

    def test_run_paper_closes_every_trade_and_respects_stop(self):
        demo = [10, 10, 10, 10, 10, 11, 12, 13, 12, 11, 10, 9, 8, 9, 10, 11]
        report = s.run_paper(demo)
        self.assertTrue(report["ok"])
        for trade in report["trades"]:
            self.assertEqual(trade["status"], "closed")
            self.assertGreaterEqual(trade["exit"], trade["entry"] * 0.99 - 1e-9)

    def test_gate_failure_produces_no_trades(self):
        report = s.run_paper([1, 2, 3])
        self.assertFalse(report["ok"])
        self.assertEqual(report["trades"], [])


if __name__ == "__main__":
    unittest.main()
