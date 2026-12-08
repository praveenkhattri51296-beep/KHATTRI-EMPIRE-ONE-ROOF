"""Instagram/Facebook prep: hashtags must be clean, capped and de-duplicated."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_igfb_prep as p  # noqa: E402


class HashtagTests(unittest.TestCase):
    def test_it_returns_hashed_tags(self):
        tags = p._clean_hashtags(["toonbaazi"], [])
        self.assertEqual(tags, ["#toonbaazi"])

    def test_punctuation_is_stripped(self):
        self.assertEqual(p._clean_hashtags(["hello, world!"], []), ["#helloworld"])

    def test_duplicates_are_case_insensitive(self):
        self.assertEqual(p._clean_hashtags(["Meme", "meme", "MEME"], []), ["#Meme"])

    def test_the_cap_is_honoured(self):
        many = [f"tag{i}" for i in range(100)]
        self.assertLessEqual(len(p._clean_hashtags(many, [])), p.MAX_HASHTAGS)

    def test_a_leading_digit_is_currently_accepted(self):
        """The gate accepts [A-Za-z0-9_]+ so 123abc passes. Recorded as-is:
        if a stricter rule is ever wanted, this test is the one to change."""
        self.assertEqual(p._clean_hashtags(["123abc"], []), ["#123abc"])

    def test_empty_input_makes_no_tags(self):
        self.assertEqual(p._clean_hashtags([], []), [])

    def test_a_dash_becomes_a_word_glue_not_a_tag_break(self):
        self.assertEqual(p._clean_hashtags(["khattri-empire"], []), ["#khattriempire"])


class SpecTests(unittest.TestCase):
    def test_the_spec_carries_the_owner_go_flag(self):
        spec = p._instagram_spec(["meme"], "pyaar")
        self.assertIn("OWNER", spec["go_flag"])
        self.assertIn("INSTAGRAM", spec["go_flag"])

    def test_the_reel_is_vertical(self):
        spec = p._instagram_spec(["meme"], "pyaar")
        reel = spec["formats"][0]
        self.assertEqual((reel["width"], reel["height"]), (1080, 1920))
        self.assertEqual(reel["aspect"], "9:16")

    def test_the_hook_uses_the_topic_verbatim(self):
        spec = p._instagram_spec([], "dhokha")
        self.assertIn("dhokha", spec["hook"])

    def test_extra_platform_tags_are_always_present(self):
        tags = p._instagram_spec([], "x")["hashtags"]
        for expected in ("#Reels", "#Story", "#Daily", "#Viral"):
            with self.subTest(expected=expected):
                self.assertIn(expected, tags)

    def test_the_hook_does_not_truncate_a_long_topic(self):
        """The hook is a template, not a clamp: a long topic is passed through
        rather than silently cut, so the copywriter still sees the real text."""
        spec = p._instagram_spec([], "x" * 200)
        self.assertIn("x" * 200, spec["hook"])


class PathTests(unittest.TestCase):
    def test_path_clean_and_problem_agree_on_a_normal_path(self):
        self.assertIsNone(p.path_problem("ch1/still.jpg"))
        self.assertEqual(p.clean_path_arg(" ch1/still.jpg "), "ch1/still.jpg")


if __name__ == "__main__":
    unittest.main()
