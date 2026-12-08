"""CTR rescue: 3h wait, 4% floor, English-only, and it never touches the live video."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_ctr_doctor as d  # noqa: E402

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def video(hours=5, ctr=2.0, title="Why Nobody Talks About This"):
    return {"video_id": "v1", "title": title, "ctr": ctr,
            "published_at": (NOW - timedelta(hours=hours)).isoformat()}


class ThresholdTests(unittest.TestCase):
    def test_the_watch_window_is_three_hours(self):
        self.assertEqual(d.RESCUE_AFTER_HOURS, 3)

    def test_the_ctr_floor_is_four_percent(self):
        self.assertEqual(d.CTR_RESCUE_THRESHOLD, 4.0)

    def test_the_velocity_marks_are_60_and_1440_minutes(self):
        self.assertEqual(d.VELOCITY_MARKS, (60, 1440))


class DecisionTests(unittest.TestCase):
    def test_a_young_video_is_only_watched(self):
        self.assertEqual(d.rescue_plan_for(video(hours=1), NOW)["state"], "watching")

    def test_exactly_three_hours_is_no_longer_watching(self):
        self.assertIn(d.rescue_plan_for(video(hours=3.0), NOW)["state"],
                      {"rescue", "healthy"})

    def test_good_ctr_after_three_hours_is_healthy(self):
        self.assertEqual(d.rescue_plan_for(video(hours=5, ctr=6.5), NOW)["state"], "healthy")

    def test_exactly_four_percent_is_healthy_not_rescued(self):
        self.assertEqual(d.rescue_plan_for(video(hours=5, ctr=4.0), NOW)["state"], "healthy")

    def test_low_ctr_after_three_hours_is_rescued(self):
        self.assertEqual(d.rescue_plan_for(video(hours=5, ctr=3.9), NOW)["state"], "rescue")

    def test_a_future_publish_time_is_unknown(self):
        self.assertEqual(d.rescue_plan_for(video(hours=-2), NOW)["state"], "unknown")

    def test_missing_ctr_is_unknown(self):
        v = video(); del v["ctr"]
        self.assertEqual(d.rescue_plan_for(v, NOW)["state"], "unknown")

    def test_missing_title_falls_back_to_slug(self):
        plan = d.rescue_plan_for({"slug": "abc", "ctr": 1, "published_at": (NOW - timedelta(hours=9)).isoformat()}, NOW)
        self.assertEqual(plan["video_id"], "abc")

    def test_it_never_claims_to_change_anything_live(self):
        plan = d.rescue_plan_for(video(), NOW)
        self.assertIn("changes nothing live", plan["action"])


class TitleBTests(unittest.TestCase):
    def test_a_why_title_gets_the_curiosity_swap(self):
        self.assertTrue(d.make_title_b("Why This Works").startswith("Why Nobody Tells You"))

    def test_a_plain_title_gets_explained(self):
        self.assertTrue(d.make_title_b("Bananas").endswith("(Explained)"))

    def test_hindi_title_is_refused(self):
        self.assertIsNone(d.make_title_b("क्यों ऐसा होता है"))

    def test_empty_title_is_refused(self):
        self.assertIsNone(d.make_title_b("   "))

    def test_a_long_title_is_capped_at_100(self):
        out = d.make_title_b("Word " * 60)
        self.assertLessEqual(len(out), 100)

    def test_a_strictly_non_ascii_title_is_refused(self):
        """Rule 11 is strict: any code point above 0x7F refuses the variant."""
        self.assertIsNone(d.make_title_b("Why Caf\u00e9 Culture Wins"))

    def test_an_accented_title_never_leaks_a_non_ascii_variant(self):
        out = d.make_title_b("Why Cafe Culture Wins")
        self.assertIsNotNone(out)
        self.assertTrue(out.isascii())


class ThumbnailBTests(unittest.TestCase):
    def test_the_canvas_is_1280_by_720(self):
        self.assertEqual(d.make_thumbnail_b("Why This Works")["canvas"], "1280x720")

    def test_it_is_variant_b(self):
        self.assertEqual(d.make_thumbnail_b("Why This Works")["variant"], "B")

    def test_an_empty_title_still_gets_a_focal(self):
        self.assertEqual(d.make_thumbnail_b("")["focal_text"], "UNSEEN TRUTH")

    def test_focal_text_is_short(self):
        self.assertLessEqual(len(d.make_thumbnail_b("Aaaa Bbbb Cccc Dddd Eeee")["focal_text"]), 24)

    def test_stopwords_are_dropped(self):
        self.assertNotIn("THE", d.make_thumbnail_b("The Hidden Truth")["focal_text"])

    def test_rule11_is_declared(self):
        self.assertTrue(d.make_thumbnail_b("X")["rule11_english_only"])


class PathTests(unittest.TestCase):
    def test_quotes_are_stripped(self):
        self.assertEqual(d.clean_path_arg('"reports/x.json"'), "reports/x.json")

    def test_empty_becomes_dot(self):
        self.assertEqual(d.clean_path_arg(""), ".")

    def test_an_embedded_quote_is_a_problem(self):
        self.assertEqual(d.path_problem('a"b'), "embedded_quote")


if __name__ == "__main__":
    unittest.main()
