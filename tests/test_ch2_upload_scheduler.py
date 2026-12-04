from __future__ import annotations

import unittest
from datetime import datetime, timezone

from scripts import ch2_upload_scheduler as scheduler


class Ch2UploadSchedulerTests(unittest.TestCase):
    def test_selects_same_day_tuesday_when_lead_buffer_satisfied(self) -> None:
        # 2026-12-01 is Tuesday; 07:00 UTC = 12:30 IST -> 6h before 18:30 IST (13:00 UTC)
        now = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)
        slot = scheduler.next_upload_slot(now)
        self.assertEqual(slot["publish_at_utc"], "2026-12-01T13:00:00Z")
        self.assertIn("18:30 IST (Tue)", slot["publish_at_ist"])
        self.assertEqual(slot["external_network_calls"], 0)
        self.assertIs(slot["authorizes_publish"], False)

    def test_rolls_to_next_prime_slot_when_within_lead_buffer(self) -> None:
        # 2026-12-01 11:00 UTC = 16:30 IST (only 2h before 18:30 IST) -> Thursday 2026-12-03 13:00 UTC
        now = datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc)
        slot = scheduler.next_upload_slot(now)
        self.assertEqual(slot["publish_at_utc"], "2026-12-03T13:00:00Z")
        self.assertIn("18:30 IST (Thu)", slot["publish_at_ist"])


if __name__ == "__main__":
    unittest.main()
