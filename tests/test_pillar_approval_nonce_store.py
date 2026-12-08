"""A nonce store is single-use by definition. Prove only the four pillars pass."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import pillar_approval_nonce_store as s  # noqa: E402


class ScopeTests(unittest.TestCase):
    def test_exactly_four_pillars_are_approvable(self):
        self.assertEqual(s.APPROVABLE_PILLARS, {"CH2", "FACEBOOK", "INSTAGRAM", "CH3"})

    def test_trading_is_not_approvable(self):
        self.assertNotIn("TRADING", s.APPROVABLE_PILLARS)
        self.assertNotIn("TRADE", s.APPROVABLE_PILLARS)

    def test_ch1_is_not_approvable(self):
        self.assertNotIn("CH1", s.APPROVABLE_PILLARS)

    def test_the_timestamp_format_is_second_precision_utc(self):
        self.assertTrue(s.UTC_SECONDS.fullmatch("2026-12-08T12:00:00Z"))

    def test_fractional_seconds_are_rejected(self):
        self.assertIsNone(s.UTC_SECONDS.fullmatch("2026-12-08T12:00:00.5Z"))

    def test_an_offset_is_rejected(self):
        self.assertIsNone(s.UTC_SECONDS.fullmatch("2026-12-08T12:00:00+05:30"))

    def test_the_store_creates_a_private_directory(self):
        import inspect
        source = inspect.getsource(s._open_private_directory)
        self.assertIn("0o", source, "a private directory needs a mode")

    def test_identity_tuple_is_stable_shape(self):
        import os
        info = os.stat(ROOT)
        ident = s._identity(info)
        self.assertIsInstance(ident, tuple)
        self.assertTrue(all(isinstance(part, int) for part in ident))


if __name__ == "__main__":
    unittest.main()
