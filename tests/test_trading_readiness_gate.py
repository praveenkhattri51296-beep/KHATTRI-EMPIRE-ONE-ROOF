import tempfile
import unittest
from pathlib import Path

import scripts.trading_readiness_gate as g


class TradingReadinessGateTests(unittest.TestCase):
    def test_repo_score_is_capped_without_owner_receipt(self):
        report = g.evaluate()
        self.assertFalse(report["live_enabled"])
        self.assertEqual(report["state"], "PAPER_READY")
        self.assertLessEqual(report["score"], 100 - g.LIVE_WEIGHT)
        self.assertEqual(report["components"]["live_owner_receipt"]["score"], 0)

    def test_missing_files_score_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = g.evaluate(Path(tmp))
            self.assertEqual(report["score"], 0)

    def test_receipt_alone_is_not_enough_without_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "trading-owner-live-receipt.json").write_text("{}")
            report = g.evaluate(root)
            self.assertEqual(report["components"]["paper_harness"]["score"], 0)
            self.assertEqual(report["state"], "LIVE_CANDIDATE")


if __name__ == "__main__":
    unittest.main()
