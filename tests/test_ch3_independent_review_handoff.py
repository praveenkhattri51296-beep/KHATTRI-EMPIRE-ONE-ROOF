from __future__ import annotations

import hashlib
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.ch3_independent_review_handoff import build_review_packet  # noqa: E402


class CH3IndependentReviewHandoffTests(unittest.TestCase):
    def _draft(self) -> dict:
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        snapshot = "A synthetic source snapshot for citation-coverage testing."
        return {
            "schema": "CH3_RESEARCH_DRAFT_V1",
            "draft_id": "CH3-REVIEW-001",
            "draft_placeholder": False,
            "source_channel": "CH3",
            "source_evidence": {
                "schema": "CH3_SOURCE_EVIDENCE_V1",
                "sources": [{
                    "source_id": "SRC-001",
                    "url": "https://example.org/research?access_token=must-not-appear#section",
                    "title": "Synthetic research source",
                    "snapshot_text": snapshot,
                    "content_sha256": hashlib.sha256(snapshot.encode()).hexdigest(),
                    "captured_at_utc": "2026-11-30T11:00:00Z",
                }],
                "claims": [{
                    "claim_id": "CLM-001",
                    "text": "A clearly marked synthetic claim for reviewer handoff.",
                    "source_ids": ["SRC-001"],
                }],
            },
            "test_now": now,
        }

    def test_handoff_is_claim_source_bound_but_never_a_fact_check_or_approval(self):
        draft = self._draft()
        now = draft.pop("test_now")
        packet = build_review_packet(draft, now=now)
        self.assertEqual(packet["state"], "REVIEW_PACKET_READY_NOT_FACT_CHECKED")
        self.assertEqual(packet["claim_count"], 1)
        self.assertEqual(packet["source_count"], 1)
        self.assertEqual(packet["claims"][0]["citations"][0]["source_id"], "SRC-001")
        self.assertEqual(
            packet["claims"][0]["citations"][0]["url_without_query_or_fragment"],
            "https://example.org/research",
        )
        self.assertNotIn("access_token", str(packet))
        self.assertNotIn("snapshot_text", str(packet))
        self.assertFalse(packet["source_snapshots_in_packet"])
        self.assertEqual(packet["review"]["assignment_state"], "NOT_ASSIGNED")
        self.assertFalse(packet["review"]["independent_review_verified"])
        self.assertFalse(packet["fact_accuracy_verified"])
        self.assertFalse(packet["rights_cleared"])
        self.assertFalse(packet["publishing_authorized"])

    def test_placeholder_or_wrong_channel_draft_does_not_get_a_review_packet(self):
        draft = self._draft()
        draft["draft_placeholder"] = True
        packet = build_review_packet(draft, now=draft.pop("test_now"))
        self.assertEqual(packet["state"], "BLOCKED_DRAFT_NOT_READY_FOR_REVIEW")
        self.assertEqual(packet["claims"], [])
        self.assertFalse(packet["fact_accuracy_verified"])

        draft = self._draft()
        draft["source_channel"] = "CH2"
        packet = build_review_packet(draft, now=draft.pop("test_now"))
        self.assertEqual(packet["state"], "BLOCKED_DRAFT_NOT_READY_FOR_REVIEW")
        self.assertFalse(packet["publishing_authorized"])

    def test_empty_or_invalid_citation_evidence_is_a_hold_not_a_pass(self):
        draft = self._draft()
        now = draft.pop("test_now")
        draft["source_evidence"]["sources"] = []
        packet = build_review_packet(draft, now=now)
        self.assertEqual(packet["state"], "BLOCKED_CITATION_COVERAGE")
        self.assertEqual(packet["claims"], [])
        self.assertFalse(packet["fact_accuracy_verified"])

    def test_invalid_identity_and_non_draft_inputs_fail_closed(self):
        self.assertEqual(build_review_packet(None)["state"], "BLOCKED_INVALID_DRAFT")
        draft = self._draft()
        draft["draft_id"] = "../outside"
        packet = build_review_packet(draft, now=draft.pop("test_now"))
        self.assertEqual(packet["state"], "BLOCKED_INVALID_DRAFT_ID")
        self.assertIsNone(packet["draft_id"])


if __name__ == "__main__":
    unittest.main()
