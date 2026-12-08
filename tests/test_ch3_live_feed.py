"""CH3 live feed: cleaning must not invent text and must bound its length."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch3_live_feed as feed  # noqa: E402


class CleanTextTests(unittest.TestCase):
    def test_tags_are_stripped(self):
        self.assertEqual(feed._clean_text("<p>hello</p>"), "hello")

    def test_entities_and_whitespace_collapse(self):
        out = feed._clean_text("<b>a</b>\n\n   b\t\tc")
        self.assertEqual(out, "a b c")

    def test_length_is_bounded(self):
        self.assertEqual(len(feed._clean_text("x" * 5000, max_len=40)), 40)

    def test_empty_input_stays_empty(self):
        for raw in ("", "   ", "<br/>"):
            with self.subTest(raw=raw):
                self.assertEqual(feed._clean_text(raw), "")

    def test_it_never_invents_text(self):
        self.assertEqual(feed._clean_text("only real words"), "only real words")


class PathTests(unittest.TestCase):
    def test_state_paths_point_inside_the_repo(self):
        for rel in (feed.ROTATION_STATE_REL, feed.SIGNALS_REL,
                    feed.VOICE_IDENTITY_REL, feed.DAILY_DRAFT_REL):
            with self.subTest(rel=str(rel)):
                self.assertFalse(str(rel).startswith("/"), "must be repo-relative")
                self.assertNotIn("..", str(rel))


if __name__ == "__main__":
    unittest.main()
