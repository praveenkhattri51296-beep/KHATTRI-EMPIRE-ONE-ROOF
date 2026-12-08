"""Which lane is premium, which is ghatiya — the grader is the judge."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import video_performance_self_improver as v  # noqa: E402


def metric(views=1000, ctr=5.0, ret=35.0, vid="v1"):
    return {"video_id": vid, "title": f"title {vid}", "views": views,
            "ctr_pct": ctr, "avg_retention_pct": ret}


class SampleWindowTests(unittest.TestCase):
    def test_under_100_views_is_insufficient_data(self):
        self.assertEqual(v.grade_video_performance(metric(views=99))["verdict"],
                         "INSUFFICIENT_DATA")

    def test_exactly_100_views_is_graded(self):
        self.assertNotEqual(v.grade_video_performance(metric(views=100))["verdict"],
                            "INSUFFICIENT_DATA")

    def test_insufficient_data_never_recommends_unlisting(self):
        self.assertNotEqual(
            v.grade_video_performance(metric(views=0))["recommended_action"],
            "STAGE_UNLIST_FOR_OWNER_APPROVAL")


class VerdictTests(unittest.TestCase):
    def test_high_ctr_and_retention_is_a_masterpiece(self):
        out = v.grade_video_performance(metric(ctr=6.5, ret=45.0))
        self.assertEqual(out["verdict"], "MASTERPIECE")
        self.assertEqual(out["recommended_action"], "CLONE_WINNING_FORMULA")

    def test_just_below_the_masterpiece_bar_is_solid(self):
        self.assertEqual(v.grade_video_performance(metric(ctr=6.4, ret=44.9))["verdict"],
                         "SOLID")

    def test_solid_band_is_exact(self):
        self.assertEqual(v.grade_video_performance(metric(ctr=3.5, ret=30.0))["verdict"],
                         "SOLID")

    def test_weak_packaging_and_retention_is_ghatiya(self):
        out = v.grade_video_performance(metric(ctr=2.0, ret=20.0))
        self.assertEqual(out["verdict"], "UNDERPERFORMER_GHATIYA")
        self.assertEqual(out["recommended_action"], "STAGE_UNLIST_FOR_OWNER_APPROVAL")

    def test_a_strong_video_is_never_staged_for_unlist(self):
        out = v.grade_video_performance(metric(ctr=7.0, ret=50.0))
        self.assertNotIn("UNLIST", out["recommended_action"])


class LessonTests(unittest.TestCase):
    def test_low_ctr_produces_a_packaging_lesson(self):
        out = v.grade_video_performance(metric(ctr=2.0, ret=50.0))
        self.assertTrue(any("packaging" in lesson.lower() for lesson in out["lessons"]))

    def test_low_retention_produces_a_hook_lesson(self):
        out = v.grade_video_performance(metric(ctr=7.0, ret=20.0))
        self.assertTrue(any("hook" in lesson.lower() for lesson in out["lessons"]))

    def test_a_masterpiece_adds_a_reuse_lesson(self):
        out = v.grade_video_performance(metric(ctr=7.0, ret=50.0))
        self.assertTrue(any("reuse" in lesson.lower() for lesson in out["lessons"]))

    def test_a_masterpiece_does_not_get_a_weak_packaging_lesson(self):
        out = v.grade_video_performance(metric(ctr=7.0, ret=50.0))
        self.assertFalse(any("Weak packaging" in lesson for lesson in out["lessons"]))


class BatchTests(unittest.TestCase):
    def test_the_batch_counts_each_verdict(self):
        doc = v.evaluate_batch([metric(vid="a", ctr=7, ret=50),
                                metric(vid="b", ctr=1, ret=10),
                                metric(vid="c", ctr=5, ret=35)])
        self.assertEqual(doc["evaluated_count"], 3)
        self.assertEqual(doc["masterpieces"], 1)
        self.assertEqual(doc["underperformer_unlist_candidates"], 1)

    def test_the_unlist_queue_holds_only_ghatiya_videos(self):
        doc = v.evaluate_batch([metric(vid="a", ctr=7, ret=50),
                                metric(vid="b", ctr=1, ret=10)])
        self.assertEqual([row["video_id"] for row in doc["unlist_queue"]], ["b"])

    def test_it_never_unlists_by_itself(self):
        doc = v.evaluate_batch([metric(ctr=1, ret=10)])
        self.assertFalse(doc["honesty_boundaries"]["auto_unlist_live_youtube"])
        self.assertTrue(doc["honesty_boundaries"]["requires_explicit_owner_unlist_approval"])

    def test_an_empty_batch_is_safe(self):
        doc = v.evaluate_batch([])
        self.assertEqual(doc["evaluated_count"], 0)
        self.assertEqual(doc["unlist_queue"], [])

    def test_the_schema_is_pinned(self):
        self.assertEqual(v.evaluate_batch([])["schema"], "KHATTRI_VIDEO_SELF_IMPROVE_V1")


if __name__ == "__main__":
    unittest.main()
