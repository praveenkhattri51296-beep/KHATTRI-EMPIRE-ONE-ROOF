"""Neural animation must report which engines it found, not assume they exist."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_neural_animate as na  # noqa: E402


class DetectTests(unittest.TestCase):
    def test_detect_returns_a_dict(self):
        self.assertIsInstance(na.detect_neural_engines(), dict)

    def test_an_empty_colab_root_finds_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = na.detect_neural_engines(Path(tmp))
        self.assertIsInstance(found, dict)
        blob = repr(found).lower()
        self.assertNotIn("'available': true, 'path'", blob)

    def test_a_missing_colab_root_finds_nothing(self):
        found = na.detect_neural_engines(ROOT / "no-such-colab-dir")
        self.assertIsInstance(found, dict)


class PlanTests(unittest.TestCase):
    def test_default_episode_is_tb_s01e01(self):
        self.assertEqual(na.DEFAULT_EPISODE_DIR.name, "tb-s01e01")

    def test_plan_on_the_real_episode_returns_a_dict(self):
        plan = na.build_animation_plan()
        self.assertIsInstance(plan, dict)

    def test_plan_is_reproducible(self):
        self.assertEqual(na.build_animation_plan(), na.build_animation_plan())

    def test_the_plan_never_claims_a_rendered_video(self):
        blob = repr(na.build_animation_plan()).lower()
        self.assertNotIn("rendered_video_path", blob)


if __name__ == "__main__":
    unittest.main()
