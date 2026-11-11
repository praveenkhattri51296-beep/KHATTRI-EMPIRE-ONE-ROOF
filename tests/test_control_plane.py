import json
import tempfile
import unittest
from pathlib import Path

from autopilot.agents import credentials_agent, policy_agent
from autopilot.memory import Memory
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


class CLITests(unittest.TestCase):
    def test_legacy_preflight_stays_compatible(self):
        self.assertEqual(cli(["--slug", "safe-video", "--dry-run"]), 0)

    def test_subcommand_preflight(self):
        self.assertEqual(cli(["preflight", "--slug", "safe-video", "--dry-run"]), 0)


if __name__ == "__main__":
    unittest.main()
