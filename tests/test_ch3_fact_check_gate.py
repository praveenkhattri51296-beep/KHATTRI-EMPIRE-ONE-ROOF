import hashlib
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_fact_check_gate as gate  # noqa: E402


class TestCh3FactCheckGate(unittest.TestCase):
    NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)

    def _evidence(self, **source_overrides):
        snapshot = "A synthetic test source snapshot for attribution coverage tests."
        source = {
            "source_id": "SRC-001",
            "title": "Synthetic test source",
            "url": "https://example.test/research-note",
            "captured_at_utc": (self.NOW - timedelta(hours=1)).isoformat(),
            "snapshot_text": snapshot,
            "content_sha256": hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
        }
        source.update(source_overrides)
        return {
            "schema": "CH3_SOURCE_EVIDENCE_V1",
            "sources": [source],
            "claims": [{
                "claim_id": "CLAIM-001",
                "text": "The synthetic example claim maps to the preserved test snapshot.",
                "source_ids": ["SRC-001"],
            }],
        }

    def test_fresh_hash_bound_evidence_passes_coverage_but_not_fact_verification(self):
        report = gate.evaluate_evidence(self._evidence(), now=self.NOW)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["state"], "CITATION_COVERAGE_PASS_NOT_FACT_VERIFIED")
        self.assertFalse(report["fact_accuracy_verified"])

    def test_snapshot_tampering_is_rejected(self):
        evidence = self._evidence(snapshot_text="changed after hashing")
        report = gate.evaluate_evidence(evidence, now=self.NOW)
        self.assertFalse(report["ok"])
        self.assertTrue(any("does not match" in failure for failure in report["failures"]))

    def test_stale_source_is_rejected(self):
        evidence = self._evidence(
            captured_at_utc=(self.NOW - timedelta(days=31)).isoformat()
        )
        report = gate.evaluate_evidence(evidence, now=self.NOW)
        self.assertFalse(report["ok"])
        self.assertTrue(any("older than" in failure for failure in report["failures"]))

    def test_claim_without_source_is_rejected(self):
        evidence = self._evidence()
        evidence["claims"][0]["source_ids"] = []
        report = gate.evaluate_evidence(evidence, now=self.NOW)
        self.assertFalse(report["ok"])
        self.assertTrue(any("no source_ids" in failure for failure in report["failures"]))

    def test_unknown_source_reference_is_rejected(self):
        evidence = self._evidence()
        evidence["claims"][0]["source_ids"] = ["SRC-DOES-NOT-EXIST"]
        report = gate.evaluate_evidence(evidence, now=self.NOW)
        self.assertFalse(report["ok"])
        self.assertTrue(any("unknown source" in failure for failure in report["failures"]))

    def test_missing_evidence_and_claim_inventory_fail_closed(self):
        report = gate.evaluate_evidence(None, now=self.NOW)
        self.assertFalse(report["ok"])
        evidence = self._evidence()
        evidence["claims"] = []
        report = gate.evaluate_evidence(evidence, now=self.NOW)
        self.assertFalse(report["ok"])
        self.assertTrue(any("at least one sourced claim" in failure for failure in report["failures"]))

    def test_non_https_or_credential_bearing_source_is_rejected(self):
        for url in (
            "http://example.test/research-note",
            "https://user:password@example.test/research-note",
            "https://[invalid-host/research-note",
        ):
            with self.subTest(url=url):
                report = gate.evaluate_evidence(self._evidence(url=url), now=self.NOW)
                self.assertFalse(report["ok"])
                self.assertTrue(any("https URL" in failure for failure in report["failures"]))

    def test_naive_evaluation_clock_fails_closed(self):
        report = gate.evaluate_evidence(self._evidence(), now=datetime(2026, 11, 30, 12, 0))
        self.assertFalse(report["ok"])
        self.assertTrue(any("timezone-aware" in failure for failure in report["failures"]))


if __name__ == "__main__":
    unittest.main()
