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

            with (
                mock.patch.object(qg_runner.assembler, "render_mp4", return_value={"ok": True, "voice_sources": ["voice_cue_locked"]}),
                mock.patch.object(qg_runner.tech_qc, "evaluate_strict_quality_gate", side_effect=[bad_qc, good_qc]),
                mock.patch.object(qg_runner, "_apply_auto_fix", return_value=(True, "re_normalized_audio_loudnorm_-14lufs", {"engine": "rig2d", "fps": 24})),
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
            self.assertEqual(res["attempts"], 2)
            self.assertIn("re_normalized_audio_loudnorm_-14lufs", res["heal_actions"])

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

    def test_all_active_cron_workflows_pass_ci_contract_audit(self) -> None:
        audit = updater.audit_ci_and_state_contracts()
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["ch1_protected_intact"])


if __name__ == "__main__":
    unittest.main()
