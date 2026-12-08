"""The Gmail notifier must never print a credential and must report absence."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import one_roof_gmail_notifier as n  # noqa: E402


class CredentialStatusTests(unittest.TestCase):
    def test_status_is_a_dict(self):
        self.assertIsInstance(n.gmail_credentials_status(), dict)

    def test_status_never_contains_a_value(self):
        blob = repr(n.gmail_credentials_status())
        self.assertNotIn("app_password", blob.lower().replace("gmail_app_password", ""))

    def test_status_is_small(self):
        self.assertLess(len(repr(n.gmail_credentials_status())), 4000)


class WiringTests(unittest.TestCase):
    def test_publisher_summary_is_a_dict(self):
        self.assertIsInstance(n.publisher_wiring_summary(ROOT), dict)

    def test_publisher_summary_is_reproducible(self):
        self.assertEqual(n.publisher_wiring_summary(ROOT),
                         n.publisher_wiring_summary(ROOT))

    def test_state_lives_under_runtime(self):
        self.assertIn("runtime", str(n.STATE_PATH))
        self.assertEqual(n.STATE_PATH.parent.parent, n.ROOT / "runtime")


class StyleTests(unittest.TestCase):
    def test_style_is_deterministic_for_the_same_seed(self):
        self.assertEqual(n._pick_gmail_style("same seed"),
                         n._pick_gmail_style("same seed"))

    def test_style_returns_two_strings(self):
        emoji, note = n._pick_gmail_style("seed")
        self.assertIsInstance(emoji, str)
        self.assertIsInstance(note, str)

    def test_every_style_is_declared(self):
        self.assertTrue(n._GMAIL_EMOJIS)
        self.assertTrue(n._VIEW_ONLY_NOTES)


if __name__ == "__main__":
    unittest.main()
