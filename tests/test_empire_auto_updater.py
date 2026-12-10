from __future__ import annotations

import json
import os
import tempfile
import sys
import time
import unittest
from unittest import mock
from pathlib import Path

from scripts import empire_auto_updater as updater

ROOT = Path(__file__).resolve().parents[1]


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

    def test_auto_tests_install_the_test_only_yaml_dependency_instead_of_skipping(self) -> None:
        """The self-sync job went red on every scheduled run for one missing wheel.

        Two of CORE_TEST_MODULES parse the real workflow YAML, but nothing in the
        runtime loop imports yaml, so it is never in the image. The honest fix is
        to make the run able to execute those two tests, not to drop them from the
        selection or turn a red test green by mocking it out.
        """
        self.assertIn("PyYAML==6.0.2", updater._TEST_ONLY_REQUIREMENTS)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("EMPIRE_AUTO_UPDATER_SKIP_TESTS", None)
            with mock.patch.object(updater.subprocess, "run") as run:
                run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
                with mock.patch.dict(sys.modules, {"yaml": mock.Mock()}):
                    result = updater._ensure_test_only_dependencies(ROOT)
            self.assertTrue(result["ok"])
            self.assertFalse(result["installed"], "an importable yaml must not trigger a pip install")
        with mock.patch.object(updater.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            with mock.patch.dict(sys.modules, {"yaml": None}):
                result = updater._ensure_test_only_dependencies(ROOT)
        self.assertFalse(result["ok"], "the switch must fail closed when yaml stays unavailable")
        self.assertEqual(result["reason"], "install-failed")
        command = run.call_args[0][0]
        self.assertIn("pip", command)
        self.assertIn("PyYAML==6.0.2", command)

    def test_auto_tests_report_the_dependency_state_without_weakening_ok(self) -> None:
        with mock.patch.object(updater, "_ensure_test_only_dependencies",
                               return_value={"ok": True, "installed": True, "reason": "installed"}), \
                mock.patch.object(updater.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=1, stdout="Ran 7 tests in 0.1s\nFAILED", stderr="")
            result = updater.run_auto_tests(ROOT)
        self.assertFalse(result["ok"], "a failing suite must stay failing")
        self.assertEqual(result["tests_ran"], 7)
        self.assertEqual(result["test_only_dependencies"]["reason"], "installed")



if __name__ == "__main__":
    unittest.main()
