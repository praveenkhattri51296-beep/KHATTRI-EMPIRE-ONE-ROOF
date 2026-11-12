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
from autopilot.server import Dashboard
from main import cli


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
        self.assertIn("REFRESH READ-ONLY STATUS",html)
        self.assertIn("No remote control, OAuth, install or security bypass",html)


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
