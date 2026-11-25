import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kit-source-v11.23" / "app" / "scripts"))
import telegram_status_notifier as tsn  # noqa: E402


class TestTelegramStatusNotifier(unittest.TestCase):
    def test_format_status_message_preserves_safety_fields(self):
        trading = {
            "feed_health": "LIVE",
            "active_regime": "CASH",
            "readiness_pct": 0,
            "live_orders": 0,
            "paper_simulation_state": "DISABLED",
            "readiness_stages": {
                "historical_oos_points": 0,
                "historical_oos_close_target": 1000,
                "forward_paper_points": 0,
                "forward_close_target": 50,
                "live_release": "DISABLED",
            },
        }
        updater = {"current_version": "11.42.0", "mode": "watch"}
        msg = tsn.format_status_message(trading, updater)
        self.assertIn("Feed: LIVE", msg)
        self.assertIn("live_orders=0", msg)
        self.assertIn("live_release=DISABLED", msg)
        self.assertIn("OOS: 0/1000", msg)

    def test_notify_once_skips_network_when_env_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            (rt / "trading-status.json").write_text(json.dumps({"feed_health": "LIVE"}), encoding="utf-8")
            ok, msg = tsn.notify_once(rt, env_path=rt / ".env")
            self.assertFalse(ok)
            self.assertIn("Feed: LIVE", msg)


if __name__ == "__main__":
    unittest.main()
