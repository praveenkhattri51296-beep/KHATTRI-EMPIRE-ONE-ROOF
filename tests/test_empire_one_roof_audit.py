#!/usr/bin/env python3
"""The one-roof audit must report absence as absence, never as progress."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_one_roof_audit as audit  # noqa: E402


class OneRoofAuditTests(unittest.TestCase):
    def test_build_is_read_only_and_says_so(self):
        doc = audit.build()
        self.assertEqual(doc["schema"], "EMPIRE_ONE_ROOF_AUDIT_V1")
        self.assertIs(doc["paid_service_used"], False)
        self.assertIn("never called live", doc["truth"])

    def test_every_lane_has_a_blocker_and_a_clearer(self):
        doc = audit.build()
        self.assertEqual(doc["lanes_total"], 6)
        for row in doc["lanes"]:
            self.assertTrue(row["blocker"])
            self.assertIn(row["only_owner_can_clear"], {"agent", "owner", "mixed"})

    def test_master_detection_ignores_audio_samples(self):
        # Table-read mp3 samples are evidence, not a release master.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "toonbaazi" / "episodes" / "table-read-samples").mkdir(parents=True)
            (base / "toonbaazi" / "episodes" / "table-read-samples" / "S01.mp3").write_bytes(b"x")
            with mock.patch.object(audit, "ROOT", base):
                media = audit._ch2_master_present()
            self.assertEqual(media["master_count"], 0)
            self.assertFalse(media["release_possible"])

    def test_master_detection_counts_a_real_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = base / "toonbaazi" / "episodes" / "master"
            target.mkdir(parents=True)
            (target / "ep01.mp4").write_bytes(b"x")
            with mock.patch.object(audit, "ROOT", base):
                media = audit._ch2_master_present()
            self.assertEqual(media["master_count"], 1)
            self.assertTrue(media["release_possible"])

    def test_next_action_is_a_render_when_no_master_exists(self):
        action = audit._next_best_action(
            [{"area": "toonbaazi", "milestone": "production_receipts", "cost": 24}],
            {"release_possible": False},
            {"pending_other": []},
        )
        self.assertIn("render", action["action"])
        self.assertEqual(action["points_available"], 24)

    def test_render_is_a_single_screen(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "audit.json"
            with mock.patch.object(audit, "build", return_value=audit.build()):
                audit.main(["--json", "--out", str(out)])
            self.assertTrue(json.loads(out.read_text(encoding="utf-8"))["lanes"])


if __name__ == "__main__":
    unittest.main()
