import json
import subprocess
import sys
import unittest
from pathlib import Path

from autopilot.dark_channel import audit

ROOT=Path(__file__).resolve().parents[1]

class DarkChannelRecoveryTests(unittest.TestCase):
    def test_audit_is_read_only_fail_closed_and_secret_free(self):
        result=audit(ROOT)
        self.assertEqual(result["mode"],"recovery_read_only")
        self.assertFalse(result["safe_to_activate"])
        self.assertTrue(result["security_gates"]["publisher_hardened"])
        self.assertTrue(result["security_gates"]["live_publish_disabled"])
        self.assertFalse(result["secret_values_exposed"])
        self.assertGreater(len(result["inventory"]["queue_missing_files"]),0)

    def test_cloud_assets_are_discovered_but_remain_on_hold(self):
        result=audit(ROOT)
        self.assertEqual(result["inventory"]["cloud_render_candidates"],5)
        self.assertEqual(result["inventory"]["cloud_candidates_on_hold"],5)
        self.assertEqual(result["historical_duplicate_holds"],1)
        self.assertFalse(result["security_gates"]["analytics_available"])
        evidence=json.loads((ROOT/"state/dark-cloud-evidence.json").read_text())
        duplicate=evidence["historical_duplicate_evidence"][0]
        self.assertEqual(duplicate["candidate_duplicate_video_id"],"Ma43qvMCTH0")
        self.assertEqual(duplicate["action"],"hold_only")
        for item in evidence["render_candidates"]:
            self.assertEqual(len(item["dropbox_content_hash"]),64)
            self.assertTrue(item["holds"])

    def test_recovery_rewrites_cover_cloud_batch_without_diagnosis(self):
        result=audit(ROOT)
        rewrites=result["recovery_rewrites"]
        self.assertEqual(rewrites["drafts"],5)
        self.assertTrue(rewrites["covers_cloud_candidates"])
        self.assertEqual(rewrites["unsafe_or_thin"],[])
        self.assertFalse(rewrites["approved"])
        batch=json.loads((ROOT/"channel1-dark-v3/recovery-batch-v1.json").read_text())
        for item in batch["candidates"]:
            draft=" ".join(item[key] for key in ("draft_title","hook","script")).lower()
            self.assertNotIn("narcissist",draft)
            self.assertGreaterEqual(len(item["script"].split()),100)

    def test_cloud_manifest_binding_stays_fail_closed(self):
        evidence=json.loads((ROOT/"state/dark-cloud-evidence.json").read_text())
        self.assertEqual(len(evidence["render_candidates"]),5)
        for item in evidence["render_candidates"]:
            manifest=item["source_queue_manifest"]
            self.assertEqual(len(manifest["queue_manifest_sha256"]),64)
            self.assertNotEqual(manifest["declared_duration_seconds"],item["measured_duration_seconds"])
            self.assertEqual(item["binding_status"],"hold_path_and_duration_mismatch")

    def test_promoted_publisher_is_hardened_copy(self):
        self.assertEqual((ROOT/"scripts/auto_publish.py").read_bytes(),
                         (ROOT/"JARVIS-PATCH/scripts/auto_publish.py").read_bytes())
        text=(ROOT/"scripts/auto_publish.py").read_text()
        self.assertIn('"--privacy", "private"',text)
        self.assertIn("BLOCKED: live upload disabled",text)
        self.assertNotIn('"--privacy", "public"',text)

    def test_live_invocation_stops_before_upload(self):
        run=subprocess.run([sys.executable,"scripts/auto_publish.py"],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(run.returncode,2)
        self.assertIn("BLOCKED",run.stdout)

    def test_dark_config_never_silently_activates(self):
        cfg=json.loads((ROOT/"config/dark-psychology.json").read_text())
        self.assertEqual(cfg["status"],"recovery_read_only")
        self.assertFalse(cfg["security"]["live_publish_enabled"])
        self.assertTrue(cfg["security"]["exact_channel_id_required"])
        self.assertTrue(cfg["security"]["private_scheduled_only"])

if __name__=="__main__": unittest.main()
