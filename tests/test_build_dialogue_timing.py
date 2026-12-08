"""Timing maths must count real words and never produce a negative duration."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_dialogue_timing as t  # noqa: E402


class WordCountTests(unittest.TestCase):
    def test_empty_is_zero(self):
        for raw in ("", "   ", "\n\n"):
            with self.subTest(raw=raw):
                self.assertEqual(t.words(raw), 0)

    def test_simple_sentence(self):
        self.assertEqual(t.words("ek do teen"), 3)

    def test_punctuation_does_not_create_words(self):
        self.assertEqual(t.words("ek, do. teen!"), 3)

    def test_hyphenated_words_count_as_one(self):
        # The counter keeps internal hyphens and apostrophes, so "well-known"
        # is a single word rather than two.
        self.assertEqual(t.words("well-known"), 1)
        self.assertEqual(t.words("don't stop"), 2)

    def test_longer_text_counts_up(self):
        self.assertGreater(t.words(" ".join(["word"] * 50)), 49)


class PauseTests(unittest.TestCase):
    def test_no_punctuation_means_no_pause(self):
        self.assertEqual(t.pause_weight("ek do teen"), 0.0)

    def test_punctuation_adds_pause_weight(self):
        self.assertGreater(t.pause_weight("ek, do."), 0.0)

    def test_pause_never_negative(self):
        for raw in ("", "...", "?!", "ek do teen"):
            with self.subTest(raw=raw):
                self.assertGreaterEqual(t.pause_weight(raw), 0.0)


if __name__ == "__main__":
    unittest.main()
