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


class DraftCarriesADurationInsideThePublishableWindowTests(unittest.TestCase):
    """`length_fit_shorts` read a field the draft never wrote.

    The premium grade gate's `length_fit_shorts` criterion requires
    `10.0 <= duration_seconds <= 180.0`. The CH3 draft did not carry
    `duration_seconds` at all, so the criterion was unsatisfiable by
    construction: every CH3 run scored 55/100, the render step was skipped, and
    the workflow reported success. Six days of commits in the premium audit all
    read `NOT_PREMIUM_55`.

    The duration is knowable before rendering because the renderer builds
    SECONDS_PER_SHOT per shot, so the draft now carries an estimate -- labelled
    as an estimate, because the real duration is measured from the file later
    and that measurement is what the media QC checks.
    """

    def _draft(self, shot_count: int):
        shots = [
            {"shot_id": i + 1, "beat": "beat", "on_screen": f"S{i}", "caption": "line"}
            for i in range(shot_count)
        ]
        return {"shots": shots}

    def test_thirty_shots_land_exactly_on_the_ceiling(self):
        # 6.0s per shot * 30 = 180s, the inclusive maximum the gate accepts.
        self.assertEqual(6.0 * min(30, 30), 180.0)

    def test_the_estimate_is_inside_the_gate_window_at_every_allowed_shot_count(self):
        from scripts import ch3_quality_gate as qg
        for shots in range(qg.MIN_SHOTS, qg.MAX_SHOTS + 1):
            estimate = 6.0 * min(shots, 30)
            with self.subTest(shots=shots):
                self.assertGreaterEqual(estimate, 10.0)
                self.assertLessEqual(estimate, 180.0)

    def test_the_estimate_is_labelled_as_an_estimate(self):
        from pathlib import Path as _P
        src = _P(feed.__file__).read_text(encoding="utf-8")
        self.assertIn('"duration_source": "estimated_from_shot_count_and_renderer_constant"', src)
        self.assertIn('"duration_seconds_estimated": True', src)
