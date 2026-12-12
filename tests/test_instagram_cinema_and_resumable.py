from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from scripts import (
    instagram_content_pipeline,
    instagram_graph_publish,
    instagram_quality_gate,
    instagram_readiness_gate,
    viral_caption_seo_framework,
)

ROOT = Path(__file__).resolve().parents[1]


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _owner_open():
    """Open the owner lock for cases about a different gate.

    The shipped LOCKED state is pinned by tests/test_owner_publish_lock.py;
    without this every case here would stop at the lock instead of testing the
    caption/SEO or resumable-upload behaviour it is named for.
    """
    from scripts import owner_publish_lock
    return patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class InstagramCinemaAndResumableTests(unittest.TestCase):
    def test_topic_bank_entries_all_pass_instagram_quality_gate(self) -> None:
        bank = json.loads((ROOT / "config" / "instagram-topic-bank.json").read_text(encoding="utf-8"))
        topics = bank.get("topics") or []
        self.assertGreaterEqual(len(topics), 8)
        for topic in topics:
            caption_seo = viral_caption_seo_framework.build_caption_seo(
                "Instagram",
                title=topic.get("title") or topic["id"],
                hook=topic.get("hook") or "",
                caption=topic["caption"],
            )
            asset = {
                "slot_id": f"TEST-{topic['id']}",
                "topic_id": topic["id"],
                "draft_placeholder": False,
                "disclosed_as_ai": True,
                "caption": caption_seo["caption"],
                "caption_seo": caption_seo,
                "shots": topic["shots"],
            }
            qc = instagram_quality_gate.evaluate_asset(asset)
            self.assertTrue(qc["ok"], f"{topic['id']} failed QC: {qc['failures']}")

    def test_nostalgia_pov_draft_has_original_style_and_search_package(self) -> None:
        result = instagram_content_pipeline.build_daily_production_draft(
            topic_id="ig-nostalgia-pov-01",
            advance_rotation=False,
        )
        self.assertIsNotNone(result)
        asset = result["asset"]
        self.assertTrue(result["qc"]["ok"], result["qc"])
        self.assertEqual(asset["visual_theme"], "nostalgia_golden_hour")
        self.assertEqual(asset["render_profile"], "nostalgia_pov")
        self.assertEqual(asset["render_pacing"], "slow_dreamy")
        self.assertEqual(asset["seconds_per_shot"], 5.2)
        self.assertEqual(asset["music_style"], "soft_piano_lofi")
        self.assertEqual(asset["voiceover_mode"], "music_only")
        self.assertFalse(asset["show_captions"])
        self.assertTrue(asset["title_card_only"])
        self.assertEqual(asset["title_card"], "THOSE QUIET DAYS")
        self.assertEqual(len(asset["title_card"].splitlines()), 1)
        self.assertEqual(asset["rights_clearance"], "not_assessed")
        self.assertIn("mood-only inspiration", asset["creative_guardrail"])

        seo = asset["caption_seo"]
        self.assertGreaterEqual(len(seo["search_terms"]), 20)
        self.assertLessEqual(len(seo["search_terms"]), 25)
        self.assertEqual(seo["primary_keyword"], "nostalgia POV")
        self.assertEqual(
            [tag.casefold() for tag in seo["hashtags"][:4]],
            ["#ai", "#nostalgia", "#pov", "#memories"],
        )
        self.assertTrue(all(tag in asset["caption"] for tag in ("#ai", "#nostalgia", "#pov", "#memories")))
        self.assertFalse(seo["publish_authorized"])
        self.assertTrue(seo["review_required"])
        self.assertTrue(all("Original" in shot["image_prompt"] for shot in asset["shots"]))

    def test_nostalgia_pov_renders_music_only_with_one_title_card(self) -> None:
        from scripts import instagram_asset_render_engine

        if instagram_asset_render_engine._ffmpeg_exe() is None:
            self.skipTest("ffmpeg is unavailable")
        result = instagram_content_pipeline.build_daily_production_draft(
            topic_id="ig-nostalgia-pov-01",
            advance_rotation=False,
        )
        self.assertIsNotNone(result)
        asset = result["asset"]
        frame_calls: list[dict] = []
        original_frame = instagram_asset_render_engine._render_cinema_frame

        def capture_frame(**kwargs):
            frame_calls.append(kwargs)
            return original_frame(**kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ig-reel-playbook.json").write_text(
                (ROOT / "config" / "ig-reel-playbook.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            output = root / "nostalgia-preview.mp4"
            windows = [(i * 5.2, (i + 1) * 5.2) for i in range(len(asset["shots"]))]
            with (
                patch.object(instagram_asset_render_engine, "_synthesize_reel_audio", return_value=(None, windows, False, "none")),
                patch.object(instagram_asset_render_engine, "_render_cinema_frame", side_effect=capture_frame),
            ):
                rendered = instagram_asset_render_engine.render_cinema_reel(
                    asset,
                    output,
                    root=root,
                    width=160,
                    height=284,
                    fps=2,
                    enable_tts=True,
                )
            self.assertTrue(rendered["ok"], rendered)
            self.assertTrue(output.is_file())
            self.assertFalse(rendered["used_tts"])
            self.assertEqual(rendered["voiceover_mode"], "music_only")
            self.assertEqual(rendered["music_style"], "soft_piano_lofi")
            self.assertEqual(rendered["render_pacing"], "slow_dreamy")
            self.assertTrue(rendered["title_card_only"])
            self.assertGreaterEqual(rendered["duration_seconds"], 25.0)
            self.assertTrue(frame_calls)
            self.assertEqual(frame_calls[0]["on_screen"], asset["title_card"])
            self.assertTrue(frame_calls[0]["one_line_title"])
            self.assertFalse(frame_calls[0]["show_captions"])
            later_shots = [call for call in frame_calls if call["shot_index"] > 0]
            self.assertTrue(later_shots)
            self.assertTrue(all(call["on_screen"] == "" for call in later_shots))
            self.assertTrue(all(not call["one_line_title"] for call in later_shots))
            self.assertTrue(all(call["motion_style"] == "slow_dreamy" for call in frame_calls))

    def test_reel_uses_configured_three_second_text_cards_and_safe_zones(self) -> None:
        from scripts import instagram_asset_render_engine

        if instagram_asset_render_engine._ffmpeg_exe() is None:
            self.skipTest("ffmpeg is unavailable")
        frame_calls: list[dict] = []
        original_frame = instagram_asset_render_engine._render_cinema_frame

        def capture_frame(**kwargs):
            frame_calls.append(kwargs)
            return original_frame(**kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ig-reel-playbook.json").write_text(
                (ROOT / "config" / "ig-reel-playbook.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            draft = {
                "slot_id": "IG-TEXT-CARD-TEST",
                "topic_id": "ig-text-card-test",
                "show_captions": False,
                "voiceover_mode": "music_only",
                "shots": [{
                    "shot_id": 1,
                    "beat": "hook",
                    "on_screen": "BUILD A BETTER REEL",
                    "caption": "Build a clearer visual story.",
                }],
            }
            output = root / "card-preview.mp4"
            with (
                patch.object(instagram_asset_render_engine, "_synthesize_reel_audio", return_value=(None, [(0.0, 4.0)], False, "none")),
                patch.object(instagram_asset_render_engine, "_render_cinema_frame", side_effect=capture_frame),
            ):
                rendered = instagram_asset_render_engine.render_cinema_reel(
                    draft,
                    output,
                    root=root,
                    width=160,
                    height=284,
                    fps=1,
                    enable_tts=False,
                    seconds_per_shot=4.0,
                )
                output_exists = output.is_file()

        self.assertTrue(rendered["ok"], rendered)
        self.assertTrue(output_exists)
        self.assertTrue(rendered["design_cards_enabled"])
        self.assertEqual(rendered["design_card_duration_seconds"], 3.0)
        self.assertEqual(rendered["design_card_color_source"], "derived_from_visual_theme")
        self.assertEqual([call["card_label"] for call in frame_calls], ["HOOK", "HOOK", "HOOK", ""])
        self.assertEqual([call["on_screen"] for call in frame_calls], ["BUILD A BETTER REEL"] * 3 + [""])
        self.assertTrue(all(call["text_card_style"]["safe_zone_percent"] == {"horizontal_margin": 7.0, "top": 16.0, "bottom": 46.0} for call in frame_calls))
        self.assertFalse(rendered["authorizes_publish"])

    def test_daily_production_draft_rotates_and_wraps_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                (ROOT / "config" / "instagram-persona-strategy.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (root / "config" / "instagram-topic-bank.json").write_text(
                (ROOT / "config" / "instagram-topic-bank.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (root / "config" / "ig-reel-playbook.json").write_text(
                (ROOT / "config" / "ig-reel-playbook.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            seen: list[str] = []
            bank = json.loads((root / "config" / "instagram-topic-bank.json").read_text(encoding="utf-8"))
            total = len(bank["topics"])
            for _ in range(total + 1):
                res = instagram_content_pipeline.build_daily_production_draft(root, advance_rotation=True)
                self.assertIsNotNone(res)
                self.assertTrue(res["qc"]["ok"], res["qc"])
                self.assertFalse(res["asset"]["draft_placeholder"])
                package = res["asset"]["caption_seo"]
                self.assertEqual(package["channel_id"], "Instagram")
                self.assertEqual(package["caption"], res["asset"]["caption"])
                self.assertTrue(package["search_terms"])
                seen.append(res["topic_id"])
            self.assertEqual(len(set(seen[:total])), total)
            self.assertEqual(seen[-1], seen[0])

    def test_resumable_upload_used_when_no_public_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            draft_path = root / "draft.json"
            video_path = root / "reel.mp4"
            caption_seo = viral_caption_seo_framework.build_caption_seo(
                "Instagram",
                title="Automated test reel",
                caption="Automated test reel built with disclosed AI tools.",
            )
            draft_path.write_text(
                json.dumps(
                    {
                        "slot_id": "IG-TEST-RESUMABLE",
                        "draft_placeholder": False,
                        "disclosed_as_ai": True,
                        "caption": caption_seo["caption"],
                        "caption_seo": caption_seo,
                        "shots": [{"beat": "hook", "on_screen": "A CLEANER CREATOR STORY", "caption": "A clearer, calmer visual story."}],
                    }
                ),
                encoding="utf-8",
            )
            video_path.write_bytes(b"fake-mp4-binary-payload-123456")

            calls: list[tuple[str, str]] = []

            def fake_urlopen(req, timeout=30):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                method = req.get_method() if hasattr(req, "get_method") else "GET"
                calls.append((method, url))
                if url.endswith("/ig_123/media"):
                    body = req.data.decode("utf-8")
                    params = parse_qs(body)
                    self.assertEqual(params.get("caption"), [caption_seo["caption"]])
                    self.assertIn("upload_type=resumable", body)
                    self.assertNotIn("video_url=", body)
                    return _FakeResponse({"id": "cont_999"})
                if "rupload.facebook.com/ig-api-upload/v21.0/cont_999" in url:
                    self.assertEqual(req.headers.get("Authorization"), "OAuth tok_abc")
                    self.assertEqual(req.headers.get("Offset"), "0")
                    return _FakeResponse({"success": True})
                if "cont_999?fields=status_code" in url:
                    return _FakeResponse({"status_code": "FINISHED"})
                if url.endswith("/ig_123/media_publish"):
                    return _FakeResponse({"id": "media_777"})
                raise AssertionError(f"Unexpected URL: {url}")

            # Populate real Instagram readiness artifacts in tmp root so real instagram_readiness_gate.evaluate passes unmocked
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                (ROOT / "config" / "instagram-persona-strategy.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (root / "scripts").mkdir()
            for sname in ("instagram_content_pipeline.py", "instagram_posting_automation.py", "instagram_quality_gate.py"):
                (root / "scripts" / sname).write_text((ROOT / "scripts" / sname).read_text(encoding="utf-8"), encoding="utf-8")
            (root / "instagram" / "production").mkdir(parents=True)
            # The readiness gate refuses a manifest whose declared render is
            # absent (2026-12-08), so this fixture materializes the file the
            # manifest points at -- the assertions below are about resumable
            # transport, which is only reached once readiness honestly passes.
            manifest_doc = json.loads(
                (ROOT / "instagram" / "production" / "first-post-manifest.json").read_text(encoding="utf-8")
            )
            declared = root / manifest_doc["video_path"]
            declared.parent.mkdir(parents=True, exist_ok=True)
            declared.write_bytes(b"rendered-ig-fixture")
            (root / "instagram" / "production" / "first-post-manifest.json").write_text(
                json.dumps(manifest_doc), encoding="utf-8"
            )

            outbox_dir = Path(tempfile.mkdtemp(prefix="ig-outbox-test-"))
            with _owner_open(), patch.dict(
                os.environ,
                {
                    "IG_PUBLISH_AUTHORIZED": "true",
                    "IG_GRAPH_ACCESS_TOKEN": "tok_abc",
                    "IG_BUSINESS_ACCOUNT_ID": "ig_123",
                    "IG_VIDEO_PUBLIC_URL": "",
                    "ONE_ROOF_OUTBOX_DIR": str(outbox_dir),
                },
                clear=False,
            ), patch("scripts.instagram_graph_publish.urllib.request.urlopen", side_effect=fake_urlopen):
                res = instagram_graph_publish.publish_reel(
                    draft_path, video_path, dry_run=False, root=root, require_strict_qc=False
                )

            self.assertTrue(res["ok"])
            self.assertTrue(res["published"])
            self.assertEqual(res["media_id"], "media_777")
            self.assertEqual(res["upload_mode"], "resumable_binary")
            self.assertTrue((outbox_dir / "INSTAGRAM.json").is_file())
            self.assertTrue(any("rupload.facebook.com" in u for _, u in calls))

    def test_graph_publisher_refuses_drafts_without_the_caption_seo_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            draft_path = root / "draft.json"
            video_path = root / "reel.mp4"
            draft_path.write_text(
                json.dumps({
                    "slot_id": "IG-LEGACY-DRAFT",
                    "draft_placeholder": False,
                    "disclosed_as_ai": True,
                    "caption": "An original AI-generated visual story.",
                    "shots": [{"beat": "hook", "on_screen": "A CLEANER CREATOR STORY", "caption": "A clearer, calmer visual story."}],
                }),
                encoding="utf-8",
            )
            video_path.write_bytes(b"synthetic test video")
            with _owner_open(), patch.object(instagram_readiness_gate, "evaluate", return_value={"ok": True}):
                with self.assertRaisesRegex(
                    instagram_graph_publish.InstagramPublishRefused,
                    "caption/SEO package failed",
                ):
                    instagram_graph_publish.publish_reel(draft_path, video_path, root=root)

    def test_edition_progression_and_disjoint_director_modes(self) -> None:
        from scripts import ch3_asset_render_engine, instagram_asset_render_engine, instagram_content_pipeline

        # Zero visual overlap between IG luxury editorial and CH3 forensic documentary modes
        self.assertTrue(set(instagram_asset_render_engine.IG_DIRECTOR_MODES).isdisjoint(set(ch3_asset_render_engine.CH3_FORENSIC_MODES)))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            for fname in ("instagram-persona-strategy.json", "instagram-topic-bank.json"):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")

            d1 = instagram_content_pipeline.build_daily_production_draft(root, advance_rotation=True)
            d2 = instagram_content_pipeline.build_daily_production_draft(root, advance_rotation=True)
            self.assertEqual(d1["asset"]["edition_index"], 1)
            self.assertEqual(d2["asset"]["edition_index"], 2)
            self.assertEqual(d1["asset"]["studio_brand"], "VELOCE DESK")


if __name__ == "__main__":
    unittest.main()
