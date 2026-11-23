import unittest
from pathlib import Path

from deployment.ch1_ch2_worker import worker

ROOT = Path(__file__).resolve().parents[1]


class LiveStatusTruthSafetyTests(unittest.TestCase):
    def test_readiness_exports_the_cycle_and_bridge_fields_used_by_the_ui(self):
        report = {
            "ok": False,
            "cycle": 4,
            "publish_authorized": False,
            "auto_upload_enabled": False,
            "wipe_authorized": False,
            "delete_existing_videos": False,
            "trading_finance_access": False,
            "owner_signature_bound": False,
            "bridge_contract_verified": False,
            "pool_drives": [],
            "pool_drive_count": 0,
            "checked_at_utc": "2026-11-21T00:00:00Z",
        }

        readiness = worker._build_live_readiness(report, 4, ROOT)

        self.assertFalse(readiness["cycle_ok"])
        self.assertFalse(readiness["bridge_contract_verified"])
        self.assertEqual(readiness["per_pillar_percent"], {
            "ch1": 0.0, "ch2": 0.0, "ig": 0.0, "fb": 0.0, "trade": 0.0,
        })

    def test_ui_consumes_the_worker_schema_and_fails_closed_on_staleness(self):
        html = (ROOT / "live-status.html").read_text(encoding="utf-8")

        self.assertIn("d.cycle_ok === true", html)
        self.assertIn("d.bridge_contract_verified === true", html)
        self.assertIn("d.per_pillar_percent || {}", html)
        self.assertNotIn("d.pool.per_pillar_percent", html)
        self.assertIn("MAX_STATUS_AGE_MS = 15 * 60 * 1000", html)
        self.assertIn("age <= MAX_STATUS_AGE_MS", html)
        self.assertIn("if(!resp.ok) throw", html)
        self.assertNotIn("If-None-Match", html)
        self.assertIn("STATUS STALE · HEALTH UNKNOWN", html)
        self.assertIn("fresh && d.laptop_live ? 'LIVE' : 'STALE'", html)


if __name__ == "__main__":
    unittest.main()
