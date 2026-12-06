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
            (root / "instagram" / "production" / "first-post-manifest.json").write_text(
                (ROOT / "instagram" / "production" / "first-post-manifest.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            outbox_dir = Path(tempfile.mkdtemp(prefix="ig-outbox-test-"))
            with patch.dict(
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
                }),
                encoding="utf-8",
            )
            video_path.write_bytes(b"synthetic test video")
            with patch.object(instagram_readiness_gate, "evaluate", return_value={"ok": True}):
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
