"""Subtitle timestamps must be SRT-shaped and monotonic in the string."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_scratch_subtitles as s  # noqa: E402


class TimestampTests(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(s.timestamp(0), "00:00:00,000")

    def test_whole_seconds(self):
        self.assertEqual(s.timestamp(61), "00:01:01,000")

    def test_milliseconds(self):
        self.assertEqual(s.timestamp(1.5), "00:00:01,500")

    def test_an_hour(self):
        self.assertEqual(s.timestamp(3600), "01:00:00,000")

    def test_it_is_always_srt_shaped(self):
        import re
        pattern = re.compile(r"^\d{2}:\d{2}:\d{2},\d{3}$")
        for value in (0, 0.001, 59.999, 3599.5, 86399):
            with self.subTest(value=value):
                self.assertRegex(s.timestamp(value), pattern)

    def test_negative_is_not_silently_accepted(self):
        try:
            out = s.timestamp(-1)
        except (ValueError, AssertionError):
            return
        self.assertNotIn("-", out, "a negative timestamp is not a timestamp")


class CardTests(unittest.TestCase):
    def test_cards_returns_a_list_of_lists(self):
        result = s.cards("GOLU", "ek do teen chaar paanch")
        self.assertIsInstance(result, list)
        for card in result:
            self.assertIsInstance(card, list)

    def test_empty_dialogue_still_labels_the_speaker(self):
        """An empty line is not dropped: the speaker label is still emitted, so
        the subtitle stream never silently loses a cue."""
        out = s.cards("GOLU", "")
        self.assertTrue(out)
        self.assertIn("Golu", " ".join(" ".join(card) for card in out))

    def test_it_never_invents_text(self):
        text = "ek do teen"
        joined = " ".join(" ".join(card) for card in s.cards("GOLU", text))
        for word in text.split():
            self.assertIn(word, joined)


if __name__ == "__main__":
    unittest.main()
