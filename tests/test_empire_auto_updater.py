from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from scripts import empire_auto_updater as updater


class EmpireAutoUpdaterTests(unittest.TestCase):
    def test_auto_clean_prunes_only_stale_tmp_and_keeps_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt = root / "runtime" / "ig"
            rt.mkdir(parents=True)
            stale_tmp = rt / "scratch.tmp"
            stale_tmp.write_text("x", encoding="utf-8")
            stale_mp4 = rt / "old.mp4"
            stale_mp4.write_bytes(b"old")
            old_time = time.time() - 72 * 3600
            os.utime(stale_mp4, (old_time, old_time))
            receipt = rt / "receipt.json"
            receipt.write_text('{"ok": true}\n', encoding="utf-8")
            os.utime(receipt, (old_time, old_time))

            res = updater.auto_clean_residue(root, max_age_hours=48.0)
            self.assertTrue(res["ok"])
            self.assertEqual(res["removed_files"], 2)
            self.assertFalse(stale_tmp.exists())
            self.assertFalse(stale_mp4.exists())
            self.assertTrue(receipt.exists())

    def test_offline_auto_update_reports_75_sync_tests_and_expanded_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "empire-auto-update.json"
            rc = updater.main(["--offline", "--no-clean", "--write-state", str(state_path)])
            self.assertEqual(rc, 0)
            doc = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema"], "EMPIRE_AUTO_UPDATE_V1")
            self.assertTrue(doc["ok"])
            self.assertTrue(doc["auto_test"]["ok"])
            self.assertGreaterEqual(doc["auto_test"]["tests_ran"], 50)
            self.assertEqual(doc["tight_sync_score"], "75/75")
            self.assertTrue(doc["hygiene_ok"])
            self.assertTrue(doc["panel_ok"])
            self.assertGreaterEqual(doc["ig_topic_count"], 18)
            self.assertGreaterEqual(doc["ch3_feed_count"], 7)
            self.assertIn("analytics_summary", doc)
            self.assertFalse(doc["honesty_boundaries"]["exposes_secrets"])
            self.assertFalse(doc["honesty_boundaries"]["authorizes_publish"])

    def test_diverse_top_signals_picks_unique_sources_first(self) -> None:
        items = [
            {"source_name": "NASA Breaking", "title": "N1"},
            {"source_name": "NASA Breaking", "title": "N2"},
            {"source_name": "BBC Technology", "title": "B1"},
            {"source_name": "Hacker News", "title": "H1"},
        ]
        top = updater._diverse_top_signals(items, limit=3)
        self.assertEqual([t["source"] for t in top], ["NASA Breaking", "BBC Technology", "Hacker News"])


if __name__ == "__main__":
    unittest.main()
