from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import facebook_graph_publish, viral_caption_seo_framework  # noqa: E402


class _Response:
    def __init__(self, value: dict[str, str]):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self) -> bytes:
        return json.dumps(self.value).encode("utf-8")


def _owner_open():
    """Open the owner lock for these cases; the shipped LOCKED state is pinned by
    tests/test_owner_publish_lock.py. Without this patch every case below stops
    at the lock, which is exactly the behaviour that test file guarantees."""
    from scripts import owner_publish_lock
    return patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class FacebookGraphPublishTests(unittest.TestCase):
    page_copy = (
        "Toonbaazi ki monsoon mystery mein Golu ko ek secret chunna hai. "
        "Aapko pehla clue kaunsa dikha?"
    )

    def _variant(self, root: Path, *, page_copy: str | None = None, seo_from: str | None = None):
        variants = root / "facebook" / "production" / "variants"
        variants.mkdir(parents=True, exist_ok=True)
        video = variants / "episode-facebook-native.mp4"
        video.write_bytes(b"verified facebook native video bytes")
        manifest = variants / "episode-facebook-native.json"
        manifest.write_text("{}\n", encoding="utf-8")
        kit_path = root / "channel-kits" / "facebook" / "kit.json"
        kit_path.parent.mkdir(parents=True, exist_ok=True)
        kit_path.write_text(
            json.dumps({
                "schema": "CHANNEL_PRODUCTION_KIT_V1",
                "channel_id": "Facebook",
                "publishing": {
                    "publisher": "scripts/facebook_graph_publish.py",
                    "default_enabled": False,
                    "owner_approved_page_binding": True,
                },
            }),
            encoding="utf-8",
        )
        copy = page_copy if page_copy is not None else self.page_copy
        seo_copy = seo_from if seo_from is not None else copy
        seo = viral_caption_seo_framework.build_caption_seo(
            "Facebook",
            title=seo_copy,
            hook=seo_copy,
            body=seo_copy,
            caption=seo_copy,
            source_channel="CH2",
        )
        variant = {
            "rendered_video_path": "facebook/production/variants/episode-facebook-native.mp4",
            "rendered_video_sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
            "page_post_text": copy,
            "caption_seo": seo,
            "caption_seo_state": "SEO_RECOMMENDATION_ONLY_RELEASE_COPY_PRESERVED",
        }
        return video, manifest, {
            "manifest_path": "facebook/production/variants/episode-facebook-native.json",
            "variant": variant,
        }

    @staticmethod
    def _multipart_text_field(request, field: str) -> str:
        body = request.data.decode("utf-8")
        marker = f'name="{field}"\r\n\r\n'
        start = body.index(marker) + len(marker)
        end = body.index("\r\n", start)
        return body[start:end]

    def _publisher_patches(self, row):
        return (
            _owner_open(),
            patch.object(facebook_graph_publish.facebook_readiness_gate, "evaluate", return_value={"earned": 1, "possible": 2}),
            patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 1}),
            patch.object(facebook_graph_publish.facebook_posting_automation, "eligible_variants", return_value=[row]),
            patch.object(
                facebook_graph_publish.ch2_render_technical_qc,
                "evaluate_channel_media_qc",
                return_value={
                    "ok": True,
                    "verdict": "PASS_CHANNEL_MEDIA_QC",
                    "failures": [],
                    "luxury": {"tier": "LUXURY", "ok": True},
                },
            ),
            patch.object(facebook_graph_publish.telegram_render_dedup, "load_state", return_value={}),
            patch.object(facebook_graph_publish.telegram_render_dedup, "record_sent_render"),
            patch.object(facebook_graph_publish.outbox, "record_intent", return_value={"intent_id": "intent-test"}),
            patch.object(facebook_graph_publish.outbox, "mark_completed"),
            patch.object(facebook_graph_publish, "_send_telegram_fyi"),
        )

    def test_live_upload_uses_channel_seo_title_and_keeps_release_copy_exact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video, _manifest, row = self._variant(root)
            seo = row["variant"]["caption_seo"]
            urlopen_patch = patch.object(
                facebook_graph_publish.urllib.request,
                "urlopen",
                return_value=_Response({"id": "fb-video-123"}),
            )
            env_patch = patch.dict(
                os.environ,
                {
                    "FB_PUBLISH_AUTHORIZED": "true",
                    "FB_PAGE_ACCESS_TOKEN": "test-page-token",
                    "FB_PAGE_ID": "page-test",
                },
                clear=False,
            )
            with ExitStack() as stack:
                for patcher in self._publisher_patches(row):
                    stack.enter_context(patcher)
                stack.enter_context(patch.object(facebook_graph_publish, "_outbox_root", return_value=root / "outbox"))
                mock_urlopen = stack.enter_context(urlopen_patch)
                stack.enter_context(env_patch)
                result = facebook_graph_publish.publish_video(root=root)

            self.assertTrue(result["published"])
            self.assertEqual(result["seo_title"], seo["seo_title"])
            self.assertTrue(result["page_post_text_preserved"])
            self.assertFalse(result["recommended_caption_applied"])
            request = mock_urlopen.call_args.args[0]
            self.assertEqual(self._multipart_text_field(request, "title"), seo["seo_title"])
            self.assertEqual(self._multipart_text_field(request, "description"), self.page_copy)
            self.assertNotIn(seo["caption"].encode("utf-8"), request.data)
            # The result must say the encoded file was measured, not just its manifest.
            self.assertEqual(result["media_qc"]["measured_encoded_file"], True)
            self.assertEqual(result["media_qc"]["verdict"], "PASS_CHANNEL_MEDIA_QC")

    def test_publisher_measures_the_encoded_file_and_requires_luxury_by_default(self) -> None:
        """A manifest cannot be flat; the file can be. Grade the file, at the last gate."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video, _manifest, row = self._variant(root)
            seen = {}

            def refuse(path, **kwargs):
                seen["kwargs"] = kwargs
                seen["path"] = Path(path)
                return {"ok": False, "failures": ["single_picture_video:1<6"]}

            with (
                _owner_open(),
                patch.object(facebook_graph_publish.facebook_readiness_gate, "evaluate", return_value={}),
                patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 1}),
                patch.object(facebook_graph_publish.facebook_posting_automation, "eligible_variants", return_value=[row]),
                patch.object(facebook_graph_publish.facebook_posting_automation, "evaluate_asset", return_value={"ok": True, "failures": []}),
                patch.object(facebook_graph_publish.telegram_render_dedup, "load_state", return_value={}),
                patch.object(facebook_graph_publish.ch2_render_technical_qc, "evaluate_channel_media_qc", side_effect=refuse),
                patch.dict(os.environ, {"FB_PUBLISH_AUTHORIZED": "true"}, clear=False),
                patch.object(facebook_graph_publish.urllib.request, "urlopen") as mock_urlopen,
            ):
                with self.assertRaisesRegex(
                    facebook_graph_publish.FacebookPublishRefused,
                    "strict_media_qc_failed",
                ):
                    facebook_graph_publish.publish_video(video, root=root)

            self.assertIs(seen["kwargs"]["require_luxury"], True)
            self.assertEqual(seen["kwargs"]["min_distinct_pictures"], 6)
            self.assertEqual(seen["kwargs"]["orientation"], "vertical")
            self.assertEqual(seen["path"], video)
            mock_urlopen.assert_not_called()

    def test_live_upload_requires_the_separate_owner_approved_page_binding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video, _manifest, _row = self._variant(root)
            kit_path = root / "channel-kits" / "facebook" / "kit.json"
            kit = json.loads(kit_path.read_text(encoding="utf-8"))
            kit["publishing"]["owner_approved_page_binding"] = False
            kit_path.write_text(json.dumps(kit), encoding="utf-8")
            with (
                _owner_open(),
                patch.object(facebook_graph_publish.facebook_readiness_gate, "evaluate", return_value={}),
                patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 1}),
                patch.dict(os.environ, {"FB_PUBLISH_AUTHORIZED": "true"}, clear=False),
                patch.object(facebook_graph_publish.urllib.request, "urlopen") as mock_urlopen,
            ):
                with self.assertRaisesRegex(
                    facebook_graph_publish.FacebookPublishRefused,
                    "owner-approved Facebook Page binding",
                ):
                    facebook_graph_publish.publish_video(video, root=root)
            mock_urlopen.assert_not_called()

    def test_recommendation_must_be_bound_to_the_exact_released_page_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video, _manifest, row = self._variant(root, seo_from="Different CH2 copy")
            with (
                _owner_open(),
                patch.object(facebook_graph_publish.facebook_readiness_gate, "evaluate", return_value={}),
                patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 1}),
                patch.object(facebook_graph_publish.facebook_posting_automation, "eligible_variants", return_value=[row]),
                patch.dict(os.environ, {"FB_PUBLISH_AUTHORIZED": "true"}, clear=False),
                patch.object(facebook_graph_publish.urllib.request, "urlopen") as mock_urlopen,
            ):
                with self.assertRaisesRegex(
                    facebook_graph_publish.FacebookPublishRefused,
                    "not bound to the exact CH2 page_post_text",
                ):
                    facebook_graph_publish.publish_video(video, root=root)
            mock_urlopen.assert_not_called()

    def test_long_release_copy_is_refused_instead_of_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_copy = "Toonbaazi released line. " * 100
            video, _manifest, row = self._variant(root, page_copy=long_copy)
            with (
                _owner_open(),
                patch.object(facebook_graph_publish.facebook_readiness_gate, "evaluate", return_value={}),
                patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 1}),
                patch.object(facebook_graph_publish.facebook_posting_automation, "eligible_variants", return_value=[row]),
                patch.dict(os.environ, {"FB_PUBLISH_AUTHORIZED": "true"}, clear=False),
                patch.object(facebook_graph_publish.urllib.request, "urlopen") as mock_urlopen,
            ):
                with self.assertRaisesRegex(
                    facebook_graph_publish.FacebookPublishRefused,
                    "refusing to truncate release copy",
                ):
                    facebook_graph_publish.publish_video(video, root=root)
            mock_urlopen.assert_not_called()

    def test_dry_run_reports_missing_seo_manifest_without_publishing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                _owner_open(),
                patch.object(facebook_graph_publish.facebook_readiness_gate, "evaluate", return_value={}),
                patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 0}),
                patch.object(facebook_graph_publish.facebook_posting_automation, "eligible_variants", return_value=[]),
                patch.object(facebook_graph_publish.urllib.request, "urlopen") as mock_urlopen,
            ):
                result = facebook_graph_publish.publish_video(dry_run=True, root=root)
            self.assertTrue(result["ok"])
            self.assertFalse(result["published"])
            self.assertEqual(result["variant_preview"]["state"], "BLOCKED")
            mock_urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
