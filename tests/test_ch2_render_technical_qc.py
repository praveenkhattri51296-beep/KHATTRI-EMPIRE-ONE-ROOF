from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch2_daily_autopilot as autopilot
from scripts import ch2_render_technical_qc as render_qc

ROOT = Path(__file__).resolve().parents[1]


def _box(box_type: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def _make_valid_mp4(path: Path) -> None:
    ftyp = _box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2avc1mp41")
    moov = _box(b"moov", b"\x00" * 64)
    mdat = _box(b"mdat", b"\x00" * 1024)
    path.write_bytes(ftyp + moov + mdat)


def _premium_100_report() -> dict:
    with mock.patch.object(autopilot.premium_gate, "_evaluate_criterion", return_value=True):
        return autopilot.premium_gate.evaluate("CH2")


class Ch2RenderTechnicalQcTests(unittest.TestCase):
    def test_rejects_corrupt_or_small_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.mp4"
            bad.write_bytes(b"not an mp4")
            report = render_qc.evaluate_video(bad)
            self.assertFalse(report["ok"])
            self.assertEqual(report["verdict"], "FAIL_TECHNICAL_QC")
            self.assertIn("invalid_mp4_container_missing_ftyp", report["failures"])
            self.assertIs(report["honesty_boundaries"]["authorizes_publish"], False)

    def test_passes_valid_mp4_with_honest_probe_and_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "ep01.mp4"
            _make_valid_mp4(good)
            fake_probe = {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
                "format": {"duration": "510.0"},
            }
            with mock.patch.object(render_qc, "_run_ffprobe", return_value=fake_probe):
                report = render_qc.evaluate_video(good)
            self.assertTrue(report["ok"], report.get("failures"))
            self.assertEqual(report["verdict"], "PASS_TECHNICAL_QC")
            self.assertEqual(report["probe"]["width"], 1920)
            self.assertEqual(report["probe"]["height"], 1080)
            self.assertIs(report["honesty_boundaries"]["claims_creative_quality"], False)
            self.assertIs(report["honesty_boundaries"]["claims_human_clip_approval"], False)
            self.assertIs(report["honesty_boundaries"]["authorizes_publish"], False)

    def test_missing_media_probe_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "candidate.mp4"
            _make_valid_mp4(video)
            with mock.patch.object(render_qc, "_run_ffprobe", return_value=None):
                report = render_qc.evaluate_video(video)
            self.assertFalse(report["ok"])
            self.assertIn("media_probe_unavailable", report["failures"])

    def test_cli_accepts_custom_duration_bounds_for_sample_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.mp4"
            _make_valid_mp4(sample)
            fake_probe = {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
                "format": {"duration": "35.0"},
            }
            with mock.patch.object(render_qc, "_run_ffprobe", return_value=fake_probe):
                rc = render_qc.main([str(sample), "--min-duration-sec", "20", "--max-duration-sec", "60"])
            self.assertEqual(rc, 0)

    def test_autopilot_blocks_corrupt_video_before_control_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "ep.json"
            pkg.write_text(json.dumps({"episode_code": "EP01", "title": "Test Ep"}), encoding="utf-8")
            bad = Path(tmp) / "bad.mp4"
            bad.write_bytes(b"bad" * 500)
            res = autopilot.process_episode(pkg, bad, dry_run=True)
            self.assertFalse(res["ok"])
            self.assertEqual(res["stage"], "technical_qc")

    def test_autopilot_rejects_ok_qc_report_with_nonempty_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "ep.json"
            pkg.write_text(json.dumps({"episode": "tb-s01e01"}), encoding="utf-8")
            video = Path(tmp) / "candidate.mp4"
            _make_valid_mp4(video)
            with mock.patch.object(render_qc, "evaluate_video", return_value={
                "ok": True, "failures": ["inconsistent_qc"],
            }):
                result = autopilot.process_episode(pkg, video, dry_run=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["stage"], "technical_qc")

    def test_autopilot_attaches_technical_qc_and_schedule_then_blocks_at_control_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "ep.json"
            pkg.write_text(
                json.dumps({"episode_code": "EP01", "title": "Cafe Blackout — Toonbaazi EP01"}),
                encoding="utf-8",
            )
            good = Path(tmp) / "ep01.mp4"
            _make_valid_mp4(good)
            fake_probe = {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
                "format": {"duration": "510.0"},
            }
            premium_pass = _premium_100_report()
            with (
                mock.patch.object(render_qc, "_run_ffprobe", return_value=fake_probe),
                mock.patch.object(autopilot, "evaluate_ch2_premium", return_value=premium_pass),
            ):
                res = autopilot.process_episode(pkg, good, dry_run=True)
            self.assertFalse(res["ok"])
            self.assertEqual(res["stage"], "control_gate")
            self.assertTrue(res["technical_qc"]["ok"])
            self.assertTrue(res["premium"]["ok"])
            self.assertEqual(res["recommended_schedule"]["schema"], "CH2_UPLOAD_SCHEDULE_V1")

    def test_autopilot_blocks_malformed_premium_100_before_control_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "ep.json"
            package.write_text(json.dumps({"episode": "tb-s01e01"}), encoding="utf-8")
            video = Path(tmp) / "candidate.mp4"
            _make_valid_mp4(video)
            malformed = {"ok": True, "score": 100, "verdict": "PREMIUM_100", "breakdown": []}
            with (
                mock.patch.object(render_qc, "evaluate_video", return_value={"ok": True, "failures": []}),
                mock.patch.object(autopilot.metadata_builder, "build_metadata", return_value={
                    "publish_eligible_on_title_policy": True,
                    "title_policy_violations": [],
                    "title": "Test", "description": "Test description", "tags": ["toonbaazi"],
                }),
                mock.patch.object(autopilot, "evaluate_ch2_premium", return_value=malformed),
                mock.patch.object(autopilot.control_gate, "evaluate") as control,
            ):
                result = autopilot.process_episode(package, video, dry_run=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["stage"], "premium_gate")
            control.assert_not_called()

    def test_autopilot_does_not_infer_rendered_cues_from_audio_filenames(self) -> None:
        package_path = ROOT / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
        package = json.loads(package_path.read_text(encoding="utf-8"))
        metadata = autopilot.metadata_builder.build_metadata(package)
        extra = autopilot._premium_extra(package_path, package, metadata)
        self.assertNotIn("render_result", extra)
        self.assertNotIn("cues_count", extra)
        self.assertNotIn("voice_sources", extra)
        self.assertEqual(extra["locked_voices"], [])
        self.assertEqual(extra["expected_voice_roles"], ["GOLU", "KHATTRI", "PROFESSOR", "ROCKY"])

    def test_autopilot_only_consumes_render_receipts_from_successful_qc_runner_reports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "quality-gate-runner.json"
            receipt = {"schema": "CH2_VIDEO_RENDER_RESULT_V3", "ok": True}
            report_path.write_text(json.dumps({
                "ok": False,
                "stage": "strict_quality_gate_failed",
                "render_result": receipt,
            }), encoding="utf-8")
            with mock.patch.object(autopilot, "process_episode", return_value={"ok": False}) as process:
                autopilot.main([
                    "--process-episode", "--package", "package.json", "--video", "candidate.mp4",
                    "--render-result", str(report_path), "--dry-run",
                ])
            self.assertIsNone(process.call_args.kwargs["render_result"])

            report_path.write_text(json.dumps({
                "ok": True,
                "stage": "qc_passed_ready",
                "telegram_allowed": True,
                "qc": {"ok": True},
                "premium": _premium_100_report(),
                "render_result": receipt,
            }), encoding="utf-8")
            with mock.patch.object(autopilot, "process_episode", return_value={"ok": False}) as process:
                autopilot.main([
                    "--process-episode", "--package", "package.json", "--video", "candidate.mp4",
                    "--render-result", str(report_path), "--dry-run",
                ])
            self.assertEqual(process.call_args.kwargs["render_result"], receipt)

    def test_autopilot_blocks_incomplete_premium_before_owner_control_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "ep.json"
            pkg.write_text(
                json.dumps({"episode_code": "EP01", "title": "Test episode"}),
                encoding="utf-8",
            )
            video = Path(tmp) / "candidate.mp4"
            _make_valid_mp4(video)
            fake_probe = {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
                "format": {"duration": "510.0"},
            }
            with (
                mock.patch.object(render_qc, "_run_ffprobe", return_value=fake_probe),
                mock.patch.object(autopilot.control_gate, "evaluate") as control,
            ):
                result = autopilot.process_episode(pkg, video, dry_run=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["stage"], "premium_gate")
            self.assertLess(result["premium"]["score"], 100)
            control.assert_not_called()


if __name__ == "__main__":
    unittest.main()
