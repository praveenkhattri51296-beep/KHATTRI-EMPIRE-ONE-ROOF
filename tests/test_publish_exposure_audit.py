"""The exposure record must never promote "approved" to "published".

That distinction is the whole reason this file exists. A consumed approval means
an upload was authorized for one exact video hash and marked used; it carries no
video ID and proves no successful upload. Only a signed-off receipt names a real
video. A report that blurred those two would be the fake-green this repository
keeps having to remove, so the behaviour is pinned here.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import publish_exposure_audit as exposure  # noqa: E402


class ExposureAuditTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "state").mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _approvals(self, requests):
        (self.root / "state" / "ch1-publish-approvals.json").write_text(
            json.dumps({"requests": requests}), encoding="utf-8")

    def test_consumed_is_counted_as_authorized_not_as_a_video(self):
        self._approvals({
            "a" * 64: {"title": "used", "status": "approved", "consumed": True},
        })
        report = exposure.evaluate(self.root)
        self.assertEqual(report["ch1_youtube"]["consumed_uploads_authorized"], 1)
        self.assertEqual(report["ch1_youtube"]["owner_verified_video_receipts"], 0)
        self.assertTrue(report["what_this_proves"]["only_a_receipt_names_a_video"])
        self.assertIn("upload succeeded",
                      report["what_this_proves"]["consumed_approval_does_not_mean"])

    def test_a_consumed_record_carries_no_video_id(self):
        self._approvals({
            "b" * 64: {"title": "used", "status": "approved", "consumed": True},
        })
        detail = exposure.evaluate(self.root)["ch1_youtube"]
        self.assertNotIn("video_id", json.dumps(detail).lower())

    def test_pending_and_approved_but_unused_are_separated(self):
        self._approvals({
            "c" * 64: {"title": "waiting", "status": "pending", "consumed": False},
            "d" * 64: {"title": "tapped", "status": "approved", "consumed": False},
            "e" * 64: {"title": "used", "status": "approved", "consumed": True},
        })
        ch1 = exposure.evaluate(self.root)["ch1_youtube"]
        self.assertEqual(ch1["still_pending"], 1)
        self.assertEqual(ch1["approved_but_not_consumed"], 1)
        self.assertEqual(ch1["consumed_uploads_authorized"], 1)

    def test_auto_approved_consumption_is_counted_separately(self):
        self._approvals({
            "f" * 64: {"title": "auto", "status": "approved",
                       "consumed": True, "auto_approved": True},
            "g" * 64: {"title": "tapped", "status": "approved",
                       "consumed": True, "auto_approved": False},
        })
        ch1 = exposure.evaluate(self.root)["ch1_youtube"]
        self.assertEqual(ch1["consumed_uploads_authorized"], 2)
        self.assertEqual(ch1["consumed_without_owner_tap"], 1)

    def test_receipts_are_the_only_source_of_video_ids(self):
        receipts_dir = self.root / "state" / "youtube-publish-receipts"
        receipts_dir.mkdir()
        (receipts_dir / "one.json").write_text(json.dumps({
            "evidence_kind": "owner-supplied",
            "videos": [{"video_id": "abc123", "title": "T", "visibility": "public",
                        "upload_date_utc": "2026-12-07"}],
        }), encoding="utf-8")
        report = exposure.evaluate(self.root)
        self.assertEqual([r["video_id"] for r in report["ch1_receipts"]], ["abc123"])

    def test_a_corrupt_file_does_not_crash_the_report(self):
        (self.root / "state" / "ch1-publish-approvals.json").write_text("{not json", encoding="utf-8")
        (self.root / "state" / "instagram-topic-rotation.json").write_text("[]", encoding="utf-8")
        report = exposure.evaluate(self.root)
        self.assertEqual(report["ch1_youtube"]["records"], 0)
        self.assertEqual(report["instagram"]["editions_used"], 0)

    def test_the_report_is_read_only_and_says_so(self):
        report = exposure.evaluate(self.root)
        self.assertTrue(report["what_this_proves"]["read_only"])
        self.assertTrue(report["what_this_proves"]["no_network"])
        self.assertTrue(report["unresolved"])


class ShippedExposureTests(unittest.TestCase):
    """What the real repository currently records."""

    def test_it_reports_the_unresolved_gaps(self):
        report = exposure.evaluate(ROOT)
        text = json.dumps(report["unresolved"]).lower()
        self.assertIn("2026-12-11", text)
        self.assertIn("instagram", text)

    def test_every_consumed_upload_was_consumed_without_a_owner_tap(self):
        """Pinned so the number never silently drifts while the owner is locked.

        Every consumed record in the shipped state is auto-approved. If a future
        run adds a real owner tap this assertion becomes the place that notices
        the fact changed, which is exactly what should happen.
        """
        ch1 = exposure.evaluate(ROOT)["ch1_youtube"]
        if ch1["consumed_uploads_authorized"]:
            self.assertEqual(
                ch1["consumed_without_owner_tap"],
                ch1["consumed_uploads_authorized"],
                "the shipped evidence no longer matches the finding that every "
                "consumed upload was auto-approved; re-check before trusting either",
            )


if __name__ == "__main__":
    unittest.main()
