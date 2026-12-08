"""The unlist quorum is a dry run: seven gates, and it never unlists anything."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import autonomous_unlist_quorum as q  # noqa: E402


def bad_metric(**over):
    row = {"video_id": "v1", "title": "t", "channel": "CH1",
           "views": 2000, "age_hours": 100.0,
           "ctr_pct": 1.0, "avg_retention_pct": 10.0,
           "campaign_locked": False}
    row.update(over)
    return row


class PercentageTests(unittest.TestCase):
    def test_a_plain_float_passes(self):
        self.assertEqual(q._measured_percentage(12.5), 12.5)

    def test_an_int_passes(self):
        self.assertEqual(q._measured_percentage(3), 3.0)

    def test_a_bool_is_not_a_measurement(self):
        self.assertIsNone(q._measured_percentage(True))

    def test_a_numeric_string_is_not_a_measurement(self):
        self.assertIsNone(q._measured_percentage("42"))

    def test_nan_is_rejected(self):
        self.assertIsNone(q._measured_percentage(float("nan")))

    def test_infinity_is_rejected(self):
        self.assertIsNone(q._measured_percentage(float("inf")))

    def test_above_one_hundred_is_rejected(self):
        self.assertIsNone(q._measured_percentage(100.1))

    def test_negative_is_rejected(self):
        self.assertIsNone(q._measured_percentage(-0.1))

    def test_zero_and_one_hundred_are_allowed(self):
        self.assertEqual(q._measured_percentage(0), 0.0)
        self.assertEqual(q._measured_percentage(100), 100.0)


class QuorumTests(unittest.TestCase):
    def test_a_fully_bad_video_hits_the_quorum(self):
        out = q.evaluate_unlist_quorum(bad_metric())
        self.assertEqual(out["decision"], "WOULD_UNLIST_DRY_RUN")
        self.assertTrue(all(out["checks"].values()))

    def test_it_never_mutates_anything(self):
        out = q.evaluate_unlist_quorum(bad_metric())
        self.assertTrue(out["dry_run"])
        self.assertFalse(out["external_unlist_performed"])
        self.assertFalse(out["learning_write_performed"])
        self.assertFalse(out["destructive_delete"])
        self.assertIsNone(out["notification_text"])

    def test_too_few_views_keeps_it_public(self):
        out = q.evaluate_unlist_quorum(bad_metric(views=999))
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_young_video_keeps_it_public(self):
        out = q.evaluate_unlist_quorum(bad_metric(age_hours=71.9))
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_healthy_ctr_keeps_it_public(self):
        out = q.evaluate_unlist_quorum(bad_metric(ctr_pct=2.5))
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_healthy_retention_keeps_it_public(self):
        out = q.evaluate_unlist_quorum(bad_metric(avg_retention_pct=22.0))
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_locked_campaign_keeps_it_public(self):
        out = q.evaluate_unlist_quorum(bad_metric(campaign_locked=True))
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_missing_ctr_is_not_treated_as_zero(self):
        row = bad_metric()
        del row["ctr_pct"]
        out = q.evaluate_unlist_quorum(row)
        self.assertFalse(out["checks"]["ctr_measurement_present"])
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_coercible_string_ctr_does_not_count(self):
        out = q.evaluate_unlist_quorum(bad_metric(ctr_pct="1.0"))
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_a_wrong_channel_fails_the_filter(self):
        out = q.evaluate_unlist_quorum(bad_metric(), channel_filter="CH2")
        self.assertEqual(out["decision"], "KEEP_PUBLIC")
        self.assertFalse(out["checks"]["channel_matches_filter"])

    def test_the_matching_channel_passes_the_filter(self):
        out = q.evaluate_unlist_quorum(bad_metric(), channel_filter="ch1")
        self.assertEqual(out["decision"], "WOULD_UNLIST_DRY_RUN")

    def test_fallback_only_excludes_primary_candidates(self):
        out = q.evaluate_unlist_quorum(bad_metric(), fallback_only=True)
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_fallback_only_accepts_a_fallback_candidate(self):
        out = q.evaluate_unlist_quorum(bad_metric(fallback_candidate=True),
                                       fallback_only=True)
        self.assertEqual(out["decision"], "WOULD_UNLIST_DRY_RUN")

    def test_a_non_dict_metric_never_unlists(self):
        out = q.evaluate_unlist_quorum(None)
        self.assertEqual(out["decision"], "KEEP_PUBLIC")

    def test_the_channel_defaults_to_unspecified(self):
        row = bad_metric()
        del row["channel"]
        self.assertEqual(q.evaluate_unlist_quorum(row)["channel"], "UNSPECIFIED")


class BatchTests(unittest.TestCase):
    def test_the_batch_counts_candidates(self):
        doc = q.run_quorum_batch([bad_metric(video_id="a"),
                                  bad_metric(video_id="b", views=10)])
        blob = repr(doc).lower()
        self.assertNotIn("external_unlist_performed': true", blob)
        self.assertIn("a", repr(doc))


if __name__ == "__main__":
    unittest.main()
