from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import empire_auto_updater as updater


class EmpireAutoUpdaterTests(unittest.TestCase):
    def test_offline_auto_update_reports_75_sync_and_expanded_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "empire-auto-update.json"
            rc = updater.main(["--offline", "--write-state", str(state_path)])
            self.assertEqual(rc, 0)
            doc = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema"], "EMPIRE_AUTO_UPDATE_V1")
            self.assertTrue(doc["ok"])
            self.assertEqual(doc["tight_sync_score"], "75/75")
            self.assertGreaterEqual(doc["ig_topic_count"], 18)
            self.assertGreaterEqual(doc["ch3_feed_count"], 7)
            self.assertFalse(doc["honesty_boundaries"]["exposes_secrets"])
            self.assertFalse(doc["honesty_boundaries"]["authorizes_publish"])


if __name__ == "__main__":
    unittest.main()
