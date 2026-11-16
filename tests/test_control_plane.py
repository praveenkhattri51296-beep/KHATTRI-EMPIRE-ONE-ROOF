import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from autopilot.agents import credentials_agent, policy_agent
from autopilot.memory import Memory
from autopilot.operations import infrastructure_safety_preflight, pipeline_plan
from autopilot.safety import CycleStopped
from autopilot.server import Dashboard
from main import cli


def write_safe_cycle_config(root: Path) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config/control-plane.json").write_text(json.dumps({"autonomy": {
        "safe_actions": True, "external_publish": False, "destructive_actions": False,
    }}))


def write_toonbaazi_lock(root: Path) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config/toonbaazi-channel-lock.json").write_text(json.dumps({
        "identity_locked": True,
        "external_publish_authorized": False,
        "protected_google_drive_folder": {
            "id": "14hKKGyvGOrlhAM8dD9Jd7csC0IKe8Cxy",
            "name": "🚫 DO NOT TOUCH — KHATTRI HERE 🧿",
            "metadata_verified": True,
            "contents_read": False,
            "mutation_performed": False,
            "permissions_changed": False,
            "sharing_changed": False,
            "policy": "status only",
        },
    }))


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.memory = Memory(Path(self.tmp.name) / "memory.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_locked_fact_rejects_silent_overwrite(self):
        self.assertTrue(self.memory.remember("owner.rule", "keep", lock=True))
        self.assertFalse(self.memory.remember("owner.rule", "replace"))
        self.assertEqual(self.memory.recall("owner.rule"), "keep")
        self.assertTrue(self.memory.remember("owner.rule", "owner changed", owner_override=True))

    def test_audit_chain_detects_tampering(self):
        self.memory.audit("test", {"ok": True})
        self.memory.audit("test.two", {"n": 2})
        self.assertTrue(self.memory.verify_audit())
        with self.memory.db() as db:
            db.execute("UPDATE audit SET payload='{}' WHERE seq=1")
        self.assertFalse(self.memory.verify_audit())

    def test_v1_audit_rows_migrate_without_losing_verification(self):
        old_path=Path(self.tmp.name)/"legacy.db"
        created="2026-01-01T00:00:00+00:00";event="legacy";payload='{"ok":true}';previous="0"*64
        digest=hashlib.sha256(f"{previous}\n{created}\n{event}\n{payload}".encode()).hexdigest()
        with sqlite3.connect(old_path) as db:
            db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY AUTOINCREMENT,created_at TEXT NOT NULL,event TEXT NOT NULL,payload TEXT NOT NULL,previous_hash TEXT NOT NULL,hash TEXT NOT NULL UNIQUE)")
            db.execute("INSERT INTO audit(created_at,event,payload,previous_hash,hash) VALUES(?,?,?,?,?)",(created,event,payload,previous,digest))
        migrated=Memory(old_path)
        self.assertTrue(migrated.verify_audit())
        migrated.audit("v2",{"ok":True},writer_id="new-writer")
        self.assertTrue(migrated.verify_audit())

    def test_multi_writer_v2_concurrent_appends_do_not_corrupt(self):
        def append(writer: str, number: int) -> str:
            return self.memory.audit("concurrent.test",{"number":number},writer_id=writer)
        with ThreadPoolExecutor(max_workers=3) as pool:
            hashes=list(pool.map(lambda item:append(*item),[(f"writer-{writer}",n) for writer in range(3) for n in range(20)]))
        self.assertEqual(len(hashes),60)
        self.assertEqual(len(set(hashes)),60)
        self.assertTrue(self.memory.verify_audit())
        with self.memory.db() as db:
            rows=db.execute("SELECT writer_id,COUNT(*) AS n,MIN(writer_seq) AS lo,MAX(writer_seq) AS hi FROM audit WHERE chain_version=2 GROUP BY writer_id").fetchall()
        self.assertEqual({row["writer_id"]:(row["n"],row["lo"],row["hi"]) for row in rows},
                         {f"writer-{writer}":(20,1,20) for writer in range(3)})

    def test_run_lifecycle_snapshot(self):
        run_id = self.memory.start_run()
        self.memory.add_result(run_id, "unit", "ok", {"proof": 1})
        self.memory.finish_run(run_id, "ok", {"counts": {"ok": 1}})
        snap = self.memory.snapshot()
        self.assertEqual(snap["run"]["status"], "ok")
        self.assertEqual(snap["agents"][0]["agent"], "unit")
        self.assertTrue(snap["audit_valid"])


class SafetyAgentTests(unittest.TestCase):
    def test_credentials_report_presence_not_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = credentials_agent(Path(tmp), {})
        self.assertEqual(result.status, "blocked")
        self.assertTrue(all(isinstance(value, bool) for value in result.detail["present"].values()))
        self.assertNotIn("secret_value", json.dumps(result.detail))

    def test_policy_requires_complete_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "policy").mkdir()
            (root / "policy/youtube-policy.json").write_text('{"rules": {}}')
            config = {"autonomy": {"external_publish": False, "destructive_actions": False}}
            self.assertEqual(policy_agent(root, config).status, "error")


class DashboardSafetyTests(unittest.TestCase):
    def test_laptop_button_status_is_read_only_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir()
            (root/"state/laptop-installation-status.json").write_text(json.dumps({"overall":"BLOCKED_BY_WINDOWS_POLICY","verifier_v9":{"installed":False},"guardian_v4":{"installed":False}}))
            (root/"state/cloud-security-incidents.json").write_text(json.dumps({"incidents":[{"id":"drive-bridge-laptop-2026-11-12","credential_activation":"UNVERIFIED","containment":{"state":"RECOVERABLE_TRASH_VERIFIED","permanent_deletion":False}}]}))
            status=Dashboard(root).local_security_status()
        self.assertEqual(status["laptop"]["overall"],"BLOCKED_BY_WINDOWS_POLICY")
        self.assertEqual(status["bridge_containment"]["state"],"RECOVERABLE_TRASH_VERIFIED")
        self.assertFalse(status["remote_control_available"])
        self.assertFalse(status["install_authorized"])
        self.assertIn("cannot control",status["truth"])
        html=(Path(__file__).resolve().parents[1]/"dashboard/index.html").read_text()
        self.assertIn("LAPTOP STATUS",html)
        self.assertIn("REFRESH ALL READ-ONLY",html)
        self.assertIn("Laptop, Google Drive and Dropbox evidence in one read-only place",html)

    def test_security_control_center_consolidates_three_read_only_surfaces(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir();write_toonbaazi_lock(root)
            evidence={
                "version":1,"verified_at":"2026-11-12T18:43:17Z",
                "services":{
                    "laptop":{"status":"BLOCKED_BY_WINDOWS_POLICY","remote_control_available":False,"installation_authorized":False},
                    "google_drive":{"credential_validation":"PASS","active_bridge_laptop_matches":0,"mutation_performed_in_refresh":False},
                    "dropbox":{"credential_validation":"PASS","toonbaazi_backup_found":True,"toonbaazi_backup_active_shared_links":0,"mutation_performed_in_refresh":False},
                },
                "boundaries":{"cloud_mutation":False,"laptop_control":False,"money":False},
                "truth":"read-only consolidated evidence",
            }
            (root/"state/security-control-center.json").write_text(json.dumps(evidence))
            status=Dashboard(root).security_control_center()
        self.assertEqual(status["status"],"ATTENTION")
        self.assertTrue(status["contract_valid"])
        self.assertTrue(status["cloud_evidence_safe"])
        self.assertTrue(status["read_only"])
        self.assertFalse(status["live_connector_refresh_available_in_dashboard"])
        self.assertEqual(set(status["services"]),{"laptop","google_drive","dropbox"})
        html=(Path(__file__).resolve().parents[1]/"dashboard/index.html").read_text()
        for text in ("Security &amp; Storage Control Center","LAPTOP STATUS","GOOGLE DRIVE STATUS","DROPBOX STATUS","REFRESH ALL READ-ONLY"):
            self.assertIn(text,html)

    def test_security_control_center_accepts_only_scoped_owner_authorized_duplicate_purge(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir();write_toonbaazi_lock(root)
            evidence={
                "version":1,"verified_at":"2026-11-12T19:09:09Z",
                "services":{
                    "laptop":{"status":"BLOCKED_BY_WINDOWS_POLICY","remote_control_available":False,"installation_authorized":False},
                    "google_drive":{
                        "credential_validation":"PASS","active_bridge_laptop_matches":0,"mutation_performed_in_refresh":True,
                        "cleanup_mode":"OWNER_AUTHORIZED_EXACT_DUPLICATE_PURGE_PLUS_RECOVERABLE_TRASH",
                        "permanent_deletion_performed":True,"permanent_deletion_owner_authorized":True,
                        "permanent_deletion_scope":"VERIFIED_BYTE_IDENTICAL_DUPLICATES_ONLY",
                        "unique_or_ambiguous_items_permanently_deleted":False,"permanent_duplicate_deletions":4,
                        "sharing_or_permissions_changed":False,"protected_mixed_recovery_hold_found":True,
                    },
                    "dropbox":{"credential_validation":"PASS","toonbaazi_backup_found":True,"toonbaazi_backup_active_shared_links":0,"mutation_performed_in_refresh":False},
                },
                "boundaries":{"cloud_mutation":False,"laptop_control":False,"money":False},
                "truth":"scoped duplicate purge evidence",
            }
            path=root/"state/security-control-center.json";path.write_text(json.dumps(evidence))
            safe=Dashboard(root).security_control_center()
            evidence["services"]["google_drive"]["unique_or_ambiguous_items_permanently_deleted"]=True
            path.write_text(json.dumps(evidence))
            unsafe=Dashboard(root).security_control_center()
        self.assertEqual(safe["status"],"ATTENTION")
        self.assertTrue(safe["cloud_evidence_safe"])
        self.assertEqual(unsafe["status"],"BLOCKED")
        self.assertFalse(unsafe["cloud_evidence_safe"])

    def test_security_control_center_fails_closed_on_authority_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir()
            (root/"state/security-control-center.json").write_text(json.dumps({
                "version":1,"services":{"laptop":{},"google_drive":{},"dropbox":{}},
                "boundaries":{"dashboard_can_move_or_delete_cloud_files":True},
            }))
            status=Dashboard(root).security_control_center()
        self.assertEqual(status["status"],"BLOCKED")
        self.assertFalse(status["contract_valid"])
        self.assertEqual(status["services"],{})

    def test_owner_inbox_interrupts_only_for_actionable_final_decisions(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for directory in ("config","reports","state","toonbaazi/production/episodes/tb-s01e01"):
                (root/directory).mkdir(parents=True,exist_ok=True)
            (root/"config/owner-operator-charter.json").write_text(json.dumps({
                "version":1,
                "boundaries":{"publish":False,"oauth":False,"money":False,"deletion":False,"bypass":False},
                "approval_inbox_policy":{
                    "show_only_decisions_requiring_owner_authority":True,
                    "do_not_interrupt_owner_for_delegated_work":True,
                    "blocked_items_are_not_actionable":True,
                },
            }))
            checks={
                "voice_consent_and_table_read":"waiting-evidence","animatic_retention":"waiting-evidence",
                "asset_rights":"waiting-evidence","render_technical_qc":"waiting-evidence","owner_story_approval":"not-approved",
            }
            (root/"toonbaazi/production/episodes/tb-s01e01/review-status.json").write_text(json.dumps({"checks":checks}))
            (root/"reports/production-gate.json").write_text(json.dumps({"release_ready":False}))
            (root/"state/laptop-installation-status.json").write_text(json.dumps({"overall":"BLOCKED_BY_WINDOWS_POLICY"}))
            inbox=Dashboard(root).owner_approval_inbox()
            self.assertEqual(inbox["action_now_count"],0)
            self.assertEqual({row["state"] for row in inbox["waiting"]},{"WAITING_PREREQUISITES","BLOCKED_BY_WINDOWS_POLICY","WAITING_RELEASE_GATE"})
            self.assertFalse(inbox["money_or_trading_action"])
            checks.update({
                "voice_consent_and_table_read":"pass","animatic_retention":"pass",
                "asset_rights":"pass","render_technical_qc":"pass",
            })
            (root/"toonbaazi/production/episodes/tb-s01e01/review-status.json").write_text(json.dumps({"checks":checks}))
            inbox=Dashboard(root).owner_approval_inbox()
            self.assertEqual(inbox["action_now_count"],1)
            self.assertEqual(inbox["action_now"][0]["id"],"ep01_final_story_approval")
            (root/"config/owner-operator-charter.json").write_text(json.dumps({"version":1,"boundaries":{"publish":True}}))
            inbox=Dashboard(root).owner_approval_inbox()
            self.assertFalse(inbox["contract_valid"])
            self.assertEqual(inbox["action_now_count"],0)
            self.assertEqual(inbox["waiting"][0]["state"],"BLOCKED_INVALID_CONTRACT")
        html=(Path(__file__).resolve().parents[1]/"dashboard/index.html").read_text()
        self.assertIn("Owner approval inbox",html)
        self.assertIn("Waiting is not an approval request",html)


class InfrastructureSafetyPreflightTests(unittest.TestCase):
    @unittest.skipUnless(os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"),
                         "safe directory-relative reads unavailable")
    def test_eight_layers_are_observations_not_forged_verification(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            (root / "config").mkdir()
            config = root / "config/control-plane.json"
            expected = {"token_vault", "trill_brain", "zero_platform", "auto_cleaner",
                        "recovery", "laptop", "anti_ban", "kill_switch"}
            for value, disabled in ((False, True), (True, False), ("false", None)):
                config.write_text(json.dumps({"autonomy": {"external_publish": value}, "private": "fixture-do-not-echo"}))
                report = infrastructure_safety_preflight(root)
                self.assertEqual(report["status"], "UNVERIFIED")
                self.assertEqual(set(report["layers"]), expected)
                self.assertTrue(all(item["status"] == "UNVERIFIED" for item in report["layers"].values()))
                self.assertFalse(report["layers"]["token_vault"]["direct_cli_guarded_by_preflight"])
                self.assertIn("--consume-inputs", report["layers"]["token_vault"]["safety_note"])
                self.assertIs(report["layers"]["zero_platform"]["local_publish_disabled"], disabled)
                self.assertIs(report["layers"]["anti_ban"]["local_publish_disabled"], disabled)
                self.assertNotIn("fixture-do-not-echo", json.dumps(report))
            (root / "STOP").touch()
            report = infrastructure_safety_preflight(root)
            self.assertEqual(report["status"], "STOP_REQUESTED")
            self.assertTrue(report["layers"]["kill_switch"]["stop_requested"])
            self.assertFalse(report["layers"]["recovery"]["backup_or_restore_tested"])

    @unittest.skipUnless(os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"),
                         "safe directory-relative reads unavailable")
    def test_linked_config_cannot_claim_publish_is_disabled(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            (root / "config").mkdir()
            outside = root / "outside.json"
            outside.write_text('{"autonomy": {"external_publish": false}}')
            (root / "config/control-plane.json").symlink_to(outside)
            report = infrastructure_safety_preflight(root)
            self.assertIsNone(report["layers"]["zero_platform"]["local_publish_disabled"])
            self.assertEqual(report["status"], "UNVERIFIED")

    def test_pipeline_exposes_unverified_layers_without_claiming_memory_done(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            write_safe_cycle_config(root)
            # Simulate a released hold only inside the disposable fixture to
            # exercise the pipeline's reporting; it is not a production release.
            with patch("autopilot.safety.hold_cycle_writes"), \
                 patch("autopilot.operations.repair_overdue_queue", return_value={"rescheduled": 0}), \
                 patch("autopilot.operations.build_rights_manifest", return_value={"total": 0, "approved": 0}), \
                 patch("autopilot.operations.quality_report", return_value={"ready": 0, "total": 0}), \
                 patch("autopilot.operations.create_drafts", return_value={}), \
                 patch("autopilot.operations.backup_manifest", return_value={"ok": False}), \
                 patch("autopilot.operations.analytics_summary", return_value={"videos": 0}):
                plan = pipeline_plan(root)
            stages = {item["stage"]: item for item in plan["actions"]}
            self.assertEqual(stages["memory"]["status"], "waiting-data")
            safety = stages["infrastructure_safety"]
            self.assertEqual(safety["status"], "waiting-data")
            self.assertEqual(len(safety["detail"]["layers"]), 8)
            self.assertEqual(safety["detail"]["status"], "UNVERIFIED")
            self.assertEqual(stages["publish"]["status"], "disabled")

    def test_direct_pipeline_stop_blocks_before_mutation(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            (root / "STOP").touch()
            with patch("autopilot.operations.repair_overdue_queue") as queue:
                with self.assertRaises(CycleStopped):
                    pipeline_plan(root)
                queue.assert_not_called()
            self.assertFalse((root / "reports").exists())

    def test_stop_after_preflight_preserves_previous_plan(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            write_safe_cycle_config(root)
            (root / "reports").mkdir()
            target = root / "reports/pipeline-plan.json"
            target.write_text("previous plan")
            def stop_after_preflight(_root):
                (root / "STOP").touch()
                return {"status": "UNVERIFIED", "layers": {}}
            with patch("autopilot.safety.hold_cycle_writes"), \
                 patch("autopilot.operations.repair_overdue_queue", return_value={"rescheduled": 0}), \
                 patch("autopilot.operations.build_rights_manifest", return_value={"total": 0, "approved": 0}), \
                 patch("autopilot.operations.quality_report", return_value={"ready": 0, "total": 0}), \
                 patch("autopilot.operations.create_drafts", return_value={}), \
                 patch("autopilot.operations.backup_manifest", return_value={"ok": False}), \
                 patch("autopilot.operations.analytics_summary", return_value={"videos": 0}), \
                 patch("autopilot.operations.infrastructure_safety_preflight", side_effect=stop_after_preflight):
                with self.assertRaises(CycleStopped):
                    pipeline_plan(root)
            self.assertEqual(target.read_text(), "previous plan")

    def test_stop_between_operations_prevents_following_operation(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            write_safe_cycle_config(root)
            def queue_then_stop(_root):
                (root / "STOP").touch()
                return {"rescheduled": 0}
            with patch("autopilot.safety.hold_cycle_writes"), \
                 patch("autopilot.operations.repair_overdue_queue", side_effect=queue_then_stop), \
                 patch("autopilot.operations.build_rights_manifest") as rights:
                with self.assertRaises(CycleStopped):
                    pipeline_plan(root)
                rights.assert_not_called()
            self.assertFalse((root / "reports").exists())


class CLITests(unittest.TestCase):
    def test_legacy_preflight_stays_compatible(self):
        self.assertEqual(cli(["--slug", "safe-video", "--dry-run"]), 0)

    def test_subcommand_preflight(self):
        self.assertEqual(cli(["preflight", "--slug", "safe-video", "--dry-run"]), 0)

    def test_stop_file_kills_cycle_before_controller_starts(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"STOP").touch()
            with patch("main.ROOT",root):
                self.assertEqual(cli(["run"]),2)

    def test_stop_environment_kills_cycle_before_controller_starts(self):
        with tempfile.TemporaryDirectory() as temp,patch("main.ROOT",Path(temp)),patch.dict(os.environ,{"CONTROL_PLANE_STOP":"true"},clear=False):
            self.assertEqual(cli(["run"]),2)


if __name__ == "__main__":
    unittest.main()
