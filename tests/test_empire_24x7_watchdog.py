from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import empire_24x7_watchdog as watchdog


class Empire24x7WatchdogTests(unittest.TestCase):
    def test_weekly_pipeline_card_uses_local_artifacts_and_stored_premium_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def write_json(relative: str, value: dict) -> None:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value), encoding="utf-8")

            write_json("config/ch1-topic-bank.json", {"topics": [{"id": "one"}]})
            write_json("runtime/ch1-autopilot/scripts.json", {
                "long": {"narration_text": "A long script."},
                "shorts": [{"narration_text": "A short script."}],
            })
            video_dir = root / "runtime/ch1-autopilot/video"
            video_dir.mkdir(parents=True)
            (video_dir / "candidate.mp4").write_bytes(b"render-candidate")

            write_json("toonbaazi/production/episodes/tb-s01e01/source-provenance.json", {
                "foundation": {"sha256": "a" * 64, "facts_used": ["source fact"]},
                "supporting_sources": [{"sha256": "b" * 64}],
            })
            script_path = root / "toonbaazi/production/episodes/tb-s01e01/script-v1.md"
            script_path.parent.mkdir(parents=True, exist_ok=True)
            script_path.write_text("Episode script draft.", encoding="utf-8")
            write_json("toonbaazi/production/episodes/tb-s01e01/active-asset-board.json", {
                "assets": [{"creation_state": "created"}, {"creation_state": "not_created"}],
            })

            write_json("config/ch3-trend-signals.json", {"feed_state": "EMPTY_NO_LIVE_SOURCE", "signals": []})
            write_json("ch3/production/drafts/CH3-DRAFT-001.json", {"draft_placeholder": True})
            write_json("ch3/production/first-asset-manifest.json", {
                "video_path": "ch3/production/rendered/missing.mp4",
            })

            write_json("config/instagram-topic-bank.json", {"topics": [{"id": "ig-one"}]})
            write_json("instagram/production/drafts/IG-DRAFT-001.json", {"draft_placeholder": False})
            write_json("instagram/production/first-post-manifest.json", {
                "video_path": "instagram/production/rendered/reel.mp4",
            })
            ig_video = root / "instagram/production/rendered/reel.mp4"
            ig_video.parent.mkdir(parents=True, exist_ok=True)
            ig_video.write_bytes(b"local-render-file")

            write_json("toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json", {"release": "present"})
            write_json("facebook/production/drafts/FB-DRAFT-001.json", {"draft_placeholder": False})
            latest = {
                "Instagram": {"ok": True, "score": 100, "subject": "IG-test", "graded_at_utc": "2026-12-06T00:00:00Z"},
                "Facebook": {"ok": False, "score": 80, "subject": "FB-test", "graded_at_utc": "2026-12-06T00:00:00Z"},
            }
            progress = watchdog.build_pipeline_progress(root, premium_latest=latest)

        self.assertEqual(progress["schema"], "WATCHDOG_WEEKLY_PIPELINE_PROGRESS_V1")
        self.assertEqual(progress["channels"]["CH1"]["research"]["mark"], "✓")
        self.assertEqual(progress["channels"]["CH1"]["script"]["status"], "PRESENT")
        self.assertEqual(progress["channels"]["CH1"]["render"]["completed"], 1)
        self.assertEqual(progress["channels"]["CH2"]["render"]["completed"], 1)
        self.assertEqual(progress["channels"]["CH2"]["render"]["expected"], 2)
        self.assertFalse(progress["channels"]["CH2"]["render"]["final_video_present"])
        self.assertEqual(progress["channels"]["CH3"]["research"]["status"], "NOT_REPORTED")
        self.assertEqual(progress["channels"]["CH3"]["script"]["status"], "PLACEHOLDER")
        self.assertEqual(progress["channels"]["CH3"]["render"]["status"], "MANIFEST_TARGET_MISSING")
        self.assertEqual(progress["channels"]["Instagram"]["render"]["percent"], 100)
        self.assertEqual(progress["channels"]["Instagram"]["premium"]["status"], "PREMIUM_100")
        self.assertEqual(progress["channels"]["Facebook"]["premium"]["score"], 80)
        self.assertEqual(progress["channels"]["Facebook"]["research"]["status"], "NOT_REPORTED")
        self.assertEqual(progress["channels"]["Facebook"]["research"]["evidence"], None)
        self.assertEqual(progress["overall_percent"], 53)
        self.assertEqual(progress["reported_stages"], 14)
        self.assertEqual(progress["total_stages"], 20)
        self.assertEqual(progress["channels"]["CH2"]["progress_percentages"]["render"], 50)
        self.assertTrue(progress["summary"].endswith("🧭"))
        self.assertIn("53% overall", progress["summary"])
        self.assertFalse(progress["honesty_boundaries"]["authorizes_publish"])

    def test_facebook_receipt_presence_is_not_release_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receipt = root / "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"
            receipt.parent.mkdir(parents=True)
            receipt.write_text(json.dumps({"release": "present"}), encoding="utf-8")
            with mock.patch("scripts.facebook_crosspost_engine.eligible_source_assets", return_value=[]):
                status = watchdog._facebook_source_release_status(root)
                research = watchdog._research_status(root, "Facebook")

        self.assertFalse(status["verified"])
        self.assertIn("hash-bound review/rights/source verification", status["detail"])
        self.assertEqual(research["status"], "NOT_REPORTED")
        self.assertEqual(research["mark"], "—")
        self.assertIsNone(research["evidence"])

    def test_facebook_receipt_reports_verified_only_from_bound_source_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receipt = root / "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"
            receipt.parent.mkdir(parents=True)
            receipt.write_text("{}", encoding="utf-8")
            verified_source = [{
                "source_channel": "CH2",
                "source_release_path": "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json",
            }]
            with mock.patch(
                "scripts.facebook_crosspost_engine.eligible_source_assets",
                return_value=verified_source,
            ):
                status = watchdog._facebook_source_release_status(root)
                research = watchdog._research_status(root, "Facebook")

        self.assertTrue(status["verified"])
        self.assertEqual(research["status"], "PRESENT")
        self.assertEqual(research["evidence"], status["evidence"])

    def test_comment_triage_keeps_absent_metrics_unreported(self) -> None:
        triage = watchdog.build_comment_triage({})
        self.assertEqual(triage["status"], "NOT_REPORTED_IN_ALLOWED_STATE")
        self.assertFalse(triage["honesty_boundaries"]["collector_added"])
        for channel in watchdog.PIPELINE_CHANNELS:
            row = triage["channels"][channel]
            self.assertIsNone(row["questions"])
            self.assertIsNone(row["praise"])
            self.assertIsNone(row["spam"])
            self.assertIsNone(row["virality_index"])
            self.assertEqual(row["retention_flag"], "NOT_REPORTED")
            self.assertEqual(row["retention_threshold_pct"], 22.0)

    def test_comment_triage_reports_only_valid_existing_metrics(self) -> None:
        triage = watchdog.build_comment_triage({
            "channels": {
                "CH1": {
                    "comment_triage": {"questions": 3, "praise": 2, "spam": 1},
                    "views": 240,
                    "channel_median_views": 120,
                    "avg_retention_pct": 21.9,
                },
                "CH2": {
                    "comment_triage": {"questions": True, "praise": -1, "spam": "4"},
                    "views": 240,
                    "channel_median_views": False,
                    "avg_retention_pct": 101,
                },
            }
        })
        self.assertEqual(triage["status"], "PARTIAL_STATE_DATA")
        self.assertEqual(triage["channels"]["CH1"]["virality_index"], 2.0)
        self.assertEqual(triage["channels"]["CH1"]["retention_flag"], "BELOW_22_PERCENT")
        self.assertEqual(triage["channels"]["CH1"]["questions"], 3)
        self.assertIsNone(triage["channels"]["CH2"]["questions"])
        self.assertIsNone(triage["channels"]["CH2"]["channel_median_views"])
        self.assertIsNone(triage["channels"]["CH2"]["virality_index"])
        self.assertEqual(triage["channels"]["CH2"]["retention_flag"], "NOT_REPORTED")
        self.assertFalse(triage["honesty_boundaries"]["collector_added"])

    def test_offline_snapshot_and_scifi_hud_formatting(self) -> None:
        snap = watchdog.collect_snapshot(skip_network=True)
        self.assertEqual(snap["schema"], "KHATTRI_EMPIRE_24X7_WATCHDOG_V2")
        self.assertTrue(snap["render"]["ok"])
        self.assertIs(snap["honesty_boundaries"]["calls_telegram_get_updates"], False)
        self.assertIs(snap["honesty_boundaries"]["claims_live_rpm_numbers"], False)
        self.assertIs(snap["honesty_boundaries"]["authorizes_publish"], False)

        pillars = snap["sovereign_intel"]["pillars"]
        self.assertEqual(pillars["CH1"]["tier"], "GOD TIER")
        self.assertEqual(pillars["CH1"]["percent"], 100)
        self.assertEqual(pillars["CH1"]["level"], "L5 GOD TIER")
        # DELIBERATE CHANGE (2026-12-08): this expected CH3 at 100 ("GOD TIER").
        # The fixture above writes a first-asset-manifest whose video_path is
        # `ch3/production/rendered/missing.mp4` and creates no such file -- it
        # was literally named "missing". The readiness gate now withholds a
        # declared render that does not exist, so the honest tier is SOLID at 80.
        # CH1/CH2/Instagram/Facebook expectations below are unchanged.
        self.assertEqual(pillars["CH3"]["tier"], "SOLID")
        self.assertEqual(pillars["CH3"]["percent"], 80)
        self.assertEqual(pillars["Instagram"]["tier"], "GOD TIER")
        self.assertEqual(pillars["Instagram"]["percent"], 100)
        self.assertEqual(pillars["CH2"]["tier"], "SOLID")
        self.assertEqual(pillars["CH2"]["percent"], 73)
        self.assertEqual(pillars["CH2"]["level"], "L3 SOLID")
        self.assertEqual(pillars["Facebook"]["tier"], "SOLID")
        self.assertEqual(pillars["Facebook"]["percent"], 80)
        self.assertEqual(pillars["Trading"]["level"], "L0 LOCKED")
        prog = snap["sovereign_intel"]["empire_progress"]
        self.assertGreaterEqual(prog["overall_pct"], 90)
        self.assertIn("L4", prog["overall_level"])

        hud = watchdog.format_scifi_hud(snap)
        self.assertIn("ONE ROOF SOVEREIGN HUD", hud)
        self.assertIn("PILLAR RATING MATRIX", hud)
        self.assertIn("GOD TIER", hud)
        self.assertIn("L5 GOD TIER", hud)
        self.assertIn("View-Only", hud)
        self.assertIn("Auto-Update:", hud)
        self.assertIn("Free GPU:", hud)
        self.assertIn("Analytics:", hud)
        self.assertIn("Monetization:", hud)
        self.assertGreaterEqual(len(watchdog.WATCHED_WORKFLOWS), 12)
        self.assertIn("Team Research:", hud)
        # HUD grew by the two owner-requested rows: 🎯 AUTO-ADVANCE + 💎 PREMIUM.
        self.assertLessEqual(len(hud.splitlines()), 10)

        healed_snap = dict(snap, render={"ok": True, "healed": True, "cloud_percent": 80})
        healed_hud = watchdog.format_scifi_hud(healed_snap)
        self.assertIn("Sovereign Army", healed_hud)

    def test_zero_spam_skips_repeat_ok_state_and_notifies_on_alert_or_force(self) -> None:
        snap = watchdog.collect_snapshot(skip_network=True)
        fp = snap["fingerprint"]
        self.assertFalse(watchdog.should_notify(snap, fp, force=False))
        self.assertTrue(watchdog.should_notify(snap, fp, force=True))
        self.assertTrue(watchdog.should_notify(snap, "differentfp", force=False))
        broken = dict(snap, render={"ok": False, "reason": "timeout"})
        self.assertTrue(watchdog.should_notify(broken, fp, force=False))
        wf_broken = dict(snap, workflows={"ok": False, "failed": ["ch1-daily-produce.yml"]})
        self.assertTrue(watchdog.should_notify(wf_broken, fp, force=False))

    def test_check_github_workflows_detects_failures_cleanly(self) -> None:
        class _Resp:
            def __init__(self, conc: str):
                self._conc = conc

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"workflow_runs": [{"conclusion": self._conc}]}).encode("utf-8")

        resps = [_Resp("success")] * (len(watchdog.WATCHED_WORKFLOWS) - 1) + [_Resp("failure")]
        with mock.patch("urllib.request.urlopen", side_effect=resps):
            res = watchdog.check_github_workflows(auto_heal=False)
        self.assertFalse(res["ok"])
        self.assertEqual(res["healthy_count"], len(watchdog.WATCHED_WORKFLOWS) - 1)
        self.assertEqual(res["failed"], [watchdog.WATCHED_WORKFLOWS[-1]])

    def test_auto_heal_reruns_safe_failed_workflow_and_notifies_bhai_message(self) -> None:
        class _Resp:
            def __init__(self, payload: dict, status: int = 200):
                self._payload = payload
                self.status = status

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self._payload).encode("utf-8")

        resps = (
            [_Resp({"workflow_runs": [{"id": 100 + i, "conclusion": "success"}]}) for i in range(len(watchdog.WATCHED_WORKFLOWS) - 1)]
            + [_Resp({"workflow_runs": [{"id": 999, "conclusion": "failure"}]})]
            + [_Resp({}, status=201)]
        )
        with mock.patch("urllib.request.urlopen", side_effect=resps):
            res = watchdog.check_github_workflows(github_token="ghs_test", auto_heal=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["auto_healed"], [watchdog.WATCHED_WORKFLOWS[-1]])
        snap = watchdog.collect_snapshot(skip_network=True)
        snap["workflows"] = res
        self.assertTrue(watchdog.should_notify(snap, snap["fingerprint"], force=False))
        hud = watchdog.format_scifi_hud(snap)
        self.assertIn("Bhai hua tha fail", hud)
        self.assertIn("pehle se bhi tagda", hud)

    def test_autoheal_retries_transient_error_then_succeeds(self) -> None:
        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(
                    {
                        "live": True,
                        "publish_authorized": False,
                        "one_roof": {
                            "contracts_valid": True,
                            "no_laptop_24x7": {"percent": 80},
                        },
                    }
                ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            side_effect=[TimeoutError("cold start"), _Resp()],
        ):
            res = watchdog.probe_render_with_autoheal(attempts=2, backoff_seconds=0)
        self.assertTrue(res["ok"])
        self.assertTrue(res["healed"])
        self.assertEqual(res["attempts"], 2)
        self.assertEqual(res["cloud_percent"], 80)

    def test_cli_snapshot_writes_clean_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "snap.json"
            rc = watchdog.main(["--snapshot", "--out", str(out)])
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("KHATTRI EMPIRE", data["hud_preview"])


if __name__ == "__main__":
    unittest.main()
