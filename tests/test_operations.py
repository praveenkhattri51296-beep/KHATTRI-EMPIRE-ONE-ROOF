import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from autopilot.operations import atomic_json, backup_manifest, build_rights_manifest, create_drafts, repair_overdue_queue
from scripts.release_gate import main as release_gate


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for d in ("config", "policy", "autopilot", "toonbaazi", "state", "reports"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        atomic_json(self.root / "config/control-plane.json", {
            "channels": [{"id": "toonbaazi", "bank": "toonbaazi/episodes.json", "primary": True}]
        })
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [{
            "slug": "one", "title": "One", "kind": "long", "runtime_target_sec": 480,
            "canon": "proposal", "approval": "not-approved", "story_beats": ["hook"]
        }]})
        atomic_json(self.root / "state/publish-queue.json", {"version": 2, "scope": "toonbaazi", "items": []})

    def tearDown(self):
        self.temp.cleanup()

    def test_rights_default_never_auto_approves(self):
        result = build_rights_manifest(self.root)
        self.assertEqual(result, {"total": 1, "approved": 0})
        manifest = json.loads((self.root / "state/rights-manifest.json").read_text())
        self.assertFalse(manifest["items"]["one"]["approved"])

    def test_content_factory_preserves_proposals_without_inventing_canon(self):
        first = create_drafts(self.root, 3)
        second = create_drafts(self.root, 3)
        self.assertEqual(first["created"], 0)
        self.assertEqual(second["created"], 0)
        self.assertEqual(first["total"], 1)
        development=json.loads((self.root / "state/toonbaazi-development.json").read_text())
        self.assertEqual(development["version"],2)
        self.assertEqual(development["scope"],"toonbaazi-long-form-only")
        drafts=development["drafts"]
        self.assertEqual(drafts[0]["approval"], "not-approved")
        self.assertEqual(drafts[0]["kind"],"long")
        self.assertEqual(drafts[0]["runtime_target_sec"],480)
        self.assertFalse((self.root/"state/content-drafts.json").exists())

    def test_content_factory_blocks_non_long_form_drift(self):
        atomic_json(self.root/"toonbaazi/episodes.json",{"jobs":[{
            "slug":"bad-short","title":"Bad","kind":"short","runtime_target_sec":60,"canon":"proposal"
        }]})
        with self.assertRaisesRegex(ValueError,"non-long-form"):
            create_drafts(self.root)

    def test_stale_toonbaazi_queue_moves_to_future(self):
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        atomic_json(self.root / "state/publish-queue.json", {"version": 2, "scope": "toonbaazi", "items": [
            {"slug": "one", "kind": "long", "state": "queued", "slot": past}
        ]})
        self.assertEqual(repair_overdue_queue(self.root)["rescheduled"], 1)
        item = json.loads((self.root / "state/publish-queue.json").read_text())["items"][0]
        self.assertGreater(datetime.fromisoformat(item["slot"]).timestamp(), datetime.now().timestamp())

    def test_backup_manifest_has_hashes(self):
        (self.root / "policy/rule.json").write_text("{}")
        result = backup_manifest(self.root)
        self.assertGreaterEqual(result["files"], 3)
        files = json.loads((self.root / "reports/backup-manifest.json").read_text())["files"]
        self.assertTrue(all(len(x["sha256"]) == 64 for x in files))


class ReleaseGateTests(unittest.TestCase):
    def test_release_gate_fails_without_explicit_locks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir(); (root / "state").mkdir(); (root / "reports").mkdir()
            atomic_json(root / "config/control-plane.json", {"autonomy": {"external_publish": False}})
            with patch("scripts.release_gate.ROOT", root), patch.dict(os.environ, {}, clear=True):
                self.assertEqual(release_gate([]), 2)


if __name__ == "__main__":
    unittest.main()
