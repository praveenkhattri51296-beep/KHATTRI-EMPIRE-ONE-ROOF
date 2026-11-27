import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_missing_native_or_hosted_evidence_does_not_gate_visibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            (rt / ".mirror-status.json").write_bytes(b'{"state":"v1_home_missing"}')
            (rt / "core-supervisor-status.json").write_bytes(b'{"supervisor_state":"holding"}')
            (rt / "auto-updater-status.json").write_text(json.dumps({"current_version": "11.42.0", "mode": "watch"}))
            before = {p: p.read_bytes() for p in rt.iterdir()}
            with (patch.dict(tsn.os.environ, {"TELEGRAM_BOT_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "fixture"}, clear=True),
                  patch.object(tsn, "send_telegram_message", return_value=True) as send):
                triggered, msg = tsn.notify_once(rt)
            self.assertTrue(triggered)
            self.assertIn("Updater: v11.42.0 (watch)", msg)
            send.assert_called_once_with("fixture", "fixture", msg)
            self.assertEqual({p: p.read_bytes() for p in rt.iterdir()}, before)

    def test_notify_once_skips_network_when_env_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            (rt / "trading-status.json").write_text(json.dumps({"feed_health": "LIVE"}), encoding="utf-8")
            ok, msg = tsn.notify_once(rt, env_path=rt / ".env")
            self.assertFalse(ok)
            self.assertIn("Feed: LIVE", msg)


if __name__ == "__main__":
    unittest.main()
