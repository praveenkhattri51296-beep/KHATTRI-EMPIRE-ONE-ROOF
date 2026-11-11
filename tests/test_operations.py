import json
import os
import tempfile
import unittest
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from autopilot.operations import atomic_json, backup_manifest, build_rights_manifest, create_drafts, repair_overdue_queue
from scripts.release_gate import main as release_gate


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for d in ("config", "policy", "autopilot", "channel1-dark-v3", "state", "reports"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        atomic_json(self.root / "config/channel-dna.json", {"episode_shape": ["hook"], "characters": {"A": {}}})
        atomic_json(self.root / "channel1-dark-v3/scripts-bank.json", {"jobs": [{"slug": "one", "title": "One", "points": [1]}]})
        atomic_json(self.root / "state/publish-queue.json", {"items": []})

    def tearDown(self): self.temp.cleanup()

    def test_rights_default_never_auto_approves(self):
        result = build_rights_manifest(self.root)
        self.assertEqual(result, {"total": 1, "approved": 0})
        manifest = json.loads((self.root / "state/rights-manifest.json").read_text())
        self.assertFalse(manifest["items"]["one"]["approved"])

    def test_content_factory_is_idempotent(self):
        first = create_drafts(self.root, 3)
        second = create_drafts(self.root, 3)
        self.assertEqual(first["created"], 3)
        self.assertEqual(second["created"], 3)
        topics = [x["topic"] for x in json.loads((self.root / "state/content-drafts.json").read_text())["drafts"]]
        self.assertEqual(len(topics), len(set(topics)))

    def test_stale_queue_moves_to_future(self):
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        atomic_json(self.root / "state/publish-queue.json", {"items": [{"slug": "one", "kind": "long", "state": "queued", "slot": past}]})
        self.assertEqual(repair_overdue_queue(self.root)["rescheduled"], 1)
        item = json.loads((self.root / "state/publish-queue.json").read_text())["items"][0]
        self.assertGreater(datetime.fromisoformat(item["slot"]).timestamp(), datetime.now().timestamp())

    def test_backup_manifest_has_hashes(self):
        (self.root / "policy/rule.json").write_text("{}")
        result = backup_manifest(self.root)
        self.assertGreaterEqual(result["files"], 3)
        files = json.loads((self.root / "reports/backup-manifest.json").read_text())["files"]
        self.assertTrue(all(len(x["sha256"]) == 64 for x in files))


class RendererTests(unittest.TestCase):
    def test_renderer_dry_run_needs_no_network_or_media_tools(self):
        root = Path(__file__).resolve().parents[1]
        slug = json.loads((root / "channel1-dark-v3/scripts-bank.json").read_text())["jobs"][0]["slug"]
        result = subprocess.run([sys.executable, "dark7.py", slug, "--dry-run"], cwd=root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["slug"], slug)


class ReleaseGateTests(unittest.TestCase):
    def test_release_gate_fails_without_explicit_locks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir(); (root / "state").mkdir(); (root / "reports").mkdir()
            atomic_json(root / "config/control-plane.json", {"autonomy": {"external_publish": False}})
            with patch("scripts.release_gate.ROOT", root), patch.dict(os.environ, {}, clear=True):
                self.assertEqual(release_gate([]), 2)


if __name__ == "__main__": unittest.main()
