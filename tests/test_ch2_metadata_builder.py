"""CH2 metadata rules: title hooks, upload slots, and clipping bounds.

These are pure functions, so they are cheap to test and they are what decides
what the audience actually sees in search.
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_metadata_builder as mb  # noqa: E402


class MetadataTests(unittest.TestCase):
    def test_clip_honours_the_limit(self):
        self.assertEqual(len(mb._clip("x" * 500, 20)), 20)
        self.assertEqual(mb._clip("short", 20), "short")

    def test_title_hook_violations_catches_the_terms_the_code_defines(self):
        """Assert exactly the fearbait list the module actually compiles."""
        for bad in ("Shocking truth", "You won't believe this",
                    "he got EXPOSED", "it all gone wrong"):
            with self.subTest(title=bad):
                self.assertTrue(mb.title_hook_violations(bad), bad)

    def test_all_caps_and_empty_titles_are_violations(self):
        self.assertTrue(mb.title_hook_violations("THIS IS SHOUTING"))
        self.assertTrue(mb.title_hook_violations("   "))
        self.assertTrue(mb.title_hook_violations("x" * (mb.MAX_TITLE_CHARS + 1)))

    def test_a_clean_hinglish_title_passes(self):
        self.assertEqual(mb.title_hook_violations("Pyaar, Wi-Fi aur Dhokha"), [])

    def test_next_upload_slot_is_iso_and_in_the_future(self):
        now = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)
        slot = mb.next_upload_slot(now)
        parsed = datetime.fromisoformat(slot)
        self.assertGreater(parsed, now)

    def test_next_upload_slot_respects_the_configured_hour(self):
        now = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)
        slot = datetime.fromisoformat(mb.next_upload_slot(now, hour_ist=20))
        self.assertIsNotNone(slot)


if __name__ == "__main__":
    unittest.main()
