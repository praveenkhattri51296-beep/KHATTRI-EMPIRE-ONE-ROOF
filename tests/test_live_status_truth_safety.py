import json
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
            "ch1": 0.0, "ch2": 0.0, "ch3": 0.0, "ig": 0.0, "fb": 0.0, "trade": 0.0,
        })

    def test_worker_cycle_and_contract_do_not_prove_laptop_or_phone_reachability(self):
        report = {"ok": True, "bridge_contract_verified": True, "kit_version": "11.27"}
        source = worker._build_live_readiness(report, 4, ROOT)
        self.assertIsNone(source["kit_version"])
        self.assertIsNone(source["laptop_live"])
        self.assertIsNone(source["phone_bridge_ok"])
        self.assertIs(source["cycle_ok"], True)
        self.assertIs(source["bridge_contract_verified"], True)
        packaged = worker._build_live_readiness(report, 4, ROOT, kit_version="11.9044.0")
        self.assertEqual(packaged["kit_version"], "11.9044.0")
        self.assertIsNone(worker._build_live_readiness(report, 4, ROOT, kit_version="legacy")["kit_version"])

    def test_ui_consumes_the_worker_schema_and_fails_closed_on_staleness(self):
        html = (ROOT / "live-status.html").read_text(encoding="utf-8")

        self.assertIn("d.cycle_ok === true", html)
        self.assertIn("d.bridge_contract_verified === true", html)
        self.assertIn("d.per_pillar_percent || {}", html)
        self.assertNotIn("d.pool.per_pillar_percent", html)
        self.assertIn("MAX_STATUS_AGE_MS = 15 * 60 * 1000", html)
        self.assertIn("PAPER_MAX_AGE_MS = 180 * 1000", html)
        self.assertIn("age >= 0 && age <= limit", html)
        self.assertIn("if(!resp.ok) throw", html)
        self.assertNotIn("If-None-Match", html)
        self.assertIn("clearSnapshot('STATUS STALE · HEALTH UNKNOWN'", html)
        self.assertIn("clearSnapshot('STATUS UNAVAILABLE · HEALTH UNKNOWN'", html)
        self.assertIn("SNAPSHOT · HEALTH UNVERIFIED", html)
        self.assertIn("OFF · REPORTED", html)
        self.assertIn("statusIsFresh(paper.updated, PAPER_MAX_AGE_MS)", html)
        self.assertIn("if(active) return;", html)
        self.assertIn("window.addEventListener('offline'", html)
        self.assertNotIn("HEALTHY — VERIFIED", html)
        self.assertNotIn("Attach D:/", html)
        self.assertNotIn("one_tap_next_action", html)
        config = json.loads((ROOT / 'config/operator-command-contract.json').read_bytes())
        master = config['ecosystem_index']['canonical_source_of_truth']['owner_rules_document']
        self.assertIn(f'https://docs.google.com/document/d/{master["drive_file_id"]}/edit', html)


if __name__ == "__main__":
    unittest.main()
