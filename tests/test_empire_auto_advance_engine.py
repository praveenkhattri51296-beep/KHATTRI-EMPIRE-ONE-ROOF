"""The advance engine decides what to do next from files, not from a mood."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_auto_advance_engine as e  # noqa: E402


class AdvanceTests(unittest.TestCase):
    def test_evaluate_returns_a_dict(self):
        self.assertIsInstance(e.evaluate(ROOT), dict)

    def test_evaluate_is_reproducible_apart_from_the_clock(self):
        def strip(doc):
            return {k: v for k, v in doc.items()
                    if not k.lower().endswith(("_at", "_utc", "timestamp"))}
        self.assertEqual(strip(e.evaluate(ROOT)), strip(e.evaluate(ROOT)))

    def test_it_never_authorises_a_publish(self):
        blob = repr(e.evaluate(ROOT)).lower()
        self.assertNotIn("authorizes_publish': true", blob)

    def test_main_is_callable(self):
        self.assertTrue(callable(e.main))


class ResumeBriefTests(unittest.TestCase):
    def test_owner_only_list_is_declared(self):
        from scripts import resume_brief as rb
        self.assertTrue(rb.OWNER_ONLY)
        for item in rb.OWNER_ONLY:
            with self.subTest(item=item):
                self.assertIsInstance(item, str)

    def test_numbers_returns_a_dict(self):
        from scripts import resume_brief as rb
        self.assertIsInstance(rb.numbers(), dict)

    def test_blockers_returns_a_list(self):
        from scripts import resume_brief as rb
        self.assertIsInstance(rb.blockers(), list)

    def test_ist_offset_is_five_thirty(self):
        from scripts import resume_brief as rb
        from datetime import datetime
        offset = datetime.now(rb.IST).utcoffset()
        self.assertEqual(offset.total_seconds(), 5.5 * 3600)


if __name__ == "__main__":
    unittest.main()
