from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import (
    ch3_fact_check_gate,
    ch3_live_feed,
    ch3_quality_gate,
    ch3_youtube_publish,
    empire_premium_grade_gate,
    owner_voice_theme_heal,
)

ROOT = Path(__file__).resolve().parents[1]

SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>NASA Breaking</title>
<item>
  <title>Artemis II Telemetry Milestone Completed Ahead of Orbit Test</title>
  <link>https://www.nasa.gov/missions/artemis/artemis-ii-telemetry-milestone</link>
  <description>Engineers completed full end-to-end telemetry verification across deep space relay stations. Next integration step begins this month.</description>
</item>
<item>
  <title>James Webb Captures Deep Atmospheric Spectrum</title>
  <link>https://www.nasa.gov/missions/webb/deep-spectrum-2026</link>
  <description>Spectroscopy confirmed distinct carbon molecules in an exoplanet upper atmosphere.</description>
</item>
</channel></rss>
"""


def _owner_open():
    """Open the owner lock for cases about other gates.

    The shipped LOCKED state is pinned by tests/test_owner_publish_lock.py.
    """
    from unittest import mock as _mock
    from scripts import owner_publish_lock
    return _mock.patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class Ch3LiveFeedAndPublishTests(unittest.TestCase):
    def test_parse_rss_and_build_gate_passing_draft_with_rotation(self) -> None:
        items = ch3_live_feed.parse_rss_items(SAMPLE_RSS, "NASA Breaking")
        self.assertEqual(len(items), 2)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            for fname in (
                "ch3-content-direction.json",
                "ch3-voice-identity.json",
                "ch3-asset-rights-ledger.json",
                "owner-voice-theme-preferences.json",
            ):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")

            res1 = ch3_live_feed.run_live(root=root, items=items, advance_rotation=True)
            self.assertTrue(res1["ok"], res1)
            self.assertIn("artemis-ii", res1["source_url"])

            draft1 = json.loads((root / res1["draft_path"]).read_text(encoding="utf-8"))
            self.assertEqual(draft1["caption"].splitlines()[0], draft1["hook"])
            self.assertIn("report", draft1["hook"].casefold())
            self.assertIn("Artemis II", draft1["hook"])
            self.assertNotIn("you need to see", draft1["hook"].casefold())
            seo = draft1["caption_seo"]
            self.assertEqual(seo["channel_id"], "CH3")
            self.assertEqual(seo["source_channel"], "CH3")
            self.assertEqual(seo["seo_title"], draft1["title"])
            self.assertEqual(seo["caption"], draft1["caption"])
            self.assertIn("Artemis", " ".join(seo["search_terms"]))
            fc = ch3_fact_check_gate.evaluate_asset(draft1)
            self.assertTrue(fc["ok"], fc)
            premium = empire_premium_grade_gate.evaluate("CH3", draft=draft1)
            citation = next(row for row in premium["breakdown"] if row["criterion"] == "source_citations_present")
            self.assertTrue(citation["passed"], citation)
            self.assertEqual(citation["weight"], 20)
            # A complete, honestly-produced CH3 draft must be gradeable at 100.
            # It scores 100 because every criterion has real evidence, not
            # because citations alone are treated as sufficient.
            self.assertTrue(premium["ok"], premium)
            self.assertEqual(premium["score"], 100)
            citations_only = empire_premium_grade_gate.evaluate(
                "CH3", draft={"source_evidence": draft1["source_evidence"]}
            )
            self.assertFalse(
                citations_only["ok"],
                "citation coverage alone must not satisfy every premium gate",
            )
            vi = json.loads((root / "config" / "ch3-voice-identity.json").read_text(encoding="utf-8"))
            qg = ch3_quality_gate.evaluate_asset(draft1, voice_identity=vi, root=root)
            self.assertTrue(qg["ok"], qg)

            # Next run picks the second unseen URL and increments edition_index
            res2 = ch3_live_feed.run_live(root=root, items=items, advance_rotation=True)
            self.assertTrue(res2["ok"], res2)
            self.assertIn("deep-spectrum-2026", res2["source_url"])
            draft2 = json.loads((root / res2["draft_path"]).read_text(encoding="utf-8"))
            self.assertEqual(draft1["edition_index"], 1)
            self.assertEqual(draft2["edition_index"], 2)

    def test_interleave_by_source_rotates_all_feeds_fairly(self) -> None:
        raw = [
            {"source_name": "NASA Breaking", "title": "N1", "url": "https://nasa.gov/1", "summary": "a"},
            {"source_name": "NASA Breaking", "title": "N2", "url": "https://nasa.gov/2", "summary": "b"},
            {"source_name": "BBC Technology", "title": "B1", "url": "https://bbc.co.uk/1", "summary": "c"},
            {"source_name": "Hacker News", "title": "H1", "url": "https://hn.org/1", "summary": "d"},
        ]
        mixed = ch3_live_feed.interleave_by_source(raw)
        self.assertEqual([m["title"] for m in mixed], ["N1", "B1", "H1", "N2"])

    def test_ch3_youtube_publish_preflight_passes_with_loaded_voice_identity(self) -> None:
        items = ch3_live_feed.parse_rss_items(SAMPLE_RSS, "NASA Breaking")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            for fname in (
                "ch3-content-direction.json",
                "ch3-voice-identity.json",
                "ch3-asset-rights-ledger.json",
                "owner-khattri-priority-loyalty-charter.json",
                "owner-voice-theme-preferences.json",
            ):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")

            res = ch3_live_feed.run_live(root=root, items=items, advance_rotation=False)
            self.assertTrue(res["ok"], res)
            draft_path = root / res["draft_path"]
            video_path = root / "short.mp4"
            video_path.write_bytes(b"fake-mp4-data")
            owner_voice_theme_heal.write_voice_render_receipt(
                "CH3", video_path, "kokoro_onnx:am_michael", root=root
            )

            with patch.dict(os.environ, {"CH3_PUBLISH_AUTHORIZED": "true"}, clear=False):
                # Copy real CH3 readiness artifacts into tmp root so real ch3_readiness_gate.evaluate passes unmocked
                (root / "scripts").mkdir()
                for sname in ("ch3_trend_research.py", "ch3_decision_engine.py", "ch3_quality_gate.py"):
                    (root / "scripts" / sname).write_text((ROOT / "scripts" / sname).read_text(encoding="utf-8"), encoding="utf-8")
                (root / "ch3" / "production").mkdir(parents=True, exist_ok=True)
                # The committed CH3 manifest declares a rendered file that is
                # NOT in git (ch3/production/rendered/* is gitignored), and the
                # readiness gate now refuses to score a declared render that
                # does not exist. This fixture stands in a real file at the
                # declared path so it exercises publish preflight instead of
                # reintroducing paper-only evidence.
                manifest_doc = json.loads(
                    (ROOT / "ch3" / "production" / "first-asset-manifest.json").read_text(encoding="utf-8")
                )
                declared = root / manifest_doc["video_path"]
                declared.parent.mkdir(parents=True, exist_ok=True)
                declared.write_bytes(b"rendered-ch3-fixture")
                (root / "ch3" / "production" / "first-asset-manifest.json").write_text(
                    json.dumps(manifest_doc), encoding="utf-8"
                )
                pre = ch3_youtube_publish.check_preflight(draft_path, video_path, root=root)
            self.assertEqual(pre["readiness_score"], "100/100")

            valid_draft = json.loads(draft_path.read_text(encoding="utf-8"))
            wrong_channel_draft = {
                **valid_draft,
                "caption_seo": {**valid_draft["caption_seo"], "source_channel": "CH2"},
            }
            voice_identity = json.loads((root / "config" / "ch3-voice-identity.json").read_text(encoding="utf-8"))
            wrong_channel_report = ch3_quality_gate.evaluate_asset(
                wrong_channel_draft,
                voice_identity=voice_identity,
                root=root,
            )
            self.assertFalse(wrong_channel_report["ok"])
            self.assertTrue(any("caption_seo" in failure and "source-channel" in failure for failure in wrong_channel_report["failures"]))

            missing_seo_draft = dict(valid_draft)
            missing_seo_draft.pop("caption_seo")
            draft_path.write_text(json.dumps(missing_seo_draft), encoding="utf-8")
            with self.assertRaisesRegex(ch3_youtube_publish.Ch3PublishRefused, "caption/SEO package failed"):
                ch3_youtube_publish.check_preflight(draft_path, video_path, root=root)

    def test_ch3_publisher_repairs_missing_voice_receipt_before_publish(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            (root / "config" / "owner-voice-theme-preferences.json").write_text(
                (ROOT / "config" / "owner-voice-theme-preferences.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            draft_path = root / "draft.json"
            draft_path.write_text("{}", encoding="utf-8")
            video_path = root / "ch3" / "production" / "rendered" / "old.mp4"
            video_path.parent.mkdir(parents=True)
            video_path.write_bytes(b"old render without a voice receipt")
            render_calls: list[Path] = []

            def fake_render(_draft, *, out_video, root, enable_tts):
                self.assertTrue(enable_tts)
                repair_path = Path(out_video)
                repair_path.write_bytes(b"repaired exact-voice video")
                owner_voice_theme_heal.write_voice_render_receipt(
                    "CH3", repair_path, "kokoro_onnx:am_michael", root=root
                )
                render_calls.append(repair_path)
                return {"ok": True, "render": {"actual_voice_id": "kokoro_onnx:am_michael"}}

            core_result = {"ok": True, "published": True, "video_id": "synthetic-only"}
            with _owner_open(), patch("scripts.ch3_asset_render_engine.produce_daily_short", side_effect=fake_render), \
                 patch("scripts.empire_premium_grade_gate.evaluate", return_value={"ok": True, "breakdown": []}), \
                 patch("scripts.empire_premium_grade_gate.record_audit"), \
                 patch.object(ch3_youtube_publish, "_publish_video_core", return_value=core_result) as core:
                result = ch3_youtube_publish.publish_video(draft_path, video_path, root=root)

            self.assertEqual(result["ok"], core_result["ok"])
            self.assertEqual(result["uploaded_video_path"], str(render_calls[0]))
            self.assertEqual(len(render_calls), 1)
            core.assert_called_once()
            self.assertEqual(core.call_args.args[1], render_calls[0])
            log = json.loads((root / owner_voice_theme_heal.HEAL_LOG_REL).read_text(encoding="utf-8"))
            self.assertEqual(log["events"][-1]["outcome"], "HEALED_EXACT_OWNER_VOICE")
            self.assertEqual(log["events"][-1]["attempt"], 1)

    def test_ch3_publisher_never_exceeds_two_voice_repair_renders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            (root / "config" / "owner-voice-theme-preferences.json").write_text(
                (ROOT / "config" / "owner-voice-theme-preferences.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            draft_path = root / "draft.json"
            draft_path.write_text("{}", encoding="utf-8")
            video_path = root / "ch3" / "old.mp4"
            video_path.parent.mkdir(parents=True)
            video_path.write_bytes(b"old render without a voice receipt")
            render_calls: list[int] = []

            def failed_render(*_args, **_kwargs):
                render_calls.append(1)
                return {"ok": False, "reason": "synthetic-failure"}

            with _owner_open(), patch("scripts.ch3_asset_render_engine.produce_daily_short", side_effect=failed_render), \
                 patch.object(ch3_youtube_publish, "_publish_video_core") as core:
                with self.assertRaises(ch3_youtube_publish.Ch3PublishRefused):
                    ch3_youtube_publish.publish_video(draft_path, video_path, root=root)
            self.assertEqual(len(render_calls), 2)
            core.assert_not_called()
            log = json.loads((root / owner_voice_theme_heal.HEAL_LOG_REL).read_text(encoding="utf-8"))
            self.assertEqual([event["attempt"] for event in log["events"]], [1, 2])
            self.assertTrue(all(event["outcome"].startswith("REPAIR_CALLBACK_FAILED_") for event in log["events"]))

    def test_ch3_youtube_publish_records_real_outbox_on_resumable_upload(self) -> None:
        class _Resp:
            def __init__(self, data: dict, headers: dict | None = None) -> None:
                self._raw = json.dumps(data).encode("utf-8")
                self.headers = headers or {}

            def read(self) -> bytes:
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        items = ch3_live_feed.parse_rss_items(SAMPLE_RSS, "NASA Breaking")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            (root / "scripts").mkdir()
            (root / "ch3" / "production").mkdir(parents=True)
            for fname in (
                "ch3-content-direction.json",
                "ch3-voice-identity.json",
                "ch3-asset-rights-ledger.json",
                "owner-khattri-priority-loyalty-charter.json",
                "owner-voice-theme-preferences.json",
            ):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")
            for sname in ("ch3_trend_research.py", "ch3_decision_engine.py", "ch3_quality_gate.py"):
                (root / "scripts" / sname).write_text((ROOT / "scripts" / sname).read_text(encoding="utf-8"), encoding="utf-8")
            # Same rule as above: the declared render must exist on disk, so
            # this fixture provides one rather than scoring an absent file.
            manifest_doc = json.loads(
                (ROOT / "ch3" / "production" / "first-asset-manifest.json").read_text(encoding="utf-8")
            )
            declared = root / manifest_doc["video_path"]
            declared.parent.mkdir(parents=True, exist_ok=True)
            declared.write_bytes(b"rendered-ch3-fixture")
            (root / "ch3" / "production" / "first-asset-manifest.json").write_text(
                json.dumps(manifest_doc), encoding="utf-8"
            )
            res = ch3_live_feed.run_live(root=root, items=items, advance_rotation=False)
            draft_path = root / res["draft_path"]
            video_path = root / "short.mp4"
            video_path.write_bytes(b"fake-mp4-binary-payload-ch3")
            owner_voice_theme_heal.write_voice_render_receipt(
                "CH3", video_path, "kokoro_onnx:am_michael", root=root
            )
            outbox_dir = Path(tempfile.mkdtemp(prefix="ch3-outbox-test-"))
            uploaded_metadata: list[dict] = []

            def fake_urlopen(req, timeout=30):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if "oauth2.googleapis.com/token" in url:
                    return _Resp({"access_token": "tok_ch3"})
                if "uploadType=resumable" in url:
                    body = getattr(req, "data", None)
                    if not isinstance(body, bytes):
                        raise AssertionError("YouTube resumable metadata request did not contain JSON bytes")
                    uploaded_metadata.append(json.loads(body.decode("utf-8")))
                    return _Resp({}, headers={"Location": "https://upload.example.invalid/session1"})
                if "upload.example.invalid/session1" in url:
                    return _Resp({"id": "yt_short_999", "snippet": {"channelId": "UC_CH3"}})
                raise AssertionError(f"Unexpected URL: {url}")

            env = {
                "CH3_PUBLISH_AUTHORIZED": "true",
                "CH3_YT_CREDENTIALS": json.dumps({"client_id": "cid", "client_secret": "csec"}),
                "CH3_YT_TOKENS_MAIN": "rtok",
                "CH3_EXPECTED_CHANNEL_ID": "UC_CH3",
                "ONE_ROOF_OUTBOX_DIR": str(outbox_dir),
            }
            with _owner_open(), patch.dict(os.environ, env, clear=False), \
                 patch("scripts.ch3_youtube_publish.urllib.request.urlopen", side_effect=fake_urlopen):
                out = ch3_youtube_publish.publish_video(
                    draft_path, video_path, dry_run=False, privacy="public", root=root, require_strict_qc=False
                )
            self.assertTrue(out["ok"])
            self.assertTrue(out["published"])
            self.assertEqual(out["video_id"], "yt_short_999")
            self.assertTrue((outbox_dir / "CH3.json").is_file())

            self.assertEqual(len(uploaded_metadata), 1)
            uploaded_snippet = uploaded_metadata[0]["snippet"]
            uploaded_draft = json.loads(draft_path.read_text(encoding="utf-8"))
            seo = uploaded_draft["caption_seo"]
            self.assertEqual(seo["channel_id"], "CH3")
            self.assertEqual(seo["source_channel"], "CH3")
            self.assertEqual(uploaded_snippet["title"], seo["seo_title"])
            self.assertEqual(uploaded_snippet["description"], seo["caption"])
            self.assertEqual(uploaded_snippet["tags"], seo["search_terms"])


if __name__ == "__main__":
    unittest.main()
