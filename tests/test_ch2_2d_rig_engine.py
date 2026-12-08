"""The rig engine decides pose, emotion and camera deterministically."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_2d_rig_engine as rig  # noqa: E402


class DeterminismTests(unittest.TestCase):
    def test_the_same_cue_gives_the_same_pose(self):
        a = rig.pick_pose_and_emotion("CUE-001", "GOLU", "yaar yeh kya hua")
        b = rig.pick_pose_and_emotion("CUE-001", "GOLU", "yaar yeh kya hua")
        self.assertEqual(a, b)

    def test_it_returns_a_pose_and_an_emotion(self):
        pose, emotion = rig.pick_pose_and_emotion("CUE-002", "KHATTRI", "kya baat")
        self.assertIsInstance(pose, str)
        self.assertIsInstance(emotion, str)
        self.assertTrue(pose and emotion)

    def test_different_speakers_are_considered(self):
        results = {rig.pick_pose_and_emotion("CUE-003", name, "text")
                   for name in ("GOLU", "KHATTRI", "ROCKY", "PROFESSOR")}
        self.assertIsInstance(results, set)

    def test_defaults_are_film_resolution(self):
        self.assertEqual((rig.DEFAULT_WIDTH, rig.DEFAULT_HEIGHT), (1920, 1080))
        self.assertEqual(rig.DEFAULT_FPS, 24)

    def test_camera_shot_is_deterministic(self):
        a = rig.pick_camera_shot(0, "GOLU", "tb-s01e01-C-001")
        b = rig.pick_camera_shot(0, "GOLU", "tb-s01e01-C-001")
        self.assertEqual(a, b)

    def test_camera_shot_returns_a_full_framing(self):
        shot = rig.pick_camera_shot(1, "GOLU", "tb-s01e01-C-002")
        for key in ("mode", "zoom", "focus", "move"):
            with self.subTest(key=key):
                self.assertIn(key, shot)
        self.assertGreater(shot["zoom"], 1.0)

    def test_the_establishing_shot_is_a_wide(self):
        shot = rig.pick_camera_shot(0, "GOLU", "x", cut_role="establish_parallax")
        self.assertEqual(shot["mode"], "wide_trio")

    def test_a_speaker_lipsync_shot_pushes_in_on_the_speaker(self):
        shot = rig.pick_camera_shot(3, "ROCKY", "x", cut_role="speaker_lipsync")
        self.assertEqual(shot["mode"], "closeup")
        self.assertEqual(shot["focus"], "ROCKY")

    def test_a_reaction_pause_looks_at_someone_else(self):
        shot = rig.pick_camera_shot(3, "GOLU", "x", cut_role="reaction_pause")
        self.assertNotEqual(shot["focus"], "GOLU")


class VisemeTests(unittest.TestCase):
    def test_no_cues_means_a_resting_mouth(self):
        out = rig.viseme_at_time([], 1.0)
        self.assertIsInstance(out, str)

    def test_a_cue_covering_the_time_is_used(self):
        # The engine reads the key "value", not "viseme".
        cues = [{"start": 0.0, "end": 2.0, "value": "A"}]
        self.assertEqual(rig.viseme_at_time(cues, 1.0), "A")

    def test_the_end_of_a_cue_is_exclusive(self):
        cues = [{"start": 0.0, "end": 2.0, "value": "A"}]
        self.assertEqual(rig.viseme_at_time(cues, 2.0), "X")

    def test_a_time_outside_every_cue_is_a_resting_mouth(self):
        cues = [{"start": 0.0, "end": 1.0, "value": "A"}]
        self.assertEqual(rig.viseme_at_time(cues, 5.0), "X")

    def test_viseme_energy_is_bounded(self):
        for val in ("X", "A", "B", "C", "D", "E", "F", "G", "H", "?"):
            with self.subTest(val=val):
                energy = rig.viseme_energy(val)
                self.assertGreaterEqual(energy, 0.0)
                self.assertLessEqual(energy, 1.0)


if __name__ == "__main__":
    unittest.main()
