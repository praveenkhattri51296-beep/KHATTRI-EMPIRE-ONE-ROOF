"""One 3-word idea -> four pillar packages, zero uploads, zero mixing."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_pillar_package as pkg  # noqa: E402


class InputGateTests(unittest.TestCase):
    def test_exactly_three_words_is_accepted(self):
        doc, reason = pkg.build_package("midnight chai mystery")
        self.assertEqual(reason, "ok")
        self.assertIsNotNone(doc)

    def test_two_words_is_refused(self):
        self.assertEqual(pkg.build_package("chai mystery")[1],
                         "idea_must_be_exactly_3_words got=2")

    def test_four_words_is_refused(self):
        self.assertIn("got=4", pkg.build_package("a b c d")[1])

    def test_non_text_is_refused(self):
        self.assertEqual(pkg.build_package(None)[1], "input_not_text")

    def test_over_200_chars_is_refused(self):
        self.assertEqual(pkg.build_package("x" * 250)[1], "input_too_long")

    def test_hindi_words_are_refused(self):
        self.assertEqual(pkg.build_package("रात की कहानी")[1], "idea_not_english_only")

    def test_extra_spaces_do_not_break_the_count(self):
        self.assertEqual(pkg.build_package("  midnight   chai  mystery  ")[1], "ok")


class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, _ = pkg.build_package("midnight chai mystery")
        cls.by_pillar = {p["pillar"]: p for p in cls.doc["packages"]}

    def test_four_pillars_are_produced(self):
        self.assertEqual(list(self.by_pillar), ["CH1", "CH2", "INSTAGRAM", "FACEBOOK"])

    def test_nothing_is_published(self):
        self.assertFalse(self.doc["publish_authorized"])
        self.assertEqual(self.doc["uploads_performed"], 0)
        self.assertEqual(self.doc["network_calls"], 0)

    def test_ch1_is_english_only(self):
        self.assertTrue(self.by_pillar["CH1"]["rule11_english_only"])
        self.assertEqual(self.by_pillar["CH1"]["language"], "en-US")

    def test_ch2_is_hindi(self):
        self.assertEqual(self.by_pillar["CH2"]["language"], "hi")
        self.assertFalse(self.by_pillar["CH2"]["rule11_english_only"])

    def test_ch2_never_cross_posts_ch1_assets(self):
        self.assertIn("never cross-post CH1 assets", self.by_pillar["CH2"]["cross_promo"])

    def test_instagram_is_vertical(self):
        self.assertIn("1080x1920", self.by_pillar["INSTAGRAM"]["format"])

    def test_facebook_is_dual_format(self):
        self.assertIn("1200x628", self.by_pillar["FACEBOOK"]["format"])

    def test_every_pillar_has_all_required_keys(self):
        required = {"title", "hook", "description", "hashtags", "cta", "format",
                    "thumbnail_text", "pinned_comment", "posting_window", "cross_promo"}
        for pillar, doc in self.by_pillar.items():
            with self.subTest(pillar=pillar):
                self.assertTrue(required.issubset(doc), required - set(doc))

    def test_thumbnail_text_is_at_most_24_chars(self):
        for pillar, doc in self.by_pillar.items():
            with self.subTest(pillar=pillar):
                self.assertLessEqual(len(doc["thumbnail_text"]), 24)

    def test_hashtags_are_capped_at_eight(self):
        for pillar, doc in self.by_pillar.items():
            with self.subTest(pillar=pillar):
                self.assertLessEqual(len(doc["hashtags"]), 8)

    def test_hashtags_are_clean(self):
        import re
        for doc in self.by_pillar.values():
            for tag in doc["hashtags"]:
                with self.subTest(tag=tag):
                    self.assertRegex(tag, r"^#[A-Za-z0-9_]+$")

    def test_hashtags_are_case_insensitively_unique(self):
        tags = [t.lower() for t in self.by_pillar["CH1"]["hashtags"]]
        self.assertEqual(len(tags), len(set(tags)))

    def test_the_multiplier_is_declared(self):
        self.assertEqual(self.doc["multiplier"], "10x")

    def test_the_timestamp_is_utc(self):
        self.assertIn("+00:00", self.doc["generated_utc"])


class HashtagTests(unittest.TestCase):
    def test_punctuation_is_stripped(self):
        self.assertEqual(pkg._hashtags(["mid", "night"], []), ["#mid", "#night"])

    def test_a_tag_of_only_punctuation_is_dropped(self):
        self.assertEqual(pkg._hashtags(["---"], []), [])

    def test_digits_are_allowed(self):
        self.assertEqual(pkg._hashtags(["2026"], []), ["#2026"])


if __name__ == "__main__":
    unittest.main()
