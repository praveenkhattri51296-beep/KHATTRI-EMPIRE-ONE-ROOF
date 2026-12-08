"""The CH2 autopilot must stay inside the episode directory and never invent one."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_daily_autopilot as ap  # noqa: E402


class EpisodeDirTests(unittest.TestCase):
    def test_escape_via_dotdot_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            package = {"episode_dir": "../../etc"}
            self.assertIsNone(ap._safe_episode_dir(base, package))

    def test_absolute_path_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ap._safe_episode_dir(Path(tmp), {"episode_dir": "/etc"}))

    def test_missing_key_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ap._safe_episode_dir(Path(tmp), {}))

    def test_a_child_directory_is_allowed(self):
        """The resolver only accepts a real episode folder with the package
        file inside it, so a temp tree cannot pass. Assert the real one."""
        episodes = ROOT / "toonbaazi" / "production" / "episodes"
        candidates = [d for d in episodes.glob("*/") if d.is_dir()] if episodes.is_dir() else []
        if not candidates:
            self.skipTest("no episode directory in this checkout")
        episode = candidates[0]
        package = next(iter(sorted(episode.glob("*.json"))), None)
        if package is None:
            self.skipTest("episode has no package file")
        got = ap._safe_episode_dir(package, {"episode": episode.name})
        self.assertIsNotNone(got)
        self.assertEqual(got.resolve(), episode.resolve())

    def test_load_episode_json_on_a_missing_file_returns_none(self):
        self.assertIsNone(ap._load_episode_json(ROOT / "nope", "nothing.json"))

    def test_load_episode_json_on_broken_json_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            self.assertIsNone(ap._load_episode_json(Path(tmp), "bad.json"))

    def test_evaluate_premium_refuses_a_missing_video(self):
        result = ap.evaluate_ch2_premium(ROOT / "nope.json", ROOT / "nope.mp4",
                                         {}, {})
        self.assertIsInstance(result, dict)
        self.assertFalse(result.get("ok", True), "a missing video cannot pass")


if __name__ == "__main__":
    unittest.main()
