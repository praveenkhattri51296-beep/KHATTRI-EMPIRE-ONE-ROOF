#!/usr/bin/env python3
"""Tests for the memory-loss fixes: the owner brief and the honest heartbeat.

These exist because the failure mode is subtle. A heartbeat that trusts file
mtime looks 100% forever; a brief that trusts memory drifts from the repo.
Both are pinned here.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


heartbeat = load("workflow_heartbeat")
brief = load("resume_brief")


class HeartbeatHonestyTests(unittest.TestCase):
    def test_timestamps_must_carry_a_timezone(self):
        self.assertIsNone(heartbeat._parse("2026-12-07T10:00:00"))
        self.assertIsNotNone(heartbeat._parse("2026-12-07T10:00:00Z"))
        self.assertIsNotNone(heartbeat._parse("2026-12-07T10:00:00+00:00"))
        self.assertIsNotNone(heartbeat._parse(1796500000))
        self.assertIsNone(heartbeat._parse(0))
        self.assertIsNone(heartbeat._parse(None))
        self.assertIsNone(heartbeat._parse("not a date"))

    def test_mtime_alone_is_not_freshness(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps({"schema": "X"}), encoding="utf-8")
            # Fresh mtime, no timestamp in the document: must not count.
            self.assertIsNone(heartbeat.evidence_age(json.loads(path.read_text()), path))

    def test_fresh_document_is_fresh_and_stale_is_not(self):
        now = datetime.now(timezone.utc)
        fresh = {"checked_at_utc": (now - timedelta(hours=1)).isoformat()}
        stale = {"checked_at_utc": (now - timedelta(hours=40)).isoformat()}
        self.assertLess(heartbeat.evidence_age(fresh, REPO_ROOT), 2 * 3600)
        self.assertGreater(heartbeat.evidence_age(stale, REPO_ROOT), 24 * 3600)

    def test_nested_event_timestamps_are_read(self):
        doc = {"recent": {"a": {"ts": 1796500000}, "b": {"ts": 1796600000}}}
        age = heartbeat.evidence_age(doc, REPO_ROOT)
        self.assertIsNotNone(age)

    def test_heartbeat_totals_are_arithmetic_not_claims(self):
        doc = heartbeat.build()
        self.assertEqual(doc["schema"], "WORKFLOW_HEARTBEAT_V1")
        self.assertEqual(doc["lanes_total"], len(doc["lanes"]))
        self.assertEqual(doc["lanes_passed"],
                         sum(1 for row in doc["lanes"] if row["status"] == "LIVE"))
        self.assertEqual(doc["percent"],
                         round(100.0 * doc["lanes_passed"] / doc["lanes_total"], 1))
        self.assertIs(doc["readonly"], True)
        self.assertIs(doc["publish_authorized"], False)

    def test_a_lane_needs_wiring_and_freshness(self):
        for row in heartbeat.build()["lanes"]:
            if row["status"] == "LIVE":
                self.assertTrue(row["wired"])
                self.assertTrue(row["fresh"])
            if row["status"] == "WIRED-IDLE":
                self.assertTrue(row["wired"])
                self.assertFalse(row["fresh"])

    def test_every_workflow_in_the_heartbeat_exists(self):
        for row in heartbeat.build()["lanes"]:
            self.assertTrue((REPO_ROOT / row["workflow"]).is_file(), row["workflow"])


class OwnerBriefTests(unittest.TestCase):
    def test_brief_carries_all_four_answers(self):
        text = brief.render()
        for heading in ("The numbers", "What is really running", "Blocked right now",
                        "Owner-only clicks", "Last work done", "Where the truth lives"):
            self.assertIn(heading, text)

    def test_brief_separates_built_from_running(self):
        text = brief.render()
        self.assertIn("Built-vs-running is not a contradiction", text)

    def test_brief_lists_only_real_owner_actions(self):
        self.assertTrue(brief.OWNER_ONLY)
        for action in brief.OWNER_ONLY:
            self.assertIsInstance(action, str)
            self.assertTrue(action.strip())

    def test_brief_does_not_invent_blockers(self):
        for item in brief.blockers():
            self.assertRegex(item, r"OWNER:|AGENT:")

    def test_brief_writes_the_file(self):
        self.assertEqual(brief.main(["--json"]), 0)
        target = REPO_ROOT / "OWNER-BRIEF.md"
        self.assertTrue(target.is_file())
        self.assertIn("OWNER BRIEF", target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
