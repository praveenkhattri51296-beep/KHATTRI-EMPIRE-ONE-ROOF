from __future__ import annotations

import ast
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch2_2d_rig_engine as rig2d
from scripts import ch2_3d_blender_rig as rig3d
from scripts import ch2_neural_animate as neural_anim
from scripts import ch2_shorts_extractor as shorts_ext
from scripts import ch2_video_assembler as assembler
from scripts import empire_premium_grade_gate as premium_grade

ROOT = Path(__file__).resolve().parents[1]
EP01_DIR = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
STACK_PATH = ROOT / "toonbaazi" / "production" / "ch2-free-animation-stack.json"
COLAB_NB = ROOT / "toonbaazi" / "colab" / "ch2_free_gpu_studio.ipynb"


def _premium_100_report() -> dict:
    with mock.patch.object(premium_grade, "_evaluate_criterion", return_value=True):
        return premium_grade.evaluate("CH2")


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

    def test_assembler_cli_returns_failure_when_final_render_qc_fails(self) -> None:
        with mock.patch.object(assembler, "render_mp4", return_value={"ok": False, "reason": "qc_failed"}):
            result = assembler.main(["--out", "/tmp/unused-final.mp4"])
        self.assertEqual(result, 1)

    def test_full_assembler_cli_requires_premium_100(self) -> None:
        from scripts import ch2_daily_autopilot

        with (
            mock.patch.object(assembler, "render_mp4", return_value={
                "schema": "CH2_VIDEO_RENDER_RESULT_V3", "ok": True,
            }),
            mock.patch.object(ch2_daily_autopilot, "evaluate_ch2_premium", return_value={
                "ok": False, "score": 85, "verdict": "NOT_PREMIUM_85",
            }) as premium,
        ):
            result = assembler.main(["--out", "/tmp/unused-final.mp4"])
        self.assertEqual(result, 1)
        premium.assert_called_once()
        self.assertIn("render_result", premium.call_args.kwargs)

    def test_full_assembler_cli_accepts_exact_premium_100(self) -> None:
        from scripts import ch2_daily_autopilot

        with (
            mock.patch.object(assembler, "render_mp4", return_value={
                "schema": "CH2_VIDEO_RENDER_RESULT_V3", "ok": True,
            }),
            mock.patch.object(ch2_daily_autopilot, "evaluate_ch2_premium", return_value=_premium_100_report()),
        ):
            result = assembler.main(["--out", "/tmp/unused-final.mp4"])
        self.assertEqual(result, 0)

    def test_assembler_cli_blocks_malformed_renderer_report(self) -> None:
        from scripts import ch2_daily_autopilot

        with (
            mock.patch.object(assembler, "render_mp4", return_value={"ok": 1}),
            mock.patch.object(ch2_daily_autopilot, "evaluate_ch2_premium") as premium,
        ):
            result = assembler.main(["--out", "/tmp/unused-final.mp4"])
        self.assertEqual(result, 1)
        premium.assert_not_called()

    def test_assembler_cli_blocks_if_premium_evaluator_throws(self) -> None:
        from scripts import ch2_daily_autopilot

        with (
            mock.patch.object(assembler, "render_mp4", return_value={"ok": True}),
            mock.patch.object(ch2_daily_autopilot, "evaluate_ch2_premium", side_effect=RuntimeError("invalid report")),
            mock.patch("builtins.print") as output,
        ):
            result = assembler.main(["--out", "/tmp/unused-final.mp4"])
        self.assertEqual(result, 1)
        report = json.loads(output.call_args.args[0])
        self.assertFalse(report["ok"])
        self.assertEqual(report["premium"]["verdict"], "PREMIUM_GATE_EVALUATION_FAILED")

    def test_sample_assembler_cli_requires_separate_channel_media_qc(self) -> None:
        with (
            mock.patch.object(assembler, "render_mp4", return_value={"ok": True}),
            mock.patch.object(assembler.render_qc, "evaluate_channel_media_qc", return_value={
                "ok": True, "failures": ["malformed_success_report"],
            }),
        ):
            result = assembler.main(["--sample-clip", "--out", "/tmp/unused-sample.mp4"])
        self.assertEqual(result, 1)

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
        trigger_cell = next(
            "".join(cell.get("source", []))
            for cell in nb["cells"]
            if cell.get("cell_type") == "code" and "--full-auto" in "".join(cell.get("source", []))
        )
        persist_cell = next(
            "".join(cell.get("source", []))
            for cell in nb["cells"]
            if cell.get("cell_type") == "code" and "render_candidate_ready" in "".join(cell.get("source", []))
        )
        ast.parse(trigger_cell)
        ast.parse(persist_cell)
        self.assertIn("ch2_quality_gate_runner.py", trigger_cell)
        self.assertIn("--neural-engine", trigger_cell)
        self.assertIn("flap2d", trigger_cell)
        self.assertIn("publishing_enabled", trigger_cell)
        self.assertIn("authorizes_publish", trigger_cell)
        self.assertIn("publisher_invoked", trigger_cell)
        self.assertIn("runtime/ch2-autopilot/inbox", trigger_cell)
        self.assertNotIn("chatterbox", trigger_cell.lower())
        self.assertNotIn("ch2_daily_autopilot.py", trigger_cell)
        self.assertNotIn("--dry-run", trigger_cell)
        self.assertIn("render_candidate_ready", persist_cell)
        self.assertLess(persist_cell.index("render_candidate_ready"), persist_cell.index("shutil.copy2"))
        self.assertIn("Publishing OFF", persist_cell)
        self.assertTrue(all(v is False for v in stack["boundaries"].values()))

    def test_render_receipt_hashes_locked_cue_without_rewriting_source(self) -> None:
        import hashlib
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            episode_dir = Path(td) / "tb-s01e01"
            voice_dir = episode_dir / "voice-cues"
            voice_dir.mkdir(parents=True)
            source = voice_dir / "S01-001.wav"
            original = b"locked voice bytes" * 256
            source.write_bytes(original)
            row = assembler._dialogue_cue_source_receipt(
                {
                    "cue_id": "S01-001",
                    "speaker": "ROCKY",
                    "audio_kind": "voice_cue_locked",
                    "rehearsal_tts": False,
                    "src_audio": source,
                },
                episode_dir,
            )
            self.assertEqual(row["source"], "voice_cue_locked")
            self.assertEqual(row["source_path"], "voice-cues/S01-001.wav")
            self.assertEqual(row["source_sha256"], hashlib.sha256(original).hexdigest())
            self.assertEqual(source.read_bytes(), original)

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

    def test_2d_and_3d_rig_engines_and_engine_resolution(self) -> None:
        for cname in ("GOLU", "ROCKY", "KHATTRI", "PROFESSOR"):
            self.assertIn(cname, rig2d.CHARACTER_SPECS)
        pose, emo = rig2d.pick_pose_and_emotion("S01-002", "GOLU", "Democracy kisne on kar di?")
        self.assertEqual((pose, emo), ("palms_up", "shocked"))
        pose2, emo2 = rig2d.pick_pose_and_emotion("S01-003", "KHATTRI", "Kisi ka naam mat dabana.")
        self.assertEqual((pose2, emo2), ("finger_up", "deadpan"))
        pose3, emo3 = rig2d.pick_pose_and_emotion("S02-003", "GOLU", "Upar wali.")
        self.assertEqual((pose3, emo3), ("point_up", "excited"))

        cues = [{"start": 0.0, "end": 0.3, "value": "D"}, {"start": 0.3, "end": 0.6, "value": "F"}]
        self.assertEqual(rig2d.viseme_at_time(cues, 0.15), "D")
        self.assertEqual(rig2d.viseme_at_time(cues, 0.45), "F")
        self.assertEqual(rig2d.viseme_at_time(cues, 0.90), "X")

        cam0 = rig2d.pick_camera_shot(0, "ROCKY", "S01-001")
        cam1 = rig2d.pick_camera_shot(1, "GOLU", "S01-002")
        self.assertEqual(cam0["mode"], "wide_trio")
        self.assertEqual(cam1["mode"], "closeup")
        self.assertEqual(cam1["focus"], "GOLU")

        plan_3d = rig3d.build_3d_scene_plan(
            [
                {
                    "cue_id": "S01-001",
                    "speaker": "ROCKY",
                    "scene": "S01",
                    "duration_seconds": 3.0,
                    "image": "toonbaazi/production/episodes/tb-s01e01/generated-concepts/EP01_S01_A_KEYFRAME.png",
                },
                {
                    "cue_id": "S01-002",
                    "speaker": "GOLU",
                    "scene": "S01",
                    "duration_seconds": 2.5,
                    "image": "toonbaazi/production/episodes/tb-s01e01/generated-concepts/EP01_S01_B_KEYFRAME.png",
                },
            ],
            fps=24,
        )
        self.assertEqual(plan_3d["schema"], "CH2_3D_BLENDER_RIG_PLAN_V1")
        self.assertEqual(plan_3d["total_frames"], 132)
        self.assertEqual(plan_3d["shots"][1]["camera"], "CAM_GOLU")
        self.assertTrue(plan_3d["shots"][0]["image_abs"].endswith("EP01_S01_A_KEYFRAME.png"))

        # Verify V2 2.5D keyframe puppet mesh pins bottom table & preserves 43-image layout
        self.assertLess(rig2d.CHARACTER_ANCHORS["GOLU"][0], rig2d.CHARACTER_ANCHORS["ROCKY"][0])
        self.assertLess(rig2d.CHARACTER_ANCHORS["ROCKY"][0], rig2d.CHARACTER_ANCHORS["KHATTRI"][0])
        self.assertEqual(rig2d.viseme_energy("D"), 1.0)
        self.assertEqual(rig2d.viseme_energy("X"), 0.0)
        quads = rig2d.build_puppet_mesh_quads(
            1920, 1080, speaker="ROCKY", t_sec=0.25, speech_energy=0.9, emotion="amused"
        )
        self.assertEqual(len(quads), 16 * 9)
        # Bottom-most row SW/SE Y stays pinned cleanly at 1080
        self.assertAlmostEqual(quads[-1][1][3], 1080.0, places=3)
        self.assertAlmostEqual(quads[-1][1][5], 1080.0, places=3)

        with mock.patch.object(assembler, "_can_use_rig2d", return_value=True):
            with mock.patch.object(rig3d, "detect_blender_exe", return_value=None):
                self.assertEqual(assembler.resolve_animation_engine("auto"), "rig2d")
                self.assertEqual(assembler.resolve_animation_engine("blender3d"), "rig2d")
                self.assertEqual(assembler.resolve_animation_engine("blender_rig"), "rig2d")
                self.assertEqual(assembler.resolve_animation_engine("keyframes"), "keyframes")
            with mock.patch.object(rig3d, "detect_blender_exe", return_value="/usr/bin/blender"):
                self.assertEqual(assembler.resolve_animation_engine("blender3d"), "blender3d")
                self.assertEqual(assembler.resolve_animation_engine("blender_rig"), "blender_rig")

        plan_rig = rig3d.build_3d_scene_plan(
            [
                {
                    "cue_id": "S01-001",
                    "speaker": "ROCKY",
                    "scene": "S01",
                    "duration_seconds": 3.0,
                    "image": "toonbaazi/production/episodes/tb-s01e01/generated-concepts/EP01_S01_A_KEYFRAME.png",
                }
            ],
            fps=24,
            mode="cutout_rig",
        )
        self.assertEqual(plan_rig["mode"], "cutout_rig")

    def test_neural_animation_plan_and_colab_liveportrait_musetalk_wiring(self) -> None:
        self.assertLess(neural_anim.SPEAKER_FOCUS_BOXES["GOLU"][0], neural_anim.SPEAKER_FOCUS_BOXES["ROCKY"][0])
        self.assertLess(neural_anim.SPEAKER_FOCUS_BOXES["ROCKY"][0], neural_anim.SPEAKER_FOCUS_BOXES["KHATTRI"][0])
        plan = neural_anim.build_animation_plan(EP01_DIR)
        self.assertEqual(plan["schema"], "CH2_NEURAL_ANIMATION_PLAN_V1")
        self.assertGreaterEqual(plan["total_cues"], 40)
        self.assertTrue(all(c["keyframe_exists"] for c in plan["cues"]))
        nb_text = COLAB_NB.read_text(encoding="utf-8")
        self.assertIn("--full-auto", nb_text)
        self.assertIn("--neural-engine", nb_text)
        neural_text = (ROOT / "scripts" / "ch2_neural_animate.py").read_text(encoding="utf-8")
        self.assertIn("LivePortrait", neural_text)
        self.assertIn("MuseTalk", neural_text)
        self.assertIn("lbpcascade_animeface.xml", neural_text)

    def test_expanded_7_to_8_min_100_plus_cuts_flow_and_3d_rig_wiring(self) -> None:
        expanded = assembler.plan_expanded_cuts(EP01_DIR)
        self.assertEqual(expanded["schema"], "CH2_FULL_EPISODE_EXPANDED_FLOW_V1")
        self.assertEqual(expanded["base_images_count"], 43)
        self.assertGreaterEqual(expanded["cut_count"], 100)
        self.assertTrue(expanded["meets_100_plus_cuts"])
        self.assertGreaterEqual(expanded["total_duration_seconds"], 420.0)
        self.assertLessEqual(expanded["total_duration_seconds"], 480.0)
        self.assertTrue(expanded["within_7_to_8_min_target"])

        roles = {c["cut_role"] for c in expanded["cuts"]}
        self.assertTrue({"title_intro", "establish_parallax", "speaker_lipsync", "reaction_pause", "visual_action_push"}.issubset(roles))
        spoken_cuts = [c for c in expanded["cuts"] if c["cut_role"] == "speaker_lipsync"]
        self.assertEqual(len(spoken_cuts), 47)
        moods = {c["lighting_mood"] for c in expanded["cuts"]}
        self.assertTrue({"monsoon_noir_lantern", "warm_cafe_golden", "climax_high_contrast"}.issubset(moods))

        plan_3d = rig3d.build_3d_scene_plan(expanded["cuts"], fps=24, mode="cutout_rig")
        self.assertEqual(len(plan_3d["shots"]), expanded["cut_count"])
        cams = {s["camera"] for s in plan_3d["shots"]}
        self.assertTrue({"CAM_WIDE", "CAM_GOLU", "CAM_ROCKY", "CAM_KHATTRI"}.issubset(cams))
        moves = {s["camera_move"] for s in plan_3d["shots"]}
        self.assertIn("dolly_push_in", moves)
        self.assertIn("dolly_pull_out", moves)

    def test_ch2_shorts_extractor_canon_lock_and_fail_closed_behavior(self) -> None:
        locks = shorts_ext.inspect_shorts_locks()
        self.assertTrue(locks["canon_lock_present"])
        self.assertEqual(locks["series_canon_shorts_rule"], "derived_only_after_finished_episode")
        self.assertTrue(locks["channel_dna_shorts_are_derived"])

        plan = shorts_ext.build_shorts_plan(EP01_DIR)
        self.assertEqual(plan["schema"], "CH2_SHORTS_EXTRACTOR_PLAN_V1")
        self.assertGreaterEqual(plan["shorts_count"], 3)
        for sh in plan["shorts"]:
            self.assertEqual(sh["resolution"], "1080x1920")
            self.assertGreaterEqual(sh["duration_seconds"], 15.0)
            self.assertLessEqual(sh["duration_seconds"], 45.0)
        self.assertIs(plan["honesty_boundaries"]["authorizes_publish"], False)

        res = shorts_ext.extract_shorts(EP01_DIR, Path("/tmp/nonexistent-ep01.mp4"), Path("/tmp/shorts-out"))
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "finished_episode_required_before_shorts")

    def test_blender_uses_smooth_blend_alpha_and_tts_falls_back_to_gtts(self) -> None:
        rig3d_text = (ROOT / "scripts" / "ch2_3d_blender_rig.py").read_text(encoding="utf-8")
        self.assertIn('mat.blend_method = "BLEND"', rig3d_text)
        self.assertNotIn('mat.blend_method = "HASHED"', rig3d_text)

        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            def _fake_gtts(text: str, out_mp3: Path, *, lang: str = "hi") -> bool:
                out_mp3.write_bytes(b"ID3" + b"\x00" * 128)
                return True
            with mock.patch.object(assembler, "_synthesize_edge_tts", side_effect=RuntimeError("403")):
                with mock.patch.object(assembler, "_synthesize_gtts", side_effect=_fake_gtts):
                    aud, is_reh, kind = assembler._resolve_cue_audio(
                        EP01_DIR, "S01-002", "GOLU", "Democracy kisne on kar di?", td_path, "t0", rehearsal_tts=True
                    )
            self.assertIsNotNone(aud)
            self.assertTrue(is_reh)
            self.assertEqual(kind, "rehearsal_tts_gtts_fallback")

    def test_every_shot_uses_its_own_existing_keyframe(self):
        """A shot must not collapse onto one fallback still.

        All 42 shots had a matching EP01_<SHOT>_KEYFRAME.png on disk, but the plan
        only read keyframes named by an owner selection file, so every shot fell
        back to the single trio still. The episode then looked like one frozen
        image with moving audio -- which is exactly the "ghatiya" output the owner
        rejected. Each real file must be picked up; a missing one must still fall
        back rather than invent a path.
        """
        plan = assembler.build_render_plan(EP01_DIR)
        shots = [e for e in plan["shots"] if e["shot_id"] != "TITLE-CARD"]
        images = {e["image"] for e in shots}
        self.assertEqual(len(images), len(shots), "two shots share one image")
        for entry in shots:
            self.assertTrue((ROOT / entry["image"]).is_file(), entry["image"])
            self.assertIn(entry["shot_id"].replace("-", "_"), entry["image"])

    def test_a_shot_without_a_keyframe_still_falls_back(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            ep = Path(td)
            (ep / "generated-concepts").mkdir()
            (ep / "active-animatic-plan.json").write_text(json.dumps({
                "episode": "fixture", "shots": [{"id": "S99-Z", "start": 0, "end": 4}],
            }))
            plan = assembler.build_render_plan(ep)
            self.assertTrue(plan["shots"])
            self.assertTrue(plan["shots"][0]["image"].endswith("CHAR_TRIO_V4_OWNER_PICK.png"))


    def test_a_real_rendered_cut_passes_technical_qc(self):
        """The plan is only half the proof; a cut has to survive ffmpeg and QC.

        This renders one real shot from the episode through the same Ken Burns
        filter the assembler uses, then runs the technical QC over it. If the
        motion filter or the encoder settings ever stop producing a valid,
        moving, properly sized clip, this fails instead of shipping.
        """
        import shutil
        import subprocess
        import tempfile
        from scripts import ch2_render_technical_qc as qc

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            try:
                import imageio_ffmpeg
                ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                self.skipTest("no ffmpeg available")
        plan = assembler.build_render_plan(EP01_DIR)
        shot = next(e for e in plan["shots"] if e["shot_id"] not in ("TITLE-CARD",))
        image = ROOT / shot["image"]
        self.assertTrue(image.is_file(), image)
        duration = min(float(shot["duration_seconds"]), 3.0)
        filt = assembler._ken_burns_filter("zoom_in_slow", max(2, int(duration * 30)),
                                           1920, 1080, 30, duration)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "cut.mp4"
            done = subprocess.run([
                ffmpeg, "-y", "-loop", "1", "-i", str(image),
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-vf", filt, "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-400:])
            report = qc.evaluate_video(out, min_duration_sec=1, max_duration_sec=600)
        self.assertIs(report["ok"], True, report.get("failures"))
        self.assertEqual(report["probe"]["width"], 1920)
        self.assertEqual(report["probe"]["height"], 1080)



if __name__ == "__main__":
    unittest.main()


class SourceVarietyVerdictTests(unittest.TestCase):
    """The plan must state whether an episode is varied, not leave it implied.

    base_images_count and cut_count were already computed but nothing said whether
    the ratio was acceptable, so an episode built from a handful of stills
    repeated across many cuts looked identical to a properly varied one. CH1
    shipped that exact failure into production: one image pushed across the frame
    for whole minutes, scoring 100/100 because the premium gate weights presence
    rather than variety.
    """

    def _variety(self, image_count, cut_count):
        images_per_cut = round(image_count / cut_count, 3) if cut_count else 0.0
        return {"reuse_suspected": bool(cut_count > 2 and images_per_cut < 0.5),
                "images_per_cut": images_per_cut}

    def test_one_image_per_cut_is_not_reuse(self):
        self.assertFalse(self._variety(100, 100)["reuse_suspected"])

    def test_a_few_stills_across_a_long_episode_is_reuse(self):
        verdict = self._variety(10, 120)
        self.assertTrue(verdict["reuse_suspected"])
        self.assertLess(verdict["images_per_cut"], 0.5)

    def test_a_short_plan_is_not_judged(self):
        # Two cuts cannot demonstrate reuse; flagging them would be noise.
        self.assertFalse(self._variety(1, 2)["reuse_suspected"])

    def test_the_assembler_actually_emits_the_verdict(self):
        import inspect
        from scripts import ch2_video_assembler as assembler
        source = inspect.getsource(assembler)
        self.assertIn('"source_variety"', source)
        self.assertIn("reuse_suspected", source)


class SampleSceneVarietyTests(unittest.TestCase):
    """A single image pushed across the frame must not pass CH2's sample QC.

    `evaluate_channel_media_qc` compares mean luma difference between frames.
    A slow camera push over one photograph changes a great many pixels, so it
    measures *better* motion than a real cut-driven edit. Measured on a
    15-second clip of one still with only a Ken Burns push: motion 2.921
    (floor 0.75), scene_diversity 13.254 (floor 1.2), depth_contrast 50.141
    (floor 10) -- a clean pass for a slideshow.

    This pins the replacement question against real encoded frames.
    """

    @classmethod
    def setUpClass(cls):
        import imageio_ffmpeg
        cls.ff = imageio_ffmpeg.get_ffmpeg_exe()
        cls.tmp = Path(tempfile.mkdtemp(prefix="ch2-scene-variety-"))
        assembler.render_qc._ffmpeg_bin = lambda: cls.ff

    def _encode(self, name, *, source, vf, seconds=12):
        import subprocess
        out = self.tmp / name
        subprocess.run(
            [self.ff, "-y", *source,
             "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
             "-t", str(seconds), "-vf", vf,
             "-c:v", "libx264", "-crf", "23", "-c:a", "aac", "-shortest", str(out)],
            capture_output=True, check=True, timeout=300,
        )
        return out

    def _still(self, name, colour):
        import subprocess
        path = self.tmp / name
        subprocess.run(
            [self.ff, "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=1080x1920:d=1",
             "-frames:v", "1", str(path)],
            capture_output=True, check=True, timeout=120,
        )
        return path

    def test_one_picture_zoomed_for_the_whole_clip_is_one_picture(self):
        import subprocess
        detail = self.tmp / "detail.png"
        subprocess.run(
            [self.ff, "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920",
             "-frames:v", "1", str(detail)],
            capture_output=True, check=True, timeout=120,
        )
        video = self._encode(
            "single.mp4", source=["-loop", "1", "-i", str(detail)],
            vf="scale=720:1280,zoompan=z='1.0+0.10*on/145':d=1:s=720x1280:fps=12",
        )
        result = assembler._distinct_pictures(video)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["distinct_pictures"], 1, result)

    def test_several_pictures_clear_the_gate(self):
        colours = ["0x2a4a6a", "0x8a2a2a", "0xd8d0b0", "0x103040", "0xa86a1a"]
        stills = [self._still(f"c{i}.png", c) for i, c in enumerate(colours)]
        listing = self.tmp / "list.txt"
        listing.write_text(
            "".join(f"file '{s}'\nduration 2.4\n" for s in stills) + f"file '{stills[-1]}'\n",
            encoding="utf-8",
        )
        video = self._encode(
            "five.mp4",
            source=["-f", "concat", "-safe", "0", "-i", str(listing)],
            vf="scale=720:1280,fps=12",
        )
        result = assembler._distinct_pictures(video)
        self.assertTrue(result["ok"], result)
        self.assertGreaterEqual(result["distinct_pictures"], 3, result)

    def test_channel_media_qc_now_catches_the_single_picture(self):
        """The cross-channel gate itself must refuse a one-picture video.

        This test used to assert the opposite: that `evaluate_channel_media_qc`
        passed a single zoomed still, which is why the assembler had to add its
        own picture count. But that left every *other* caller of the gate --
        CH1 publish, CH3 publish, Facebook publish -- protected only by whatever
        their own assembler happened to check. The gate now counts pictures, so
        the protection is at the one place every publisher already goes through,
        and this pins it there.
        """
        import subprocess
        detail = self.tmp / "regress.png"
        subprocess.run(
            [self.ff, "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920",
             "-frames:v", "1", str(detail)],
            capture_output=True, check=True, timeout=120,
        )
        # Landscape 1280x720 so the resolution floor is not what fails: the
        # point of this test is that the *motion* checks pass a single picture.
        video = self._encode(
            "regress.mp4", source=["-loop", "1", "-i", str(detail)],
            vf="scale=1280:720,zoompan=z='1.0+0.10*on/145':d=1:s=1280x720:fps=12",
            seconds=10,
        )
        qc = assembler.render_qc.evaluate_channel_media_qc(
            video, orientation="landscape", min_duration_sec=5.0, max_duration_sec=60.0
        )
        self.assertFalse(assembler.render_qc.report_is_clean(qc))
        self.assertTrue(
            any("single_picture_video" in f for f in qc["failures"]), qc["failures"]
        )
        # The old numeric checks still pass on this clip; only the picture count
        # catches it. If that ever stops being true the failure above gets a
        # second, cheaper reason and this assertion is what tells us.
        self.assertTrue(qc["motion_and_depth"]["interframe_motion_variance"] > 0.75)

    def test_a_genuinely_varied_clip_still_passes_the_gate(self):
        """The new check must not be a blanket refusal.

        A gate that fails everything is as useless as one that passes
        everything, so this builds a real multi-picture clip and requires the
        whole channel QC -- picture count included -- to come back clean.
        """
        colours = ["0x2a4a6a", "0x8a2a2a", "0xd8d0b0", "0x103040", "0xa86a1a"]
        stills = [self._still(f"v{i}.png", c) for i, c in enumerate(colours)]
        listing = self.tmp / "varied.txt"
        listing.write_text(
            "".join(f"file '{s}'\nduration 2.4\n" for s in stills) + f"file '{stills[-1]}'\n",
            encoding="utf-8",
        )
        video = self._encode(
            "varied.mp4",
            source=["-f", "concat", "-safe", "0", "-i", str(listing)],
            vf="scale=1280:720,fps=12",
        )
        qc = assembler.render_qc.evaluate_channel_media_qc(
            video, orientation="landscape", min_duration_sec=5.0, max_duration_sec=60.0
        )
        self.assertGreaterEqual(qc["picture_variety"].get("distinct_pictures", 0), 3, qc)
        self.assertFalse(
            any("single_picture_video" in f for f in qc["failures"]), qc["failures"]
        )

    def test_an_unmeasurable_clip_is_not_condemned_as_a_slideshow(self):
        """"Could not measure" must never be reported as "one picture".

        count_distinct_pictures returns ok=None when ffmpeg is missing. Treating
        that as zero pictures would fail every clip on a runner without ffmpeg
        and look like a quality bug rather than an environment one -- and the
        gate already fails a missing ffmpeg loudly for its own reasons.
        """
        from unittest import mock
        with mock.patch.object(assembler.render_qc, "_ffmpeg_bin", return_value=None):
            result = assembler.render_qc.count_distinct_pictures(Path("whatever.mp4"))
        self.assertIsNone(result["ok"])
        self.assertEqual(result["reason"], "ffmpeg_unavailable")


class EditorialFallbackWithoutQueryTests(unittest.TestCase):
    """A scene with no editorial_query must still get a real photograph.

    NASA/Wikimedia used to run only when the caller passed editorial_query, and
    the CH1 renderer never does -- its specs carry a prompt and a seed. So when
    Pollinations was unreachable, every scene fell through to a procedural plate
    that drew one dark gradient with a jittered spotlight: five scenes hashed as
    five distinct images while differing by at most 10.17 on an 8x8 luma
    comparison. The viewer saw one picture; the evidence said five.

    These tests use the real fetch function with the network stubbed, so the
    routing decision is exercised without depending on any remote host.
    """

    def setUp(self):
        from scripts import empire_studio_assets as studio
        import tempfile
        self.studio = studio
        self.tmp = Path(tempfile.mkdtemp(prefix="editorial-fallback-"))

    def _spec(self):
        return self.tmp / "scene.png"

    def test_a_real_photo_is_used_when_pollinations_fails(self):
        calls = []
        with mock.patch.object(self.studio, "_fetch_pollinations_image", return_value=None), \
             mock.patch.object(self.studio, "_fetch_wikimedia_image",
                               side_effect=lambda q, timeout=15.0, variant=0: (calls.append(q), b"x" * 20_000)[1]), \
             mock.patch.object(self.studio, "_validate_and_fit_image", return_value=True):
            result = self.studio.fetch_cinematic_visual(
                "lone silhouette under a streetlight in a rainy alley, noir", self._spec()
            )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["source"], "wikimedia_commons")
        self.assertEqual(len(calls), 1)
        # The query must be a subject phrase, not the styling vocabulary.
        self.assertIn("silhouette", calls[0])
        self.assertNotIn("noir", calls[0])

    def test_nasa_is_not_asked_without_an_editorial_query(self):
        """NASA's corpus is space science; a noir prompt would return nonsense."""
        with mock.patch.object(self.studio, "_fetch_pollinations_image", return_value=None), \
             mock.patch.object(self.studio, "_fetch_nasa_image") as nasa, \
             mock.patch.object(self.studio, "_fetch_wikimedia_image", return_value=None), \
             mock.patch.object(self.studio, "_validate_and_fit_image", return_value=True):
            self.studio.fetch_cinematic_visual("a dark alley at night", self._spec())
        nasa.assert_not_called()

    def test_an_explicit_editorial_query_is_still_honoured_and_nasa_first(self):
        with mock.patch.object(self.studio, "_fetch_pollinations_image", return_value=None), \
             mock.patch.object(self.studio, "_fetch_nasa_image", return_value=b"x" * 20_000) as nasa, \
             mock.patch.object(self.studio, "_validate_and_fit_image", return_value=True):
            result = self.studio.fetch_cinematic_visual(
                "nebula", self._spec(), editorial_query="orion nebula"
            )
        self.assertEqual(result["source"], "nasa_images")
        nasa.assert_called_once_with("orion nebula")

    def test_everything_failing_still_reports_honestly(self):
        with mock.patch.object(self.studio, "_fetch_pollinations_image", return_value=None), \
             mock.patch.object(self.studio, "_fetch_wikimedia_image", return_value=None):
            result = self.studio.fetch_cinematic_visual("dark alley", self._spec())
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "remote_visual_unavailable")

    def test_the_search_phrase_drops_style_words_and_keeps_the_subject(self):
        phrase = self.studio._search_phrase_from_prompt(
            "chess pieces isolated in dramatic overhead spotlight surrounded by "
            "darkness, strategic manipulation mood"
        )
        self.assertIn("chess", phrase)
        for style in ("isolated", "dramatic", "darkness", "mood"):
            self.assertNotIn(style, phrase.split())


class CachedImageValidationTests(unittest.TestCase):
    """A cached frame must be re-checked, not trusted on file size.

    The disk cache short-circuited on `st_size > 10_000` alone. Any plate above
    10 KB was served forever, so a scene that fell back to a synthetic image
    once kept it even after the fetch path was fixed -- and the synthetic plates
    are all comfortably over the limit. Size says nothing about whether the
    picture is usable.

    These build real PNGs and run the real validator.
    """

    def setUp(self):
        from scripts import empire_studio_assets as studio
        import tempfile
        self.studio = studio
        self.tmp = Path(tempfile.mkdtemp(prefix="cache-valid-"))

    def _write(self, name, *, size, colour=None, noise=False):
        from PIL import Image
        img = Image.new("RGB", size, colour or (0, 0, 0))
        if noise:
            import random
            rnd = random.Random(1234)
            px = img.load()
            for x in range(size[0]):
                for y in range(size[1]):
                    v = rnd.randint(0, 255)
                    px[x, y] = (v, v, v)
        path = self.tmp / name
        img.save(path, format="PNG")
        return path

    def test_a_flat_plate_is_not_reused(self):
        """No contrast means no photograph, whatever the file size.

        A flat gradient compresses to a small PNG, so this deliberately does not
        assert on file size -- the point is that the validator asks about the
        pixels, which is what the old size-only cache check never did.
        """
        path = self._write("flat.png", size=(640, 360), colour=(10, 10, 12))
        self.assertFalse(self.studio._cached_image_is_usable(path))

    def test_a_tiny_image_is_not_reused(self):
        path = self._write("tiny.png", size=(200, 200), noise=True)
        self.assertFalse(self.studio._cached_image_is_usable(path))

    def test_a_real_photograph_is_reused(self):
        path = self._write("real.png", size=(640, 360), noise=True)
        self.assertTrue(self.studio._cached_image_is_usable(path))

    def test_a_corrupt_file_is_not_reused(self):
        path = self.tmp / "corrupt.png"
        path.write_bytes(b"x" * 20_000)
        self.assertFalse(self.studio._cached_image_is_usable(path))

    def test_fetch_discards_an_unusable_cache_entry_and_fetches_again(self):
        """End of the old bug: a bad cached plate blocked every future fetch."""
        bad = self._write("scene.png", size=(640, 360), colour=(10, 10, 12))
        self.assertTrue(bad.is_file())
        self.assertFalse(self.studio._cached_image_is_usable(bad))
        refreshed = self._write("fresh.png", size=(640, 360), noise=True)
        fetched = []

        def _fake_pollinations(*_a, **_kw):
            fetched.append(1)
            return refreshed.read_bytes()

        with mock.patch.object(self.studio, "_fetch_pollinations_image", _fake_pollinations), \
             mock.patch.object(self.studio, "_fetch_wikimedia_image", return_value=None):
            result = self.studio.fetch_cinematic_visual("a dark alley", bad)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["source"], "pollinations_flux")
        self.assertEqual(len(fetched), 1)
        # and the replacement is a usable image
        self.assertTrue(self.studio._cached_image_is_usable(bad))


class SearchPhraseVariesTests(unittest.TestCase):
    """The search phrase must come from the clause that varies, not the fixed one.

    The CH1 renderer builds each scene as
    `"{backdrop}, dark psychology visual metaphor for: {topic}"`, where the
    backdrop is one of eight fixed strings. Taking the first clause meant every
    scene in a video searched for the same backdrop, got the same photograph
    back, and the render encoded that one picture for its whole runtime.

    Measured before the fix: five scenes, five successful Wikimedia fetches, one
    distinct image hash. That is the slideshow, and it happened even though the
    network, the download validator and the gate were all working.
    """

    def setUp(self):
        from scripts import empire_studio_assets as studio
        self.studio = studio

    def test_the_topic_clause_is_preferred_over_the_fixed_backdrop(self):
        phrase = self.studio._search_phrase_from_prompt(
            "chess pieces isolated in dramatic overhead spotlight, "
            "dark psychology visual metaphor for: why gaslighting works"
        )
        self.assertIn("gaslighting", phrase)
        self.assertNotIn("chess", phrase)

    def test_style_only_clauses_are_skipped(self):
        phrase = self.studio._search_phrase_from_prompt(
            "a dark room, moody noir cinematography chiaroscuro, "
            "visual metaphor for: why breadcrumbing keeps you hooked"
        )
        self.assertIn("breadcrumbing", phrase)

    def test_different_topics_produce_different_phrases(self):
        a = self.studio._search_phrase_from_prompt(
            "same backdrop line, dark psychology visual metaphor for: topic alpha here"
        )
        b = self.studio._search_phrase_from_prompt(
            "same backdrop line, dark psychology visual metaphor for: topic beta here"
        )
        self.assertNotEqual(a, b)

    def test_a_prompt_with_no_topic_clause_still_returns_something(self):
        phrase = self.studio._search_phrase_from_prompt("chess pieces on a table")
        self.assertTrue(phrase)
        self.assertIn("chess", phrase)

    def test_variant_rotates_which_result_is_taken(self):
        """Stable search results must not mean the same photo every scene.

        Search ordering is deterministic, so asking the same phrase five times
        returns the same top hit five times. `variant` shifts which candidate is
        taken, and this asserts that the shift actually reaches the download.
        """
        from unittest import mock
        import io
        import json as _json
        from PIL import Image

        def _png():
            # Above the 12 KB floor the fetcher enforces; a flat PNG is a few KB
            # and would be rejected for size, not for rotation.
            import random
            buf = io.BytesIO()
            img = Image.new("RGB", (800, 600))
            px = img.load()
            rnd = random.Random(4242)
            for x in range(800):
                for y in range(0, 600, 2):
                    v = rnd.randint(0, 255)
                    px[x, y] = (v, v // 2, 90)
                    px[x, y + 1] = (v, v // 3, 40)
            img.save(buf, "PNG")
            return buf.getvalue()

        page_doc = {"query": {"pages": {
            key: {"imageinfo": [{"mime": "image/png",
                                 "thumburl": f"https://example.invalid/{key}.png"}]}
            for key in ("1", "2", "3")
        }}}
        downloads: list = []

        class _Resp:
            def __init__(self, payload):
                self._payload = payload

            def read(self, n=None):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def _fake_urlopen(req, timeout=None, **kw):
            url = getattr(req, "full_url", str(req))
            if "api.php" in url:
                return _Resp(_json.dumps(page_doc).encode())
            downloads.append(url)
            return _Resp(_png())

        import urllib.request as _ur
        with mock.patch.object(_ur, "urlopen", _fake_urlopen):
            first = self.studio._fetch_wikimedia_image("some subject", variant=0)
            second = self.studio._fetch_wikimedia_image("some subject", variant=1)

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(len(downloads), 2, downloads)
        self.assertNotEqual(downloads[0], downloads[1], downloads)
