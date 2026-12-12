"""The drift auditor must catch a gate that is declared but not enforced.

The bug this pins is the one that shipped: every channel kit said
`default_enabled: false`, the lock file said LOCKED, and something published
anyway. A static check cannot prove a determined caller with credentials will
not call the provider -- but it can prove that no *code path in this repository*
can reach an upload call without reading the lock, which is the part that was
missing.
"""
from __future__ import annotations

import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import publish_gate_drift_audit as drift  # noqa: E402

LOCK_DOC = {
    "schema": "OWNER_PUBLISH_LOCK_V1",
    "version": 1,
    "state": "LOCKED",
    "lanes": {lane: {"authorized": False} for lane in drift.LANES},
}


def write_lock(root: Path, doc: dict | None = None) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "owner-publish-lock.json").write_text(
        json.dumps(doc if doc is not None else LOCK_DOC), encoding="utf-8"
    )


def write_publisher(root: Path, rel: str, body: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding="utf-8")


GUARDED = """
from scripts import owner_publish_lock

UPLOAD_ENDPOINT = "https://example.invalid/videos"


def publish(video):
    lock = owner_publish_lock.evaluate("lane")
    if lock.get("authorized") is not True:
        raise RuntimeError("locked")
    return urlopen(UPLOAD_ENDPOINT)
"""

UNGUARDED = """
UPLOAD_ENDPOINT = "https://example.invalid/videos"


def publish(video):
    return urlopen(UPLOAD_ENDPOINT)
"""

LOCK_AFTER_UPLOAD = """
from scripts import owner_publish_lock

UPLOAD_ENDPOINT = "https://example.invalid/videos"


def publish(video):
    body = urlopen(UPLOAD_ENDPOINT)
    owner_publish_lock.evaluate("lane")
    return body
"""


class DriftAuditTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "scripts").mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _findings(self):
        return drift.evaluate(self.root)["findings"]

    def test_a_publisher_that_never_reads_the_lock_is_a_finding(self):
        write_lock(self.root)
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, UNGUARDED)
        checks = [f["check"] for f in self._findings()]
        self.assertIn("lane_imports_lock", checks)
        self.assertIn("lane_checks_lock_first", checks)

    def test_a_publisher_that_reads_the_lock_after_uploading_is_a_finding(self):
        write_lock(self.root)
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, LOCK_AFTER_UPLOAD)
        reasons = [f for f in self._findings() if f["check"] == "lane_checks_lock_first"]
        self.assertTrue(reasons, self._findings())

    def test_a_fully_guarded_tree_is_clean(self):
        write_lock(self.root)
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, GUARDED)
        self.assertEqual(self._findings(), [])
        self.assertTrue(drift.evaluate(self.root)["ok"])

    def test_a_missing_lock_is_a_finding(self):
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, GUARDED)
        checks = [f["check"] for f in self._findings()]
        # No lock file means the publishers above still import the module, so the
        # only honest finding here is that the lock itself is absent.
        self.assertIn("lock_file_present", checks)

    def test_a_wildcard_lane_is_a_finding(self):
        doc = dict(LOCK_DOC)
        doc["lanes"] = {"*": {"authorized": True}}
        write_lock(self.root, doc)
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, GUARDED)
        checks = [f["check"] for f in self._findings()]
        self.assertIn("lock_has_no_wildcard", checks)
        self.assertIn("lock_names_every_lane", checks)

    def test_the_wrong_schema_is_a_finding(self):
        write_lock(self.root, {"schema": "SOMETHING_ELSE", "lanes": LOCK_DOC["lanes"]})
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, GUARDED)
        self.assertIn("lock_schema", [f["check"] for f in self._findings()])

    def test_the_report_never_claims_more_than_it_can_prove(self):
        write_lock(self.root)
        for rel in drift.LANES.values():
            write_publisher(self.root, rel, GUARDED)
        report = drift.evaluate(self.root)
        self.assertFalse(report["honesty"]["proves_a_locked_lane_publishes_nothing"])
        self.assertFalse(report["honesty"]["proves_the_lock_is_the_only_path_to_upload"])
        self.assertTrue(report["honesty"]["static_ast_analysis_only"])


class ShippedTreeDriftTests(unittest.TestCase):
    """The real repository, as merged."""

    def test_every_publish_path_in_this_repo_is_gated(self):
        report = drift.evaluate(ROOT)
        self.assertEqual(report["findings"], [], report["findings"])
        self.assertGreaterEqual(report["gates_checked"], 5)

    def test_every_lane_is_locked_right_now(self):
        report = drift.evaluate(ROOT)
        self.assertEqual(
            report["locked_lanes"], sorted(drift.LANES),
            "a lane is not locked; publishing authority is the owner's to grant",
        )


class UploadHelperGuardTests(unittest.TestCase):
    """Defense in depth: the functions that open an upload session refuse alone."""

    def test_ch1_session_helper_refuses_with_the_shipped_lock(self):
        from scripts import ch1_youtube_publish as pub
        with self.assertRaisesRegex(pub.PublishRefused, "owner publish lock refuses CH1"):
            pub._start_resumable_session("tok", title="t", description="", tags=[],
                                         privacy_status="private")

    def test_ch2_session_helper_refuses_with_the_shipped_lock(self):
        from scripts import ch2_youtube_publish as pub
        with self.assertRaisesRegex(pub.PublishRefused, "owner publish lock refuses CH2"):
            pub._start_resumable_session("tok", title="t", description="", tags=[],
                                         privacy_status="private")

    def test_ch3_core_refuses_before_it_reads_the_draft(self):
        from scripts import ch3_youtube_publish as pub
        with self.assertRaisesRegex(pub.Ch3PublishRefused, "owner publish lock refuses CH3"):
            pub._publish_video_core(Path("/no/draft.json"), Path("/no/video.mp4"))


if __name__ == "__main__":
    unittest.main()
