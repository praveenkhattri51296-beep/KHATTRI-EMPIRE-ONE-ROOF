from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch2_daily_autopilot as autopilot
from scripts import ch2_quality_gate_runner as runner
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



def _eligible_dedup_report():
    """A complete unique-render report.

    `_dedup_report_is_fresh` demands every fingerprint field, so a partial fake
    would test the shape check instead of the selector.
    """
    return {
        "schema": "TELEGRAM_RENDER_DEDUP_V1",
        "ok": True,
        "eligible": True,
        "reason": "unique_fresh_render",
        "fingerprints": {
            "channel": "ch2",
            "script_id": "tb-s01e02:abc123",
            "script_sha256": "a" * 64,
            "base_assets_fingerprint": "b" * 64,
            "neural_upgrade_fingerprint": "c" * 64,
            "base_asset_ids": ["one.png"],
            "base_assets_count": 1,
            "neural_cues_count": 0,
            "voice_cues_count": 0,
            "video_sha256": "",
        },
    }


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


class PictureCountIsPartOfTheSharedGateTests(unittest.TestCase):
    """Every publisher calls this gate, so this is where the check belongs.

    The pictures-not-motion guard shipped only inside ch2_video_assembler, which
    meant CH1 publish, CH3 publish and Facebook publish were each trusting their
    own assembler to have run it. Anything reaching a publisher another way had
    no picture check at all.

    The three numeric checks are all satisfied by a slow push over one still --
    measured on exactly that clip: interframe_motion 2.921 (floor 0.75),
    scene_diversity 13.254 (floor 1.2), depth_contrast 50.141 (floor 10). That is
    the video the owner called ghatiya, passing every gate that existed.
    """

    def test_the_gate_reports_a_picture_count(self):
        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "v.mp4"
            _make_valid_mp4(video)
            report = render_qc.evaluate_channel_media_qc(video)
        self.assertIn("picture_variety", report)

    def test_a_single_picture_fails_with_an_explicit_reason(self):
        variants = [
            {"ok": True, "sampled": 12, "distinct_pictures": 1},
            {"ok": True, "sampled": 12, "distinct_pictures": 0},
        ]
        for variety in variants:
            with mock.patch.object(render_qc, "count_distinct_pictures", return_value=variety):
                with tempfile.TemporaryDirectory() as td:
                    video = Path(td) / "v.mp4"
                    _make_valid_mp4(video)
                    report = render_qc.evaluate_channel_media_qc(video)
            self.assertFalse(report["ok"], variety)
            self.assertTrue(
                any(f.startswith("single_picture_video:") for f in report["failures"]),
                report["failures"],
            )

    def test_an_unmeasurable_clip_is_not_condemned(self):
        """"Could not tell" must never be reported as "one picture".

        count_distinct_pictures returns ok=None when it cannot measure. Treating
        that as zero would fail every clip on a runner without ffmpeg and read as
        a quality bug rather than an environment one -- and a missing ffmpeg is
        already refused loudly for its own reasons.
        """
        with mock.patch.object(render_qc, "count_distinct_pictures",
                               return_value={"ok": None, "reason": "ffmpeg_unavailable"}):
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "v.mp4"
                _make_valid_mp4(video)
                report = render_qc.evaluate_channel_media_qc(video)
        self.assertEqual(report["picture_variety"], {"ok": None, "reason": "ffmpeg_unavailable"})

    def test_a_varied_clip_is_not_refused_for_this_reason(self):
        with mock.patch.object(render_qc, "count_distinct_pictures",
                               return_value={"ok": True, "sampled": 12, "distinct_pictures": 7}):
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "v.mp4"
                _make_valid_mp4(video)
                report = render_qc.evaluate_channel_media_qc(video)
        self.assertFalse(
            any("single_picture" in f for f in report["failures"]), report["failures"]
        )


class LuxuryTierMeasuresTheEncodedFileTests(unittest.TestCase):
    """A tier that a real render cannot reach would be the CH3 55/100 bug again.

    These tests build two actual MP4s with ffmpeg -- one that cuts between
    distinct compositions, one that is a single still pushed slowly -- and
    assert the tier separates them. No measurement is mocked.
    """

    @classmethod
    def setUpClass(cls):
        cls.ffmpeg = render_qc._ffmpeg_bin()
        if not cls.ffmpeg:
            raise unittest.SkipTest("ffmpeg unavailable")

    def _render(self, tmp: Path, *, cuts: int, seconds: float) -> Path:
        import subprocess

        out = tmp / (("cut" if cuts else "still") + ".mp4")
        pieces = []
        for index in range(cuts or 1):
            piece = tmp / f"p{index}.mp4"
            lift = 40 + index * 30
            colour = f"0x{lift:02x}{90 + index * 20:02x}{140 - index * 15:02x}"
            # A graded scene: a dark-to-light vertical gradient plus a bright
            # block. A single flat colour would fail the luminance gate for a
            # reason that has nothing to do with editing, so the fixture has to
            # look like a real composed frame.
            gradient = (
                "geq=r='20+200*(Y/H)':g='30+160*(Y/H)':b='60+120*(X/W)'"
            )
            subprocess.run(
                [self.ffmpeg, "-y", "-f", "lavfi",
                 "-i", f"color=c={colour}:s=720x1280:d=2:r=24",
                 "-f", "lavfi", "-i", "sine=f=300:d=2,volume=0.8",
                 "-vf", f"{gradient},drawbox=x={40 + index * 20}:y={100 + index * 30}"
                        f":w=320:h=320:c=0xffffff:t=fill",
                 "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", str(piece)],
                capture_output=True, check=False,
            )
            pieces.append(piece)
        listing = tmp / "list.txt"
        listing.write_text(
            "".join(f"file '{piece}'\n" for piece in pieces), encoding="utf-8")
        subprocess.run(
            [self.ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
             "-t", str(seconds), "-c", "copy", str(out)],
            capture_output=True, check=False,
        )
        return out

    def test_a_single_still_is_not_luxury(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=0, seconds=8)
            report = render_qc.evaluate_luxury_grade(video, min_shots=6)
            self.assertIs(report["ok"], False, report)
            self.assertEqual(report["tier"], "NOT_LUXURY")
            self.assertTrue(
                any("too_few_distinct_pictures" in f for f in report["failures"]),
                report["failures"],
            )

    def test_a_real_edit_with_six_compositions_reaches_luxury(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=8, seconds=16)
            report = render_qc.evaluate_luxury_grade(video, min_shots=6)
            self.assertIs(report["ok"], True, report)
            self.assertEqual(report["tier"], "LUXURY")
            self.assertGreaterEqual(report["measurements"]["distinct_pictures"], 6)

    def test_every_measurement_is_a_real_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=8, seconds=16)
            report = render_qc.evaluate_luxury_grade(video, min_shots=6)
            for key in ("distinct_pictures", "cuts_per_minute", "avg_shot_change",
                        "mean_luminance_range", "mean_colour_spread",
                        "audio_dynamics_db", "duration_seconds"):
                with self.subTest(key=key):
                    self.assertIsInstance(report["measurements"][key], (int, float))
            self.assertGreater(report["measurements"]["samples"], 8)

    def test_unmeasurable_is_reported_as_unmeasured_never_as_luxury(self):
        missing = Path(tempfile.gettempdir()) / "definitely-not-a-render.mp4"
        self.assertEqual(render_qc.evaluate_luxury_grade(missing)["ok"], None)
        self.assertEqual(render_qc.evaluate_luxury_grade(missing)["tier"], "UNMEASURED")
        with mock.patch.object(render_qc, "_ffmpeg_bin", return_value=None):
            self.assertIsNone(render_qc.evaluate_luxury_grade(missing)["ok"])

    def test_channel_media_qc_fails_the_render_when_luxury_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=0, seconds=8)
            lenient = render_qc.evaluate_channel_media_qc(
                video, orientation="vertical", min_duration_sec=4.0,
                max_duration_sec=180.0, min_distinct_pictures=2,
            )
            strict = render_qc.evaluate_channel_media_qc(
                video, orientation="vertical", min_duration_sec=4.0,
                max_duration_sec=180.0, min_distinct_pictures=2, require_luxury=True,
            )
            self.assertEqual(lenient["luxury"], {})
            self.assertFalse(strict["ok"], strict)
            self.assertTrue(
                any(f.startswith("luxury:") for f in strict["failures"]),
                strict["failures"],
            )

    def test_brightness_alone_is_not_picture_variety_for_a_grey_silhouette(self):
        """Pins the bug that made three palettes read as one picture.

        A grey 8x8 downsample throws hue away, so three grades whose only
        difference is colour collapse into a single silhouette. The layout
        palette therefore has to differ in luma as well.
        """
        from scripts import ch3_asset_render_engine as engine

        lumas = []
        for layout, (top, bottom, _a, _b) in engine.CH3_LAYOUT_PALETTES.items():
            luma_top = 0.2126 * top[0] + 0.7152 * top[1] + 0.0722 * top[2]
            luma_bot = 0.2126 * bottom[0] + 0.7152 * bottom[1] + 0.0722 * bottom[2]
            lumas.append((layout, (luma_top + luma_bot) / 2))
        self.assertEqual(len(lumas), 3)
        ordered = sorted(lumas, key=lambda row: row[1])
        self.assertGreater(ordered[1][1] - ordered[0][1], 8.0, ordered)
        self.assertGreater(ordered[2][1] - ordered[1][1], 8.0, ordered)

    # ------------------------------------------------------------------
    # Long-form calibration. The owner's rule is "isse kaam atkega bhi nhi" --
    # the luxury tier must refuse a slideshow *and* be reachable by a real
    # episode. These tests measure both halves on real encoded files.
    # ------------------------------------------------------------------

    def test_long_form_tier_is_measured_and_reports_its_form(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=8, seconds=16)
            report = render_qc.evaluate_luxury_grade(video, form="long_form")
            self.assertEqual(report["form"], "long_form")
            self.assertIn("min_shot_change", report["thresholds"])
            # A short-form clip graded as long form still has to show real
            # pictures; the floors move, the measurement does not disappear.
            self.assertGreaterEqual(report["measurements"]["distinct_pictures"], 1)

    def test_long_form_floors_are_lower_than_short_floors_but_still_real(self):
        self.assertLess(
            render_qc.LUXURY_LONGFORM_MIN_SHOT_CHANGE,
            render_qc.LUXURY_MIN_SHOT_CHANGE,
        )
        self.assertLess(
            render_qc.LUXURY_LONGFORM_MIN_CUTS_PER_MINUTE,
            render_qc.LUXURY_MIN_CUTS_PER_MINUTE,
        )
        self.assertGreaterEqual(render_qc.LUXURY_LONGFORM_MIN_DISTINCT_PICTURES, 10)
        self.assertGreater(render_qc.LUXURY_LONGFORM_MIN_CUTS_PER_MINUTE, 0)

    def test_long_form_tier_raises_the_distinct_picture_floor_to_twelve(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=2, seconds=8)
            report = render_qc.evaluate_luxury_grade(video, min_shots=2, form="long_form")
            self.assertEqual(report["thresholds"]["min_shots"], 12)
            self.assertIs(report["ok"], False, report)
            self.assertTrue(
                any("too_few_distinct_pictures" in f for f in report["failures"]),
                report["failures"],
            )

    def test_a_single_still_is_not_long_form_luxury_either(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=0, seconds=12)
            report = render_qc.evaluate_luxury_grade(video, form="long_form")
            self.assertIs(report["ok"], False, report)
            self.assertEqual(report["tier"], "NOT_LUXURY")
            self.assertTrue(report["failures"])

    def test_channel_media_qc_passes_the_form_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = self._render(Path(tmp), cuts=8, seconds=16)
            report = render_qc.evaluate_channel_media_qc(
                video, orientation="landscape", min_duration_sec=10.0,
                max_duration_sec=180.0, min_distinct_pictures=6,
                require_luxury=True, form="long_form",
            )
            self.assertEqual(report["form"], "long_form")
            self.assertEqual(report["luxury"]["form"], "long_form")


class NextEpisodeSelectionTests(unittest.TestCase):
    """The workflow pinned tb-s01e01 as a literal, forever.

    Once that episode was built the dedup gate refused it on every run --
    `blocked_before_render: true`, `reason: duplicate_script_and_base_image_reuse`
    -- and because a safe block returns 0, CH2 was green every day for five days
    while producing nothing. Eleven more episodes sat in the bank.

    The pin was the bug, not the gate. These pin the selector's honesty instead:
    it never force-renders, never loosens a dedup rule, and names every episode it
    passes over rather than stepping silently past it.
    """

    def _bank(self, root: Path, slugs):
        bank = root / "bank.json"
        bank.write_text(json.dumps({
            "channel": "Toonbaazi", "version": 2,
            "jobs": [{"slug": s} for s in slugs],
        }), encoding="utf-8")
        return bank

    def test_a_missing_bank_is_a_named_failure(self):
        with tempfile.TemporaryDirectory() as td:
            res = runner.select_next_episode(bank_path=Path(td) / "nope.json")
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "episode_bank_unreadable")

    def test_an_empty_bank_is_a_named_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bank = root / "bank.json"
            bank.write_text(json.dumps({"jobs": []}), encoding="utf-8")
            res = runner.select_next_episode(bank_path=bank)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "episode_bank_empty")

    def test_episodes_with_no_render_inputs_are_named_not_skipped(self):
        """The bank lists twelve episodes; only one has a directory on disk.

        Silently stepping over the eleven is how a lane stays green while doing
        nothing, so each one is reported with the reason it was passed over.
        """
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bank = self._bank(root, ["tb-s01e01", "tb-s01e02"])
            episodes = root / "episodes"
            (episodes / "tb-s01e01").mkdir(parents=True)
            res = runner.select_next_episode(
                bank_path=bank, episodes_root=episodes,
                dedup_state_path=root / "dedup.json",
            )
            # tb-s01e01 has a directory and no prior render, so it is legitimately
            # eligible and wins before the scan reaches tb-s01e02. The point of
            # this test is the second half: an episode with no render inputs at
            # all is *named* rather than silently stepped over. Force the scan
            # past the eligible one while the temp tree still exists.
            self.assertEqual(res["episode"], "tb-s01e01")
            with mock.patch.object(runner, "_dedup_report_is_fresh", return_value=False):
                res2 = runner.select_next_episode(
                    bank_path=bank, episodes_root=episodes,
                    dedup_state_path=root / "dedup.json",
                )
        self.assertFalse(res2["ok"])
        reasons = {c["episode"]: c["reason"] for c in res2["considered"]}
        self.assertEqual(reasons["tb-s01e02"], "episode_dir_missing")

    def test_the_first_eligible_episode_in_bank_order_wins(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bank = self._bank(root, ["tb-s01e01", "tb-s01e02"])
            episodes = root / "episodes"
            for slug in ("tb-s01e01", "tb-s01e02"):
                (episodes / slug).mkdir(parents=True)
            verdicts = {
                "tb-s01e01": {"schema": "TELEGRAM_RENDER_DEDUP_V1", "ok": False,
                              "eligible": False,
                              "reason": "duplicate_script_and_base_image_reuse"},
                "tb-s01e02": _eligible_dedup_report(),
            }
            with mock.patch.object(runner.render_dedup, "check_render_eligibility",
                                   side_effect=lambda **kw: verdicts[Path(kw["episode_dir"]).name]):
                res = runner.select_next_episode(
                    bank_path=bank, episodes_root=episodes,
                    dedup_state_path=root / "dedup.json",
                )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["episode"], "tb-s01e02")
        self.assertEqual(res["considered"][0]["episode"], "tb-s01e01")
        self.assertIn("duplicate", res["considered"][0]["reason"])

    def test_a_broken_episode_does_not_stop_the_scan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bank = self._bank(root, ["tb-bad", "tb-good"])
            episodes = root / "episodes"
            for slug in ("tb-bad", "tb-good"):
                (episodes / slug).mkdir(parents=True)

            def fake(**kw):
                if Path(kw["episode_dir"]).name == "tb-bad":
                    raise OSError("disk went away")
                return _eligible_dedup_report()

            with mock.patch.object(runner.render_dedup, "check_render_eligibility", side_effect=fake):
                res = runner.select_next_episode(
                    bank_path=bank, episodes_root=episodes,
                    dedup_state_path=root / "dedup.json",
                )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["episode"], "tb-good")
        self.assertIn("dedup_error_OSError", res["considered"][0]["reason"])


class EpisodeSelectionIsTheDefaultTests(unittest.TestCase):
    """The CLI default was a literal episode slug, and that was the bug.

    `--episode tb-s01e01` pinned CH2 to one episode. Once it was built the dedup
    gate refused it on every subsequent run -- correctly -- and the safe-block
    path returned 0. Five days, green every day, nothing produced, eleven
    episodes unused in the bank. Selecting is the honest default; the dedup gate
    still decides what is eligible.
    """

    def _defaults(self):
        import inspect
        src = inspect.getsource(runner.main)
        return src

    def test_the_episode_default_is_selection_not_a_pin(self):
        src = self._defaults()
        self.assertIn('"--episode", default="auto"', src)
        self.assertNotIn('default="tb-s01e01"', src)

    def test_the_output_name_no_longer_hardcodes_one_episode(self):
        src = self._defaults()
        self.assertNotIn('"tb-s01e01.mp4"', src)
        self.assertIn('"ch2-daily.mp4"', src)

    def test_auto_resolves_through_the_bank_not_a_literal(self):
        src = self._defaults()
        self.assertIn("select_next_episode()", src)
        self.assertIn("episode_selection", src)


class ARequestedEpisodeIsAdvisoryTests(unittest.TestCase):
    """Honouring a stale request literally is what kept the lane green and empty.

    The workflow still passes an explicit slug. While that slug is the episode it
    already built, the dedup gate refuses it every run -- so a runner that obeyed
    the request ended up re-asking the same question forever. The request is now
    advisory: if it is eligible it is honoured, otherwise the runner selects.
    """

    def _main_src(self):
        import inspect
        return inspect.getsource(runner.main)

    def test_an_ineligible_request_falls_through_to_selection(self):
        src = self._main_src()
        self.assertIn("is not eligible", src)
        self.assertIn("selecting the next eligible episode instead", src)

    def test_an_eligible_request_is_still_honoured(self):
        src = self._main_src()
        self.assertIn("eligible: honour the request as-is", src)

    def test_the_request_is_still_checked_by_the_dedup_gate(self):
        # The advisory path must not become a way to bypass dedup: it asks the
        # same gate, with record_blocked=False so a probe does not poison state.
        src = self._main_src()
        self.assertIn("check_render_eligibility", src)
        self.assertIn("record_blocked=False", src)
