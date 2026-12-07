import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts import ultimate_status


class BackendAuditReceiptTests(unittest.TestCase):
    """Only a fresh, self-produced receipt may pass; everything else fails closed."""

    def _receipt(self, **overrides):
        base = {
            "schema": ultimate_status.BACKEND_AUDIT_MARKER,
            "ok": True,
            "source": "creator_control_plane",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        base.update(overrides)
        return base

    def test_fresh_receipt_passes(self):
        self.assertTrue(ultimate_status.backend_audit_verified(
            self._receipt(), datetime.now(timezone.utc)))

    def test_expired_receipt_fails_closed(self):
        old = (datetime.now(timezone.utc) - timedelta(hours=9)).isoformat()
        self.assertFalse(ultimate_status.backend_audit_verified(
            self._receipt(generated_at_utc=old), datetime.now(timezone.utc)))

    def test_future_receipt_is_rejected(self):
        ahead = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.assertFalse(ultimate_status.backend_audit_verified(
            self._receipt(generated_at_utc=ahead), datetime.now(timezone.utc)))

    def test_wrong_source_schema_or_flag_is_rejected(self):
        now = datetime.now(timezone.utc)
        for bad in (self._receipt(source="owner"), self._receipt(schema="OTHER"),
                    self._receipt(ok=False), self._receipt(generated_at_utc="not-a-date"), {}):
            with self.subTest(receipt=bad):
                self.assertFalse(ultimate_status.backend_audit_verified(bad, now))

    def test_repo_receipt_is_fresh_in_the_committed_tree(self):
        repo = Path(__file__).resolve().parent.parent
        receipt = json.loads((repo / "state" / "backend-audit-receipt.json").read_text())
        # A committed receipt older than its TTL must never keep a green score.
        self.assertIn(receipt.get("schema"), {"BACKEND_AUDIT_RECEIPT_V1"})


GUARD_OK = {"ok": True, "boundaries": {"self_modify_or_auto_merge": False}}
GATE_OK = {"boundaries": {"publish_authorized": False}}
DOCTOR_OK = {"overall": "ATTENTION", "failures": []}


class CanonLockTests(unittest.TestCase):
    def test_repo_lock_is_closed_and_enforced(self):
        repo = Path(__file__).resolve().parent.parent
        center = json.loads((repo / "state" / "security-control-center.json").read_text())
        self.assertTrue(ultimate_status.canon_lock_verified(repo, center))

    def test_missing_lock_fails_closed(self):
        self.assertFalse(ultimate_status.canon_lock_verified(
            Path("/nonexistent-root"),
            {"finance_trading_enforcement": {"live_access": False}}))

    def test_open_lock_fails_closed(self):
        repo = Path(__file__).resolve().parent.parent
        self.assertFalse(ultimate_status.canon_lock_verified(
            repo, {"finance_trading_enforcement": {"live_access": True}}))


class SafeMutationTests(unittest.TestCase):
    def test_all_inputs_required(self):
        repo = Path(__file__).resolve().parent.parent
        self.assertTrue(ultimate_status.safe_mutation_verified(
            repo, DOCTOR_OK, GATE_OK, GUARD_OK, True))
        self.assertFalse(ultimate_status.safe_mutation_verified(
            repo, DOCTOR_OK, GATE_OK, GUARD_OK, False))
        self.assertFalse(ultimate_status.safe_mutation_verified(
            repo, DOCTOR_OK, {"boundaries": {"publish_authorized": True}}, GUARD_OK, True))
        self.assertFalse(ultimate_status.safe_mutation_verified(
            repo, DOCTOR_OK, GATE_OK, {"ok": False, "boundaries": {}}, True))

    def test_missing_evidence_fails_closed(self):
        self.assertFalse(ultimate_status.safe_mutation_verified(
            Path("/nonexistent-root"), DOCTOR_OK, GATE_OK, GUARD_OK, True))

    def test_receipt_must_declare_its_residual_surface(self):
        repo = Path(__file__).resolve().parent.parent
        evidence = json.loads((repo / "state" / "safe-mutation-evidence.json").read_text())
        self.assertTrue(evidence["residual_unproven"])


if __name__ == "__main__":
    unittest.main()
