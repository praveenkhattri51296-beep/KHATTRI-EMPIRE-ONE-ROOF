from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import (
    ch2_quality_gate_runner as qg_runner,
    ch2_render_technical_qc as tech_qc,
    ch2_telegram_clip_gate as clip_gate,
    empire_auto_updater as updater,
    empire_event_notifier as notifier,
    telegram_render_dedup as render_dedup,
)

ROOT = Path(__file__).resolve().parents[1]


def _box(box_type: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def _make_valid_mp4(path: Path, salt: bytes = b"\x00") -> None:
    ftyp = _box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2avc1mp41")
    moov = _box(b"moov", b"\x00" * 64)
    mdat = _box(b"mdat", salt * 1024)
    path.write_bytes(ftyp + moov + mdat)


def _premium_100_report() -> dict:
    premium_gate = qg_runner.daily_autopilot.premium_gate
    with mock.patch.object(premium_gate, "_evaluate_criterion", return_value=True):
        return premium_gate.evaluate("CH2")


def _luxury_pass(*_args, **_kwargs) -> dict:
    """The encoded-file luxury tier, stubbed to a measured PASS.

    These tests are about the runner's branching, not about pixels; the real
    measurement is covered in tests/test_ch2_render_technical_qc.py and in the
    Facebook integration test, both of which drive real ffmpeg.
    """
    return {
        "schema": "LUXURY_GRADE_V1",
        "form": "long_form",
        "tier": "LUXURY",
        "ok": True,
        "measurements": {"distinct_pictures": 24, "cuts_per_minute": 6.0},
        "thresholds": {},
        "failures": [],
    }


class Ch2AutonomyDedupStrictQcTests(unittest.TestCase):
    def test_ch2_visual_style_locked_autonomy_unlocked_and_sample_loop_disabled(self) -> None:
        style_lock = json.loads((ROOT / "toonbaazi" / "visual-style-lock.json").read_text(encoding="utf-8"))
        self.assertTrue(style_lock["visual_style_locked"])
        self.assertFalse(style_lock["sample_preview_loop_enabled"])
        self.assertEqual(style_lock["keyframes_count"], 43)

        self.assertTrue(clip_gate.autonomy_unlocked())
        self.assertFalse(clip_gate.sample_preview_loop_enabled())
        ok = clip_gate.request_clip_approval(
            "123456:ABCdef_1234567890",
            "123456",
            clip_sha256="b" * 64,
            episode="tb-s01e01",
            clip_seconds=35,
            drive_or_file_reference="sample.mp4",
            force_sample=False,
        )
        self.assertFalse(ok)

    def test_render_dedup_hard_blocks_duplicate_sha256_and_same_base_image_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            state_path = tmp / "dedup.json"
            clip_state = tmp / "clips.json"
            clip_state.write_text(json.dumps({"version": 1, "requests": {}}), encoding="utf-8")

            draft1 = tmp / "draft1.json"
            draft1.write_text(
                json.dumps({"topic_id": "t1", "title": "Ep1", "shots": [{"image_prompt": "cafe"}]}),
                encoding="utf-8",
            )
            vid1 = tmp / "v1.mp4"
            _make_valid_mp4(vid1, b"\x01")

            r1 = render_dedup.check_render_eligibility(
                channel="ch3", video_path=vid1, draft_path=draft1, state_path=state_path, clip_approvals_path=clip_state
            )
            self.assertTrue(r1["ok"])
            render_dedup.record_sent_render(channel="ch3", video_path=vid1, draft_path=draft1, state_path=state_path)

            # Exact same video sha256 blocked
            r_dup_sha = render_dedup.check_render_eligibility(
                channel="ch3", video_path=vid1, draft_path=draft1, state_path=state_path, clip_approvals_path=clip_state
            )
            self.assertFalse(r_dup_sha["ok"])
            self.assertEqual(r_dup_sha["reason"], "duplicate_video_sha256")

            # New MP4 bytes, but SAME script & base image -> hard blocked
            vid2 = tmp / "v2.mp4"
            _make_valid_mp4(vid2, b"\x02")
            r_reuse = render_dedup.check_render_eligibility(
                channel="ch3", video_path=vid2, draft_path=draft1, state_path=state_path, clip_approvals_path=clip_state
            )
            self.assertFalse(r_reuse["ok"])
            self.assertEqual(r_reuse["reason"], "duplicate_script_and_base_image_reuse")

            # Different topic ID but exact same base shots -> hard blocked
            draft_same_base = tmp / "draft2.json"
            draft_same_base.write_text(
                json.dumps({"topic_id": "t2", "title": "Ep2", "shots": [{"image_prompt": "cafe"}]}),
                encoding="utf-8",
            )
            r_base_reuse = render_dedup.check_render_eligibility(
                channel="ch3", video_path=vid2, draft_path=draft_same_base, state_path=state_path, clip_approvals_path=clip_state
            )
            self.assertFalse(r_base_reuse["ok"])
            self.assertEqual(r_base_reuse["reason"], "same_base_image_reuse_blocked")

    def test_strict_quality_gate_blocks_low_audio_low_motion_and_missing_lipsync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ep_dir = tmp / "ep"
            ep_dir.mkdir()
            (ep_dir / "active-dialogue-cues.json").write_text(
                json.dumps({"cues": [{"id": "S01-001", "speaker": "ROCKY", "dialogue": "Kya scene hai?"}]}),
                encoding="utf-8",
            )
            vid = tmp / "ep.mp4"
            _make_valid_mp4(vid)
            fake_probe = {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
                "format": {"duration": "440.0"},
            }
            with (
                mock.patch.object(tech_qc, "_run_ffprobe", return_value=fake_probe),
                mock.patch.object(tech_qc, "_ffmpeg_bin", return_value="/usr/bin/ffmpeg"),
                mock.patch.object(tech_qc, "_measure_audio_stats", return_value={"mean_volume_db": -55.0, "max_volume_db": -30.0}),
                mock.patch.object(
                    tech_qc,
                    "_measure_video_motion_and_depth",
                    return_value={
                        "sampled_frames": 4,
                        "interframe_motion_variance": 0.2,
                        "avg_interframe_motion": 0.1,
                        "scene_diversity_variance": 0.5,
                        "depth_contrast_std": 5.0,
                    },
                ),
            ):
                rep = tech_qc.evaluate_strict_quality_gate(
                    vid, episode_dir=ep_dir, require_neural_lipsync=True
                )
            self.assertFalse(rep["ok"])
            joined = " ".join(rep["failures"])
            self.assertIn("audio_mean_too_quiet", joined)
            self.assertIn("low_motion_variance", joined)
            self.assertIn("low_scene_diversity", joined)
            self.assertIn("low_depth_contrast", joined)
            self.assertIn("missing_neural_lipsync", joined)

    def test_quality_gate_runner_autofixes_quiet_audio_and_blocks_on_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_mp4 = tmp / "ep01.mp4"
            _make_valid_mp4(out_mp4)
            dedup_path = tmp / "dedup.json"
            state_path = tmp / "runner_state.json"

            bad_qc = {"ok": False, "failures": ["audio_mean_too_quiet:-45.0dB<-32.0dB"]}
            good_qc = {"ok": True, "failures": []}

            premium_pass = _premium_100_report()
            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True, "voice_sources": ["voice_cue_locked"]}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", side_effect=[bad_qc, good_qc]),
                mock.patch.object(qg_runner.tech_qc, "evaluate_luxury_grade", side_effect=_luxury_pass),
                mock.patch.object(qg_runner, "_apply_auto_fix", return_value=(True, "re_normalized_audio_loudnorm_-14lufs", {"engine": "rig2d", "fps": 24})),
                mock.patch.object(qg_runner.daily_autopilot, "evaluate_ch2_premium", return_value=premium_pass),
            ):
                res = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=out_mp4,
                    allow_same_base_reuse=False,
                    state_path=state_path,
                    dedup_state_path=dedup_path,
                )
            self.assertTrue(res["ok"])
            self.assertTrue(res["telegram_allowed"])
            self.assertTrue(res["premium"]["ok"])
            self.assertEqual(res["attempts"], 2)
            self.assertIn("re_normalized_audio_loudnorm_-14lufs", res["heal_actions"])

    def test_quality_runner_uses_only_supported_renderer_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            renderer = mock.create_autospec(
                qg_runner.assembler.render_mp4,
                return_value={"ok": False, "reason": "fixture render failure"},
            )
            result = None
            with mock.patch.object(qg_runner.assembler, "render_mp4", new=renderer):
                result = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=tmp / "candidate.mp4",
                    allow_same_base_reuse=True,
                    max_retries=0,
                    state_path=tmp / "runner.json",
                )
            self.assertFalse(result["ok"])
            self.assertEqual(renderer.call_count, 1)
            self.assertNotIn("expanded", renderer.call_args.kwargs)
            self.assertIs(renderer.call_args.kwargs["rehearsal_tts"], False)

    def test_d14_pre_render_gate_blocks_all_animation_and_render_work(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch.object(qg_runner, "_d14_preflight", return_value={
                    "ok": False, "blocked_gates": ["rights_clearance"], "gates": {},
                }),
                mock.patch.object(qg_runner.neural_animate, "build_animation_plan") as plan,
                mock.patch.object(qg_runner.neural_animate, "animate_episode") as animate,
                mock.patch.object(qg_runner, "run_fresh_episode_with_quality_gate") as render,
            ):
                result = qg_runner.run_d14_full_auto_pipeline(
                    episode="tb-s01e01", out_mp4=Path(td) / "candidate.mp4"
                )
            self.assertFalse(result["ok"])
            self.assertEqual(result["stage"], "pre_render_gates")
            self.assertFalse(result["render_started"])
            self.assertFalse(result["neural_animation_started"])
            self.assertFalse(result["publishing_enabled"])
            self.assertFalse(result["authorizes_publish"])
            plan.assert_not_called()
            animate.assert_not_called()
            render.assert_not_called()

    def test_d14_full_auto_chains_neural_then_strict_renderer_without_bypass(self) -> None:
        plan_report = {
            "schema": "CH2_NEURAL_ANIMATION_PLAN_V1",
            "total_cues": 2,
            "ready_voice_cues": 2,
            "cues": [{"keyframe_exists": True}, {"keyframe_exists": True}],
        }
        neural_report = {"ok": True, "mode": "flap2d", "animated_count": 2, "skipped_count": 0}
        renderer = mock.Mock(return_value={"ok": True, "telegram_allowed": True, "stage": "qc_passed_ready"})
        with (
            mock.patch.object(qg_runner, "_d14_preflight", return_value={"ok": True, "blocked_gates": [], "gates": {}}),
            mock.patch.object(qg_runner.neural_animate, "build_animation_plan", return_value=plan_report),
            mock.patch.object(qg_runner.neural_animate, "animate_episode", return_value=neural_report) as animate,
            mock.patch.object(qg_runner, "run_fresh_episode_with_quality_gate", new=renderer),
        ):
            result = qg_runner.run_d14_full_auto_pipeline(
                episode="tb-s01e01",
                out_mp4=Path("runtime/ch2-autopilot/inbox/d14-test.mp4"),
                render_engine="auto",
                neural_engine="flap2d",
            )
        self.assertTrue(result["ok"])
        self.assertTrue(result["render_candidate_ready"])
        self.assertFalse(result["telegram_allowed"])
        self.assertFalse(result["authorizes_publish"])
        self.assertFalse(result["publishing_enabled"])
        self.assertEqual(animate.call_args.kwargs["engine"], "flap2d")
        self.assertTrue(renderer.call_args.kwargs["require_neural_lipsync"])
        self.assertFalse(renderer.call_args.kwargs["allow_same_base_reuse"])
        self.assertEqual(
            result["engine_chain"][-3:],
            [
                "ch2_video_assembler_with_rig2d_or_blender3d",
                "strict_render_qc_and_premium_100_gate",
                "measured_long_form_luxury_tier",
            ],
        )
        # The pipeline asks for the measured luxury tier, not just the strict gate.
        self.assertTrue(renderer.call_args.kwargs["require_luxury"])

    def test_d14_neural_partial_coverage_blocks_assembler(self) -> None:
        plan_report = {
            "schema": "CH2_NEURAL_ANIMATION_PLAN_V1",
            "total_cues": 2,
            "ready_voice_cues": 2,
            "cues": [{"keyframe_exists": True}, {"keyframe_exists": True}],
        }
        with (
            mock.patch.object(qg_runner, "_d14_preflight", return_value={"ok": True, "blocked_gates": [], "gates": {}}),
            mock.patch.object(qg_runner.neural_animate, "build_animation_plan", return_value=plan_report),
            mock.patch.object(qg_runner.neural_animate, "animate_episode", return_value={
                "ok": True, "mode": "flap2d", "animated_count": 1, "skipped_count": 1,
            }),
            mock.patch.object(qg_runner, "run_fresh_episode_with_quality_gate") as render,
        ):
            result = qg_runner.run_d14_full_auto_pipeline(
                episode="tb-s01e01", out_mp4=Path("runtime/ch2-autopilot/inbox/d14-partial.mp4")
            )
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "neural_animation")
        self.assertFalse(result["render_started"])
        render.assert_not_called()

    def test_quality_runner_malformed_renderer_qc_and_dedup_reports_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)

            for name, dedup_payload in (("missing_dedup", None), ("truncated_dedup", {"ok": True})):
                with self.subTest(name=name):
                    with mock.patch.object(
                        qg_runner.render_dedup,
                        "check_render_eligibility",
                        return_value=dedup_payload,
                    ):
                        dedup_result = qg_runner.run_fresh_episode_with_quality_gate(
                            episode="tb-s01e01",
                            out_mp4=tmp / f"{name}.mp4",
                            state_path=tmp / f"{name}.json",
                        )
                    self.assertFalse(dedup_result["ok"])
                    self.assertFalse(dedup_result["telegram_allowed"])
                    self.assertEqual(dedup_result["reason"], "dedup_report_invalid_or_blocked")

            for name, qc_report in (("malformed_qc", None), ("inconsistent_qc", {"ok": True, "failures": ["bad"]})):
                with self.subTest(name=name):
                    with (
                        mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True}),
                        mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", return_value=qc_report),
                        mock.patch.object(qg_runner.tech_qc, "evaluate_luxury_grade", side_effect=_luxury_pass),
                    ):
                        result = qg_runner.run_fresh_episode_with_quality_gate(
                            episode="tb-s01e01",
                            out_mp4=tmp / f"{name}.mp4",
                            allow_same_base_reuse=True,
                            max_retries=0,
                            state_path=tmp / f"{name}.json",
                        )
                    self.assertFalse(result["ok"])
                    self.assertFalse(result["telegram_allowed"])
                    self.assertEqual(result["stage"], "strict_quality_gate_failed")

            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value=None),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate") as strict_qc,
            ):
                render_result = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=tmp / "malformed-render.mp4",
                    allow_same_base_reuse=True,
                    max_retries=0,
                    state_path=tmp / "malformed-render.json",
                )
            self.assertFalse(render_result["ok"])
            self.assertFalse(render_result["telegram_allowed"])
            self.assertIn("renderer_report_invalid", " ".join(render_result["failures"]))
            strict_qc.assert_not_called()

    def test_quality_gate_runner_blocks_malformed_premium_100_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_mp4 = tmp / "ep01.mp4"
            _make_valid_mp4(out_mp4)
            malformed = {"ok": True, "score": 100, "verdict": "PREMIUM_100", "breakdown": 47}
            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", return_value={
                    "ok": True, "failures": [], "sha256": "a" * 64,
                }),
                mock.patch.object(qg_runner.tech_qc, "evaluate_luxury_grade", side_effect=_luxury_pass),
                mock.patch.object(qg_runner.daily_autopilot, "evaluate_ch2_premium", return_value=malformed),
            ):
                result = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=out_mp4,
                    allow_same_base_reuse=True,
                    state_path=tmp / "runner_state.json",
                )
            self.assertFalse(result["ok"])
            self.assertFalse(result["telegram_allowed"])
            self.assertEqual(result["stage"], "premium_gate")

    def test_quality_gate_runner_blocks_telegram_when_premium_is_below_100(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_mp4 = tmp / "ep01.mp4"
            _make_valid_mp4(out_mp4)
            state_path = tmp / "runner_state.json"
            premium_fail = {"ok": False, "score": 85, "verdict": "NOT_PREMIUM_85", "breakdown": []}
            render_result = {
                "ok": True,
                "cues_rendered": 47,
                "voice_sources": ["voice_cue_locked"] * 47,
                "rehearsal_tts_used": False,
            }
            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value=render_result),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", return_value={"ok": True, "failures": []}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_luxury_grade", side_effect=_luxury_pass),
                mock.patch.object(qg_runner.daily_autopilot, "evaluate_ch2_premium", return_value=premium_fail),
            ):
                result = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=out_mp4,
                    allow_same_base_reuse=True,
                    state_path=state_path,
                )
            self.assertFalse(result["ok"])
            self.assertFalse(result["telegram_allowed"])
            self.assertEqual(result["stage"], "premium_gate")
            self.assertEqual(result["premium"]["score"], 85)

    def test_empire_event_notifier_deduplicates_repeat_telegram_messages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dedup_path = Path(td) / "ev-dedup.json"
            with (
                mock.patch.object(notifier, "send_telegram", return_value={"sent": True}) as m_tg,
                mock.patch.object(notifier, "send_gmail", return_value={"sent": False}),
            ):
                r1 = notifier.notify_event(
                    lane="CH3",
                    event="Short Published",
                    summary="Ep 1 done",
                    status="OK",
                    dedup_state_path=dedup_path,
                )
                r2 = notifier.notify_event(
                    lane="CH3",
                    event="Short Published",
                    summary="Ep 1 done",
                    status="OK",
                    dedup_state_path=dedup_path,
                )
            self.assertFalse(r1["deduplicated"])
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(m_tg.call_count, 1)

    def test_d14_workflow_is_one_trigger_and_has_no_publisher_wiring(self) -> None:
        workflow = (ROOT / ".github/workflows/ch2-daily-produce.yml").read_text(encoding="utf-8")
        self.assertIn("--full-auto", workflow)
        self.assertIn("ch2_quality_gate_runner.py", workflow)
        self.assertNotIn("ch2_daily_autopilot.py", workflow)
        self.assertNotIn("ch2_youtube_publish.py", workflow)
        self.assertNotIn("CH2_YT_CREDENTIALS", workflow)
        self.assertNotIn("CH2_YT_TOKENS_MAIN", workflow)
        self.assertNotIn("dry_run == false", workflow)

    def test_ch2_lane_is_never_green_without_a_render_candidate(self) -> None:
        """`exit 0` must mean a real candidate, and a refusal must be red.

        The lane used to `exit 0` whenever the stage was a pre-render gate, which
        is honest for missing owner evidence -- but the same shape let a premium
        gate refuse every render for days while the job stayed green. A finished
        render that is then refused has to fail loudly, and a zero exit with no
        candidate has to fail too.
        """
        workflow = (ROOT / ".github/workflows/ch2-daily-produce.yml").read_text(encoding="utf-8")
        self.assertIn('stage" = "premium_gate"', workflow)
        self.assertIn('stage" = "strict_quality_gate_failed"', workflow)
        self.assertIn('stage" = "post_render_dedup"', workflow)
        self.assertIn("This is a quality failure, not a safe block.", workflow)
        self.assertIn('stage" != "render_candidate_ready"', workflow)
        self.assertIn("exited 0 without a render candidate", workflow)
        # The two genuinely safe blocks stay safe blocks.
        self.assertIn('stage" = "pre_render_gates"', workflow)
        self.assertIn('stage" = "neural_animation_preflight"', workflow)

    def test_all_active_cron_workflows_pass_ci_contract_audit(self) -> None:
        audit = updater.audit_ci_and_state_contracts()
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["ch1_protected_intact"])

    def test_luxury_refusal_is_a_quality_failure_not_a_pass(self) -> None:
        """A measured flat render must block, and say so with real numbers."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_mp4 = tmp / "ep01.mp4"
            _make_valid_mp4(out_mp4)
            flat = {
                "schema": "LUXURY_GRADE_V1",
                "form": "long_form",
                "tier": "NOT_LUXURY",
                "ok": False,
                "measurements": {"distinct_pictures": 1, "cuts_per_minute": 0.0},
                "thresholds": {},
                "failures": ["too_few_distinct_pictures:1<12", "edit_too_slow:0.0/min<2.0/min"],
            }
            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", return_value={"ok": True, "failures": []}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_luxury_grade", return_value=flat),
                mock.patch.object(qg_runner.daily_autopilot, "evaluate_ch2_premium", return_value=_premium_100_report()),
            ):
                res = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=out_mp4,
                    allow_same_base_reuse=True,
                    max_retries=0,
                    state_path=tmp / "state.json",
                )
            self.assertFalse(res["ok"])
            self.assertFalse(res["telegram_allowed"])
            self.assertEqual(res["stage"], "strict_quality_gate_failed")
            joined = " ".join(res["failures"])
            self.assertIn("luxury:too_few_distinct_pictures", joined)
            self.assertEqual(res["qc"]["luxury"]["tier"], "NOT_LUXURY")

    def test_luxury_tier_is_asked_for_the_long_form_calibration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_mp4 = tmp / "ep01.mp4"
            _make_valid_mp4(out_mp4)
            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", return_value={"ok": True, "failures": []}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_luxury_grade", side_effect=_luxury_pass) as luxury,
                mock.patch.object(qg_runner.daily_autopilot, "evaluate_ch2_premium", return_value=_premium_100_report()),
            ):
                qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=out_mp4,
                    allow_same_base_reuse=True,
                    max_retries=0,
                    state_path=tmp / "state.json",
                )
            self.assertEqual(luxury.call_args.kwargs["form"], "long_form")
            self.assertEqual(
                luxury.call_args.kwargs["min_shots"],
                qg_runner.tech_qc.LUXURY_LONGFORM_MIN_DISTINCT_PICTURES,
            )
            self.assertEqual(luxury.call_args.args[0], out_mp4)

    def test_unmeasured_luxury_is_blocked_never_assumed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_mp4 = tmp / "ep01.mp4"
            _make_valid_mp4(out_mp4)
            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", return_value={"ok": True, "failures": []}),
                mock.patch.object(
                    qg_runner.tech_qc, "evaluate_luxury_grade",
                    return_value={"ok": None, "reason": "ffmpeg_unavailable", "tier": "UNMEASURED"},
                ),
            ):
                res = qg_runner.run_fresh_episode_with_quality_gate(
                    episode="tb-s01e01",
                    out_mp4=out_mp4,
                    allow_same_base_reuse=True,
                    max_retries=0,
                    state_path=tmp / "state.json",
                )
            self.assertFalse(res["ok"])
            self.assertIn("luxury_unmeasured:ffmpeg_unavailable", " ".join(res["failures"]))


if __name__ == "__main__":
    unittest.main()
