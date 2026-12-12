from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot.server import Dashboard
from scripts import (
    ch2_neural_animate,
    ch2_youtube_publish,
    ch3_youtube_publish,
    facebook_graph_publish,
    instagram_graph_publish,
    one_roof_gmail_notifier,
)

ROOT = Path(__file__).resolve().parents[1]


def _owner_open():
    """Open the owner lock for dry-run/refusal wiring checks.

    The shipped LOCKED state is pinned by tests/test_owner_publish_lock.py.
    """
    from scripts import owner_publish_lock
    return patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class OneRoofWiringAndPublishersTests(unittest.TestCase):
    def test_ch2_neural_animate_plan_only_and_fallback(self) -> None:
        ep_dir = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
        anim_dir = ep_dir / "animated-cues"
        existed = anim_dir.exists()
        try:
            plan = ch2_neural_animate.build_animation_plan(ep_dir)
            self.assertEqual(plan["schema"], "CH2_NEURAL_ANIMATION_PLAN_V1")
            self.assertGreaterEqual(plan["total_cues"], 40)
            self.assertTrue(all(c["keyframe_exists"] for c in plan["cues"]))

            res = ch2_neural_animate.animate_episode(ep_dir, engine="auto", plan_only=False)
            self.assertTrue(res["ok"])
            self.assertIn(res["mode"], ("fallback_no_gpu_weights", "musetalk"))
        finally:
            if not existed and anim_dir.exists():
                import shutil
                shutil.rmtree(anim_dir, ignore_errors=True)

    def test_ch3_publisher_dry_run_and_fail_closed_refusal(self) -> None:
        draft = ROOT / "ch3/production/drafts/CH3-DRAFT-001.json"
        video = ROOT / "ch3/production/rendered/CH3-DRAFT-001.mp4"
        with _owner_open():
            dry = ch3_youtube_publish.publish_video(draft, video, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["published"])

        with _owner_open(), patch.dict(os.environ, {"CH3_PUBLISH_AUTHORIZED": "false"}, clear=False):
            with self.assertRaises(ch3_youtube_publish.Ch3PublishRefused):
                ch3_youtube_publish.publish_video(draft, video, dry_run=False)

    def test_instagram_publisher_dry_run_and_fail_closed_refusal(self) -> None:
        draft = ROOT / "instagram/production/drafts/IG-DRAFT-001.json"
        video = ROOT / "instagram/production/rendered/IG-DRAFT-001.mp4"
        with _owner_open():
            dry = instagram_graph_publish.publish_reel(draft, video, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["published"])

        with _owner_open(), patch.dict(os.environ, {"IG_PUBLISH_AUTHORIZED": "false"}, clear=False):
            with self.assertRaises(instagram_graph_publish.InstagramPublishRefused):
                instagram_graph_publish.publish_reel(draft, video, dry_run=False)

    def test_facebook_publisher_dry_run_and_fail_closed_refusal(self) -> None:
        video = ROOT / "facebook/production/variants/FB-NATIVE-001.mp4"
        with _owner_open():
            dry = facebook_graph_publish.publish_video(video, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["published"])

        with _owner_open(), patch.dict(os.environ, {"FB_PUBLISH_AUTHORIZED": "false"}, clear=False):
            with self.assertRaises(facebook_graph_publish.FacebookPublishRefused):
                facebook_graph_publish.publish_video(video, dry_run=False)

        with patch.dict(os.environ, {"IG_GRAPH_ACCESS_TOKEN": "", "IG_BUSINESS_ACCOUNT_ID": ""}, clear=False):
            with self.assertRaises(instagram_graph_publish.InstagramPublishRefused):
                instagram_graph_publish.verify_credentials()

        with patch.dict(os.environ, {"FB_PAGE_ACCESS_TOKEN": "", "FB_PAGE_ID": ""}, clear=False):
            with self.assertRaises(facebook_graph_publish.FacebookPublishRefused):
                facebook_graph_publish.verify_credentials()

    def test_one_roof_gmail_notifier_sanitized_dry_run_and_missing_creds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "gmail_state.json"
            with patch.dict(
                os.environ,
                {"GMAIL_SENDER": "", "GMAIL_APP_PASSWORD": "", "GMAIL_RECIPIENT": ""},
                clear=False,
            ):
                dry = one_roof_gmail_notifier.maybe_send_digest(dry_run=True, state_path=state_file)
                self.assertTrue(dry["ok"])
                self.assertTrue(dry["dry_run"])
                self.assertIn("6-LANE ONE ROOF STATUS:", dry["body_preview"])
                self.assertIn("Publisher: WIRED", dry["body_preview"])

                live = one_roof_gmail_notifier.maybe_send_digest(dry_run=False, state_path=state_file)
                self.assertTrue(live["ok"])
                self.assertFalse(live["sent"])
                self.assertEqual(live["reason"], "gmail_credentials_not_configured")

    def test_one_roof_status_reports_auto_publishers_gmail_and_neural(self) -> None:
        app = Dashboard(ROOT)
        status = app.one_roof_status()
        self.assertTrue(status["read_only"])
        self.assertIn("auto_publishers", status)
        for lane in ("ch1", "ch2", "ch3", "instagram", "facebook"):
            self.assertTrue(status["auto_publishers"][lane]["script_wired"], f"missing publisher for {lane}")
        self.assertTrue(status["gmail_notifier"]["script_wired"])
        self.assertTrue(status["ch2_neural_animation"]["script_wired"])
        self.assertTrue(status["ch2_neural_animation"]["colab_notebook_wired"])

    def test_youtube_credentials_accept_raw_google_installed_or_web_json(self) -> None:
        raw_installed = json.dumps({
            "installed": {
                "client_id": "cid-inst",
                "client_secret": "csec-inst",
            }
        })
        raw_web = json.dumps({
            "web": {
                "client_id": "cid-web",
                "client_secret": "csec-web",
            }
        })
        self.assertEqual(
            ch2_youtube_publish._parse_credentials(raw_installed, "rt-1"),
            ("cid-inst", "csec-inst", "rt-1"),
        )
        self.assertEqual(
            ch2_youtube_publish._parse_credentials(raw_web, '{"refresh_token":"rt-2"}'),
            ("cid-web", "csec-web", "rt-2"),
        )
        with patch.dict(
            os.environ,
            {"CH3_YT_CREDENTIALS": raw_installed, "CH3_YT_TOKENS_MAIN": "rt-3"},
            clear=False,
        ):
            self.assertEqual(
                ch3_youtube_publish._parse_oauth_env(),
                ("cid-inst", "csec-inst", "rt-3"),
            )


if __name__ == "__main__":
    unittest.main()
