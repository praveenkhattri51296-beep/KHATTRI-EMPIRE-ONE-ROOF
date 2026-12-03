from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.content_safety_checks import YOU_HOOK_RE, fearbait_terms  # noqa: E402


class ContentSafetyChecksTests(unittest.TestCase):
    def test_explicit_diagnostic_claim_is_caught(self) -> None:
        self.assertEqual(fearbait_terms("You have a disorder"), {"disorder"})

    def test_negated_disclaimer_is_allowed(self) -> None:
        self.assertEqual(fearbait_terms("without armchair diagnosis"), set())

    def test_you_hook_pattern_is_channel_neutral(self) -> None:
        self.assertTrue(YOU_HOOK_RE.search("Your next choice is yours"))
        self.assertFalse(YOU_HOOK_RE.search("A quiet boundary can help"))


if __name__ == "__main__":
    unittest.main()
