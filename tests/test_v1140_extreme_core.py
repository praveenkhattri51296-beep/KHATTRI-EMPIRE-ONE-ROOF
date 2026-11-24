"""v11.40 hard core proof: fast sidecars, tight supervision, manifest, paper gates."""
import json
import tempfile
import unittest
from pathlib import Path

from deployment.ch1_ch2_worker import worker

ROOT = Path(__file__).resolve().parents[1]


class ExtremeCoreTests(unittest.TestCase):
    def test_sidecars_and_supervisor_use_fast_proven_cadence(self):
        table = {title: tail for title, _rel, tail in worker.FAST_SIDECAR_TABLE}
        self.assertIn("--interval", table["KHATTRI-DRIVE-MIRROR"])
        self.assertEqual(table["KHATTRI-DRIVE-MIRROR"][table["KHATTRI-DRIVE-MIRROR"].index("--interval") + 1], "5")
        self.assertEqual(table["KHATTRI-AUTO-UPDATER"][table["KHATTRI-AUTO-UPDATER"].index("--interval") + 1], "10")
        self.assertEqual(table["KHATTRI-KEEP-AWAKE"][table["KHATTRI-KEEP-AWAKE"].index("--interval") + 1], "30")
        self.assertIn("--tick", table["KHATTRI-SCHEDULER"])
        stale = {title: (stale_after, cooldown)
                 for title, _p, _k, stale_after, cooldown in worker.FAST_SUPERVISE_TABLE}
        self.assertLessEqual(stale["KHATTRI-DRIVE-MIRROR"][0], 60)
        self.assertLessEqual(stale["KHATTRI-AUTO-UPDATER"][0], 120)
        self.assertLessEqual(stale["KHATTRI-SCHEDULER"][0], 30)

        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp)
            (kit / "VERSION.json").write_text('{"version":"11.23.0"}', encoding="utf-8")
            self.assertIs(worker._active_sidecar_table(kit), worker.SIDECAR_TABLE)
            self.assertIs(worker._active_supervise_table(kit), worker.SUPERVISE_TABLE)
            (kit / "VERSION.json").write_text('{"version":"11.40.0"}', encoding="utf-8")
            self.assertIs(worker._active_sidecar_table(kit), worker.FAST_SIDECAR_TABLE)
            self.assertIs(worker._active_supervise_table(kit), worker.FAST_SUPERVISE_TABLE)

    def test_manifest_is_written_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "kit"
            runtime = root / "runtime"
            runtime.mkdir(parents=True)
            (root / "VERSION.json").write_text('{"version":"11.40.0"}', encoding="utf-8")
            (runtime / "heartbeat.json").write_text(
                json.dumps({"ok": True, "updated_at_utc": "2026-11-25T02:30:00Z",
                            "api_key": "MUST_NOT_COPY"}), encoding="utf-8")
            self.assertTrue(worker._write_system_manifest(root, runtime))
            doc = json.loads((runtime / "SYSTEM-MANIFEST.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["system"]["kit_version"], "11.40.0")
            self.assertTrue(doc["health"]["heartbeat_ok"])
            self.assertNotIn("MUST_NOT_COPY", json.dumps(doc))
            link = runtime / "manifest-link.json"
            try:
                link.symlink_to(runtime / "SYSTEM-MANIFEST.json")
                self.assertFalse(worker._write_system_manifest(root, link))
            except (OSError, NotImplementedError):
                pass

    def test_paper_gates_never_grant_real_money(self):
        base = {
            "ok": True, "cycle": 3, "publish_authorized": False,
            "auto_upload_enabled": False, "wipe_authorized": False,
            "delete_existing_videos": False, "trading_finance_access": False,
            "owner_signature_bound": False, "bridge_contract_verified": False,
            "pool_drives": [], "pool_drive_count": 0, "alert_hook": {},
            "stage1_ops": {}, "stage1_feeders": {}, "trading_paper": {
                "state": "reported", "paper_only": True,
                "fields": {
                    "feed_health": "LIVE", "paper_simulation_state": "DISABLED",
                    "paper_entries_enabled": "False", "paper_ledger_state": "MISSING_OR_INVALID",
                    "paper_pnl": None, "tests_passed": None, "drawdown_pct": None,
                    "readiness_pct": "0", "live_orders": "0",
                },
            },
        }
        readiness = worker._build_live_readiness(base, 3, ROOT)
        gates = readiness["trading_paper"]["gates"]
        self.assertFalse(gates["evidence_ready"])
        self.assertIn("simulation_enabled", gates["missing"])
        self.assertEqual(readiness["trading_paper"]["real_money_authorization"],
                         "OWNER_ONLY_NOT_GRANTED")

        perfect = dict(base)
        perfect["trading_paper"] = {
            "state": "reported", "paper_only": True,
            "fields": dict(base["trading_paper"]["fields"], **{
                "paper_simulation_state": "ENABLED", "paper_entries_enabled": "True",
                "paper_ledger_state": "VERIFIED", "paper_pnl": "123.45",
                "tests_passed": "192", "drawdown_pct": "2.5", "readiness_pct": "100",
            }),
        }
        gates2 = worker._build_live_readiness(perfect, 3, ROOT)["trading_paper"]["gates"]
        self.assertTrue(gates2["evidence_ready"])
        self.assertEqual(gates2["missing"], [])

    def test_phone_shows_paper_readiness_and_owner_lock(self):
        html = (ROOT / "live-status.html").read_text(encoding="utf-8")
        self.assertIn('id="paper_ready"', html)
        self.assertIn('id="real_money"', html)
        self.assertIn("LOCKED · OWNER GO", html)
        self.assertIn("pg.evidence_ready", html)


if __name__ == "__main__":
    unittest.main()
