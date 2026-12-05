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
            pytest_cache = root / ".pytest_cache"
            pytest_cache.mkdir()
            (pytest_cache / "README.md").write_text("cache", encoding="utf-8")
            stray_pyc = root / "scripts" / "orphan.pyc"
            stray_pyc.parent.mkdir(parents=True)
            stray_pyc.write_bytes(b"pyc")

            res = updater.auto_clean_residue(root, max_age_hours=48.0)
            self.assertTrue(res["ok"])
            self.assertEqual(res["removed_files"], 3)
            self.assertFalse(stale_tmp.exists())
            self.assertFalse(stale_mp4.exists())
            self.assertFalse(pytest_cache.exists())
            self.assertFalse(stray_pyc.exists())
            self.assertTrue(receipt.exists())

    def test_ci_contract_audit_passes_on_live_repo_and_flags_unpinned_or_missing_rebase(self) -> None:
        live = updater.audit_ci_and_state_contracts()
        self.assertTrue(live["ok"])
        self.assertEqual(live["workflows_checked"], len(updater.AUDITED_WORKFLOWS))
        self.assertEqual(live["rebase_loops_verified"], len(updater.REBASE_PUSH_WORKFLOWS))
        self.assertTrue(live["ch1_protected_intact"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wf_dir = root / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            for wf in updater.AUDITED_WORKFLOWS:
                body = "uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
                if wf in updater.REBASE_PUSH_WORKFLOWS and wf != "ch2-daily-produce.yml":
                    body += "git pull --rebase\n"
                if wf == "ch3-daily-produce.yml":
                    body += "uses: actions/checkout@v4\n"
                (wf_dir / wf).write_text(body, encoding="utf-8")
            bad = updater.audit_ci_and_state_contracts(root)
            self.assertFalse(bad["ok"])
            self.assertIn("ch3-daily-produce.yml:actions/checkout@v4", bad["unpinned_actions"])
            self.assertIn("ch2-daily-produce.yml", bad["missing_rebase_loops"])
            self.assertFalse(bad["ch1_protected_intact"])

    def test_offline_auto_update_reports_75_sync_tests_and_expanded_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "empire-auto-update.json"
            rc = updater.main(["--offline", "--no-clean", "--write-state", str(state_path)])
            self.assertEqual(rc, 0)
            doc = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema"], "EMPIRE_AUTO_UPDATE_V1")
            self.assertTrue(doc["ok"])
            self.assertTrue(doc["auto_test"]["ok"])
            self.assertGreaterEqual(doc["auto_test"]["tests_ran"], 200)
            self.assertTrue(doc["ci_contract_audit"]["ok"])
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
