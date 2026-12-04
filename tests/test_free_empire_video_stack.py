from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FreeEmpireVideoStackTests(unittest.TestCase):
    def test_empire_video_stack_covers_all_five_channels_with_no_publish_authority(self) -> None:
        stack_path = ROOT / "config" / "free-empire-video-stack.json"
        self.assertTrue(stack_path.is_file())
        data = json.loads(stack_path.read_text(encoding="utf-8"))
        channels = data["channels"]
        for key in (
            "CH1_unfortunately_human",
            "CH2_toonbaazi",
            "CH3_shorts",
            "Instagram_reels",
            "Facebook_native",
        ):
            self.assertIn(key, channels)
            self.assertTrue(channels[key]["upgrades_wired"])
        self.assertIs(data["boundaries"]["authorizes_publish"], False)

    def test_empire_colab_notebook_valid_json_and_t4_gpu(self) -> None:
        nb_path = ROOT / "colab" / "empire_free_gpu_studio.ipynb"
        self.assertTrue(nb_path.is_file())
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["metadata"]["colab"]["gpuType"], "T4")
        self.assertGreaterEqual(len(nb["cells"]), 3)


if __name__ == "__main__":
    unittest.main()
