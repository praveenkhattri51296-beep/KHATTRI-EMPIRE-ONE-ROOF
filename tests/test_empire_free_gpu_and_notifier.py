from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import empire_24x7_watchdog, empire_event_notifier, empire_free_gpu_bridge


class _FakeResp:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


class EmpireFreeGpuAndNotifierTests(unittest.TestCase):
    def test_free_gpu_bridge_fallback_and_remote_prep(self) -> None:
        live_status = empire_free_gpu_bridge.probe_status()
        self.assertTrue(live_status["ok"])
        self.assertGreaterEqual(live_status["cached_keyframes"]["ch2"], 43)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            draft_path = root / "draft.json"
            draft_path.write_text(
                json.dumps(
                    {
                        "topic_id": "t-01",
                        "shots": [{"shot_id": 1, "image_prompt": "gold studio"}],
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"FREE_GPU_ENDPOINT_URL": ""}, clear=False):
                res = empire_free_gpu_bridge.prepare_draft_keyframes(draft_path, channel="instagram", root=root)
            self.assertTrue(res["ok"])
            self.assertFalse(res["remote_gpu_online"])

            fake_png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="

            def fake_gpu(req, timeout=12):
                if req.full_url.endswith("/health"):
                    return _FakeResp({"ok": True})
                return _FakeResp({"image_base64": fake_png_b64})

            with patch.dict(os.environ, {"FREE_GPU_ENDPOINT_URL": "https://gpu.example.com"}, clear=False), \
                 patch("urllib.request.urlopen", side_effect=fake_gpu):
                res2 = empire_free_gpu_bridge.prepare_draft_keyframes(draft_path, channel="instagram", root=root)
            self.assertTrue(res2["remote_gpu_online"])
            self.assertEqual(res2["prepared"], 1)
            self.assertTrue((root / "instagram/production/keyframes/t-01/shot_1.png").is_file())

    def test_event_notifier_sanitizes_secrets_and_formats_dual_channels(self) -> None:
        res = empire_event_notifier.notify_event(
            lane="instagram",
            event="Auto Publish",
            summary="Uploaded cleanly without exposing ya29.secret_tok_123",
            status="OK",
            dry_run=True,
        )
        self.assertTrue(res["ok"])
        self.assertNotIn("ya29.secret_tok_123", res["telegram_preview"])
        self.assertIn("[REDACTED]", res["telegram_preview"])
        self.assertIn("INSTAGRAM", res["gmail_subject"])
        self.assertLessEqual(len(res["telegram_preview"].splitlines()), 2)
        res2 = empire_event_notifier.notify_event(
            lane="ch3",
            event="Auto Render",
            summary="96% L4 AUTO-PRO",
            status="OK",
            dry_run=True,
        )
        self.assertTrue(res2["ok"])
        self.assertIn("CH3", res2["telegram_preview"])

    def test_publisher_fyi_helpers_route_through_event_notifier(self) -> None:
        from scripts import ch3_youtube_publish, facebook_graph_publish, instagram_graph_publish

        with patch("scripts.empire_event_notifier.notify_event") as mocked:
            ch3_youtube_publish._send_telegram_fyi("uploaded test")
            instagram_graph_publish._send_telegram_fyi("reel test")
            facebook_graph_publish._send_telegram_fyi("fb test")
        self.assertEqual(mocked.call_count, 3)

    def test_watchdog_6h_heartbeat_triggers_notification(self) -> None:
        snap = empire_24x7_watchdog.collect_snapshot(skip_network=True)
        fp = snap["fingerprint"]
        recent = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        stale = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat()
        self.assertFalse(empire_24x7_watchdog.should_notify(snap, fp, force=False, last_heartbeat_utc=recent))
        self.assertTrue(empire_24x7_watchdog.should_notify(snap, fp, force=False, last_heartbeat_utc=stale))


if __name__ == "__main__":
    unittest.main()
