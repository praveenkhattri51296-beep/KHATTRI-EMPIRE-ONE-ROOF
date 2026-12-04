from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch2_video_assembler as assembler

ROOT = Path(__file__).resolve().parents[1]
EP01_DIR = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
STACK_PATH = ROOT / "toonbaazi" / "production" / "ch2-free-animation-stack.json"


class Ch2VideoAssemblerTests(unittest.TestCase):
    def test_full_plan_covers_42_shots_510_seconds_and_owner_keyframes(self) -> None:
        plan = assembler.build_render_plan(EP01_DIR, sample_clip=False)
        self.assertEqual(plan["schema"], "CH2_VIDEO_ASSEMBLER_PLAN_V2")
        self.assertEqual(plan["shot_count"], 42)
        self.assertEqual(plan["total_duration_seconds"], 510)
        self.assertEqual(plan["owner_keyframe_hits"], 7)
        self.assertGreaterEqual(plan["audio_sample_hits"], 1)
        self.assertIs(plan["honesty_boundaries"]["authorizes_publish"], False)
        self.assertIs(plan["honesty_boundaries"]["claims_full_frame_by_frame_animation"], False)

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

    def test_free_animation_stack_locks_commercial_safe_tiers_and_rejects_noncommercial(self) -> None:
        stack = json.loads(STACK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(stack["version"], 2)
        rejected_names = {row["name"] for row in stack["rejected_tools"]}
        self.assertIn("Wav2Lip", rejected_names)
        self.assertTrue(any("Open-Higgsfield" in name for name in rejected_names))
        tier2_repos = {row["repo"] for row in stack["tiers"]["tier_2_free_2d_frame_by_frame_and_studio"]}
        self.assertIn("blender/blender", tier2_repos)
        self.assertIn("DanielSWolf/rhubarb-lip-sync", tier2_repos)
        self.assertIn("opentoonz/opentoonz", tier2_repos)
        tier3_repos = {row["repo"] for row in stack["tiers"]["tier_3_free_gpu_ai_lipsync_and_interpolation"]}
        self.assertIn("TMElyralab/MuseTalk", tier3_repos)
        self.assertIn("nihui/rife-ncnn-vulkan", tier3_repos)
        self.assertTrue(all(v is False for v in stack["boundaries"].values()))


if __name__ == "__main__":
    unittest.main()
