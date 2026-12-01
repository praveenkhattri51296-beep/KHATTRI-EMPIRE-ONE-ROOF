"""Tests for scripts/ch1_publish_quota.py.

CH1's daily YouTube upload budget must survive across separate GitHub
Actions runs (each a fresh checkout) and must never read a missing/corrupt
state file as "quota already exhausted" -- that would silently stop CH1
from publishing anything, forever, with no obvious cause.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_publish_quota as quota


class PublishQuotaTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "state" / "ch1-publish-quota.json"

    def test_missing_file_reads_as_zero_used_and_full_quota_remaining(self):
        self.assertEqual(quota.uploads_used_today(self.path), 0)
        self.assertEqual(quota.remaining_today(self.path), quota.DEFAULT_DAILY_UPLOAD_CAP)

    def test_corrupt_file_reads_as_zero_never_as_exhausted(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not valid json", encoding="utf-8")
        self.assertEqual(quota.uploads_used_today(self.path), 0)

    def test_record_upload_increments_and_persists(self):
        quota.record_upload(self.path)
        quota.record_upload(self.path)
        self.assertEqual(quota.uploads_used_today(self.path), 2)
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(doc["uploads_today"], 2)

    def test_remaining_hits_zero_at_the_cap_not_negative(self):
        for _ in range(quota.DEFAULT_DAILY_UPLOAD_CAP + 3):
            quota.record_upload(self.path)
        self.assertEqual(quota.remaining_today(self.path), 0)

    def test_counter_resets_on_a_new_utc_day(self):
        yesterday = datetime.now(timezone.utc) - timedelta(days=1)
        for _ in range(quota.DEFAULT_DAILY_UPLOAD_CAP):
            quota.record_upload(self.path, now=yesterday)
        self.assertEqual(quota.uploads_used_today(self.path, now=yesterday), quota.DEFAULT_DAILY_UPLOAD_CAP)
        # A new day reads as fresh quota even though yesterday was maxed out.
        self.assertEqual(quota.uploads_used_today(self.path), 0)
        self.assertEqual(quota.remaining_today(self.path), quota.DEFAULT_DAILY_UPLOAD_CAP)

    def test_custom_daily_cap_is_respected(self):
        for _ in range(2):
            quota.record_upload(self.path)
        self.assertEqual(quota.remaining_today(self.path, daily_cap=2), 0)
        self.assertEqual(quota.remaining_today(self.path, daily_cap=5), 3)


if __name__ == "__main__":
    unittest.main()
