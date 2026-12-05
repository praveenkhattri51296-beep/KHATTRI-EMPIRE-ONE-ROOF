from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import empire_analytics_sync as analytics_sync


class EmpireAnalyticsSyncTests(unittest.TestCase):
    def test_offline_sync_succeeds_without_fabricating_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res = analytics_sync.sync_analytics(root, skip_network=True, write_runtime=False, write_summary=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "OFFLINE_CACHED")
            self.assertEqual(res["tracked_videos"], 0)
            self.assertTrue(res["honesty_boundaries"]["read_only"])
            self.assertFalse(res["honesty_boundaries"]["exposes_secrets"])
            self.assertFalse(res["honesty_boundaries"]["auto_unlist_live_youtube"])
            self.assertTrue((root / "state" / "empire-analytics-summary.json").is_file())

    def test_live_youtube_lane_collects_and_never_triggers_false_unlist_without_ctr(self) -> None:
        creds = json.dumps({"installed": {"client_id": "cid-1", "client_secret": "csec-1"}})
        tok = json.dumps({"refresh_token": "rtok-1"})

        def fake_get(endpoint: str, params: dict, access_token: str, *, timeout: float = 15.0):
            if endpoint == "channels":
                return 200, {
                    "items": [
                        {
                            "statistics": {"viewCount": "1234", "subscriberCount": "45"},
                            "contentDetails": {"relatedPlaylists": {"uploads": "UU123"}},
                        }
                    ]
                }
            if endpoint == "playlistItems":
                return 200, {"items": [{"contentDetails": {"videoId": "vid-1"}}]}
            if endpoint == "videos":
                return 200, {
                    "items": [
                        {
                            "id": "vid-1",
                            "snippet": {"title": "Test Video", "publishedAt": "2026-12-01T00:00:00Z"},
                            "statistics": {"viewCount": "250", "likeCount": "15", "commentCount": "3"},
                            "status": {"privacyStatus": "public"},
                        }
                    ]
                }
            return 404, None

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.dict(
                os.environ,
                {
                    "CH3_YT_CREDENTIALS": creds,
                    "CH3_YT_TOKENS_MAIN": tok,
                    "YT_CREDENTIALS": "",
                    "YT_TOKENS_MAIN": "",
                    "CH1_YT_CREDENTIALS": "",
                    "CH1_YT_TOKENS_MAIN": "",
                    "CH2_YT_CREDENTIALS": "",
                    "CH2_YT_TOKENS_MAIN": "",
                    "IG_GRAPH_ACCESS_TOKEN": "",
                    "IG_BUSINESS_ACCOUNT_ID": "",
                },
                clear=False,
            ), mock.patch(
                "scripts.empire_analytics_sync._refresh_access_token",
                return_value="ya29.fake",
            ), mock.patch(
                "scripts.empire_analytics_sync._yt_get_json",
                side_effect=fake_get,
            ):
                res = analytics_sync.sync_analytics(root, skip_network=False, write_runtime=True, write_summary=True)

            self.assertTrue(res["ok"])
            self.assertEqual(res["tracked_videos"], 1)
            self.assertEqual(res["total_video_views"], 250)
            self.assertEqual(res["channels"]["CH3"]["channel_views"], 1234)
            self.assertEqual(res["self_improve"]["measured_for_quorum"], 0)
            self.assertEqual(res["self_improve"]["quorum_unlist_candidates"], 0)
            self.assertTrue((root / "runtime" / "analytics" / "video-metrics.json").is_file())

    def test_upload_only_403_adds_honest_scope_note(self) -> None:
        creds = json.dumps({"installed": {"client_id": "cid-1", "client_secret": "csec-1"}})
        tok = json.dumps({"refresh_token": "rtok-1"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.dict(
                os.environ,
                {
                    "YT_CREDENTIALS": creds,
                    "YT_TOKENS_MAIN": tok,
                    "CH1_YT_CREDENTIALS": "",
                    "CH1_YT_TOKENS_MAIN": "",
                    "CH2_YT_CREDENTIALS": "",
                    "CH2_YT_TOKENS_MAIN": "",
                    "CH3_YT_CREDENTIALS": "",
                    "CH3_YT_TOKENS_MAIN": "",
                    "IG_GRAPH_ACCESS_TOKEN": "",
                    "IG_BUSINESS_ACCOUNT_ID": "",
                },
                clear=False,
            ), mock.patch(
                "scripts.empire_analytics_sync._refresh_access_token",
                return_value="ya29.fake",
            ), mock.patch(
                "scripts.empire_analytics_sync._yt_get_json",
                return_value=(403, None),
            ):
                res = analytics_sync.sync_analytics(root, skip_network=False, write_runtime=False, write_summary=False)
            self.assertEqual(res["channels"]["CH1"]["status"], "YT_API_HTTP_403")
            self.assertEqual(res["channels"]["CH1"]["scope_note"], "token_refreshed_upload_scope_only")


if __name__ == "__main__":
    unittest.main()
