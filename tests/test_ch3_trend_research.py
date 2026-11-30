import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_trend_research as research  # noqa: E402


class TestCh3TrendResearch(unittest.TestCase):
    def test_no_signal_feed_reports_honest_zero_not_a_fake_recommendation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = research.research(root)
            self.assertEqual(result["signals_available"], 0)
            self.assertIsNone(result["recommendation"])
            self.assertIn("cannot browse", result["honesty_caveat"])

    def test_malformed_signal_entries_are_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-trend-signals.json").write_text(json.dumps({
                "signals": [
                    {"topic": "x", "format": "short", "recency_days": 1, "engagement_score": 50, "source": "manual"},
                    {"topic": "missing fields"},
                    {"topic": "bad score", "format": "short", "recency_days": 1, "engagement_score": 500, "source": "manual"},
                ]
            }))
            result = research.research(root)
            self.assertEqual(result["signals_available"], 1)

    def test_more_recent_signal_ranks_above_older_equal_engagement(self):
        recent = {"topic": "a", "format": "short", "recency_days": 1, "engagement_score": 80, "source": "x"}
        old = {"topic": "b", "format": "short", "recency_days": 25, "engagement_score": 80, "source": "x"}
        ranked = research.rank_signals([old, recent])
        self.assertEqual(ranked[0]["topic"], "a")
        self.assertGreater(ranked[0]["composite_score"], ranked[1]["composite_score"])

    def test_signal_older_than_window_contributes_zero_weight(self):
        ranked = research.rank_signals([
            {"topic": "x", "format": "short", "recency_days": 60, "engagement_score": 90, "source": "x"},
        ])
        self.assertEqual(ranked[0]["composite_score"], 0)

    def test_research_with_real_signals_returns_top_recommendation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-trend-signals.json").write_text(json.dumps({
                "signals": [
                    {"topic": "low", "format": "short", "recency_days": 10, "engagement_score": 20, "source": "x"},
                    {"topic": "high", "format": "short", "recency_days": 1, "engagement_score": 90, "source": "x"},
                ]
            }))
            result = research.research(root)
            self.assertEqual(result["signals_available"], 2)
            self.assertEqual(result["recommendation"]["topic"], "high")


if __name__ == "__main__":
    unittest.main()
