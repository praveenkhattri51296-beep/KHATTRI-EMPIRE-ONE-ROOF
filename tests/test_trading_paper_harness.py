import unittest

import scripts.trading_paper_harness as h


class TradingPaperHarnessTests(unittest.TestCase):
    def test_scenario_passes_and_is_paper_only(self):
        report = h.evaluate()
        self.assertTrue(report["ok"], report["failures"])
        self.assertFalse(report["live_enabled"])
        self.assertEqual(report["mode"], "PAPER_ONLY")

    def test_live_order_path_always_disabled(self):
        broker = h.PaperBroker()
        with self.assertRaises(h.LiveTradingDisabled):
            broker.place_live_order()

    def test_stop_loss_caps_loss(self):
        broker = h.PaperBroker()
        trade = broker.open_trade("X", 100.0, 1.0)
        broker.close_trade(trade, 50.0)
        self.assertEqual(trade["exit"], 99.0)
        self.assertAlmostEqual(trade["pnl"], -1.0)

    def test_cooldown_blocks_entries_after_two_losses(self):
        broker = h.PaperBroker()
        for _ in range(2):
            broker.close_trade(broker.open_trade("X", 100.0, 1.0), 95.0)
        self.assertEqual(broker.blocked_reason, "cooldown_after_losses")
        with self.assertRaises(PermissionError):
            broker.open_trade("Y", 10.0, 1.0)

    def test_win_resets_loss_streak(self):
        broker = h.PaperBroker()
        broker.close_trade(broker.open_trade("X", 100.0, 1.0), 95.0)
        broker.close_trade(broker.open_trade("X", 100.0, 1.0), 110.0)
        self.assertEqual(broker.consecutive_losses, 0)
        self.assertIsNone(broker.blocked_reason)

    def test_rejects_invalid_orders(self):
        broker = h.PaperBroker()
        with self.assertRaises(ValueError):
            broker.open_trade("X", 0.0, 1.0)
        with self.assertRaises(ValueError):
            broker.open_trade("X", 100.0, 1000.0)


if __name__ == "__main__":
    unittest.main()
