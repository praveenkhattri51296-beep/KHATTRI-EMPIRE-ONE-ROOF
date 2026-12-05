from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch2_video_assembler as assembler

ROOT = Path(__file__).resolve().parents[1]
EP01_DIR = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
STACK_PATH = ROOT / "toonbaazi" / "production" / "ch2-free-animation-stack.json"
COLAB_NB = ROOT / "toonbaazi" / "colab" / "ch2_free_gpu_studio.ipynb"


class Ch2VideoAssemblerTests(unittest.TestCase):
    def test_full_plan_includes_title_card_and_42_shots(self) -> None:
        plan = assembler.build_render_plan(EP01_DIR, sample_clip=False)
        self.assertEqual(plan["schema"], "CH2_VIDEO_ASSEMBLER_PLAN_V3")
        self.assertTrue(plan["title_card_present"])
        self.assertEqual(plan["shot_count"], 43)
        self.assertEqual(plan["total_duration_seconds"], 513)
        self.assertEqual(plan["owner_keyframe_hits"], 43)
        self.assertGreaterEqual(plan["audio_sample_hits"], 1)
        self.assertIs(plan["honesty_boundaries"]["authorizes_publish"], False)

    def test_sample_clip_plan_caps_around_35_seconds_with_dialogue_and_audio(self) -> None:
        plan = assembler.build_render_plan(EP01_DIR, sample_clip=True)
        self.assertTrue(plan["sample_clip_mode"])
        self.assertEqual(plan["total_duration_seconds"], 35)
        self.assertGreaterEqual(plan["owner_keyframe_hits"], 3)
        first_shot = plan["shots"][0]
        self.assertEqual(first_shot["dialogue_lines"][0]["speaker"], "ROCKY")
        self.assertTrue(str(first_shot["audio_sample"]).endswith("S01-001.mp3"))

    def test_render_fails_closed_without_ffmpeg(self) -> None:
        with mock.patch.object(assembler, "_ffmpeg_exe", return_value=None):
            res = assembler.render_mp4(EP01_DIR, Path("/tmp/unused-ep01.mp4"), sample_clip=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "ffmpeg_binary_not_installed_in_environment")
        self.assertIs(res["honesty_boundaries"]["authorizes_publish"], False)

    def test_free_animation_stack_v3_and_colab_gpu_notebook_exist(self) -> None:
        stack = json.loads(STACK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(stack["version"], 3)
        rejected_names = {row["name"] for row in stack["rejected_tools"]}
        self.assertIn("Wav2Lip", rejected_names)
        self.assertTrue(any("Open-Higgsfield" in name for name in rejected_names))
        tier3_repos = {row["repo"] for row in stack["tiers"]["tier_3_free_gpu_ai_lipsync_tts_and_60fps"]}
        self.assertIn("TMElyralab/MuseTalk", tier3_repos)
        self.assertIn("KwaiVGI/LivePortrait", tier3_repos)
        self.assertIn("resemble-ai/chatterbox", tier3_repos)
        self.assertIn("nihui/rife-ncnn-vulkan", tier3_repos)
        self.assertTrue(COLAB_NB.is_file())
        nb = json.loads(COLAB_NB.read_text(encoding="utf-8"))
        self.assertEqual(nb["metadata"]["colab"]["gpuType"], "T4")
        self.assertTrue(all(v is False for v in stack["boundaries"].values()))

    def test_v5_cinema_filter_avoids_mid_episode_black_fades_and_keeps_consistent_hindi_voices(self) -> None:
        mid_vf = assembler._ken_burns_filter("zoom_in_slow", 90, 1920, 1080, 30, 3.0, is_first=False, is_last=False)
        self.assertNotIn("fade=", mid_vf)
        self.assertIn("flags=lanczos", mid_vf)
        first_vf = assembler._ken_burns_filter("zoom_in_slow", 90, 1920, 1080, 30, 3.0, is_first=True, is_last=False)
        self.assertIn("fade=t=in", first_vf)
        self.assertNotIn("fade=t=out", first_vf)
        # Distinct character profiles all use Hindi neural voice (never English robot)
        pitches = {assembler.REHEARSAL_VOICE_PROFILES[s]["pitch"] for s in ("ROCKY", "GOLU", "KHATTRI")}
        self.assertEqual(len(pitches), 3)
        for spk in ("ROCKY", "GOLU", "KHATTRI", "PROFESSOR"):
            self.assertEqual(assembler.REHEARSAL_VOICE_PROFILES[spk]["voice"], "hi-IN-MadhurNeural")


if __name__ == "__main__":
    unittest.main()
