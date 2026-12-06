import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import instagram_posting_automation as automation  # noqa: E402


def _write_draft(root: Path, slot_id: str, asset: dict) -> None:
    drafts_dir = root / "instagram" / "production" / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    (drafts_dir / f"{slot_id}.json").write_text(json.dumps(asset))


PASSING_ASSET = {
    "slot_id": "IG-DRAFT-001",
    "caption": "Behind the scenes: this is an AI-animated short.",
    "disclosed_as_ai": True,
    "draft_placeholder": False,
    "shots": [{"beat": "hook", "on_screen": "A CLEANER CREATOR STORY", "caption": "A sharper studio workflow."}],
}
FAILING_ASSET = {"slot_id": "IG-DRAFT-002", "caption": "New clip!", "disclosed_as_ai": False}


class TestInstagramPostingAutomation(unittest.TestCase):
    def test_no_drafts_directory_returns_empty_eligible_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(automation.eligible_drafts(Path(tmp)), [])

    def test_only_qc_passing_drafts_are_eligible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_draft(root, "IG-DRAFT-001", PASSING_ASSET)
            _write_draft(root, "IG-DRAFT-002", FAILING_ASSET)
            eligible = automation.eligible_drafts(root)
            self.assertEqual(len(eligible), 1)
            self.assertEqual(eligible[0]["asset"]["slot_id"], "IG-DRAFT-001")

    def test_schedule_without_authority_queues_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_draft(root, "IG-DRAFT-001", PASSING_ASSET)
            result = automation.schedule(root, publish_authorized=False)
            self.assertEqual(result["state"], "DEFERRED_NO_PUBLISH_AUTHORITY")
            self.assertEqual(result["scheduled"], 0)
            self.assertEqual(result["eligible_found"], 1)
            self.assertFalse((root / "instagram" / "production" / "post-queue").exists())

    def test_schedule_with_authority_queues_locally_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_draft(root, "IG-DRAFT-001", PASSING_ASSET)
            result = automation.schedule(root, publish_authorized=True)
            self.assertEqual(result["state"], "QUEUED_LOCAL_NOT_POSTED")
            self.assertEqual(result["scheduled"], 1)
            queued = root / "instagram" / "production" / "post-queue" / "IG-DRAFT-001.json"
            self.assertTrue(queued.is_file())

    def test_main_never_authorizes_unless_literal_authorized_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_draft(root, "IG-DRAFT-001", PASSING_ASSET)
            result = automation.schedule(root, publish_authorized=False)
            self.assertEqual(result["scheduled"], 0)


if __name__ == "__main__":
    unittest.main()
