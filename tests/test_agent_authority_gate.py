"""Every agent is bounded. These tests try to break that bound."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import agent_authority_gate as gate  # noqa: E402

CONFIGS = ("agent-authority-matrix.json", "agent-registry.json",
           "canon-execution-lock.json")


class RealTreeTests(unittest.TestCase):
    def test_the_gate_passes_on_this_repo(self):
        result = gate.evaluate(ROOT)
        self.assertTrue(result["ok"], result["failures"])

    def test_every_registered_agent_is_bounded(self):
        matrix = json.loads((ROOT / "config" / "agent-authority-matrix.json").read_text())
        registry = json.loads((ROOT / "config" / "agent-registry.json").read_text())
        listed = {row["agent"] for row in matrix["agents"]}
        expected = set(registry["runtime_agents"]) | set(registry["creative_agents"])
        self.assertEqual(listed, expected)

    def test_no_agent_may_publish_trade_spend_or_read_secrets(self):
        matrix = json.loads((ROOT / "config" / "agent-authority-matrix.json").read_text())
        for row in matrix["agents"]:
            for right in ("publish", "trade", "spend", "secrets"):
                with self.subTest(agent=row["agent"], right=right):
                    self.assertIs(row[right], False)

    def test_every_agent_has_a_numeric_limit(self):
        matrix = json.loads((ROOT / "config" / "agent-authority-matrix.json").read_text())
        for row in matrix["agents"]:
            with self.subTest(agent=row["agent"]):
                self.assertIsInstance(row["max_concurrent_tasks"], int)
                self.assertGreaterEqual(row["max_concurrent_tasks"], 1)
                self.assertIsInstance(row["max_files_written_per_run"], int)

    def test_lifetime_free_is_asserted(self):
        matrix = json.loads((ROOT / "config" / "agent-authority-matrix.json").read_text())
        self.assertIs(matrix["lifetime_free"]["paid_dependency_allowed"], False)
        self.assertIs(matrix["lifetime_free"]["laptop_required"], False)

    def test_trading_matches_the_canon_lock(self):
        matrix = json.loads((ROOT / "config" / "agent-authority-matrix.json").read_text())
        canon = json.loads((ROOT / "config" / "canon-execution-lock.json").read_text())
        self.assertEqual(matrix["trading_lock"]["live_access"], canon["live_access"])
        self.assertEqual(matrix["trading_lock"]["agent_access"], canon["agent_access"])


class TamperTests(unittest.TestCase):
    """Copy the configs, break one thing, and confirm the gate refuses."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        for name in CONFIGS:
            shutil.copy(ROOT / "config" / name, self.root / "config" / name)

    def tearDown(self):
        self.tmp.cleanup()

    def _edit(self, name, mutate):
        path = self.root / "config" / name
        doc = json.loads(path.read_text())
        mutate(doc)
        path.write_text(json.dumps(doc))

    def test_publish_granted_to_one_agent_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["agents"][0].update(publish=True))
        result = gate.evaluate(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("publish" in f for f in result["failures"]))

    def test_trading_granted_to_one_agent_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["agents"][3].update(trade=True))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_secrets_granted_to_a_tier_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["tiers"]["maker"].update(secrets=True))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_missing_agent_fails(self):
        self._edit("agent-authority-matrix.json", lambda d: d["agents"].pop())
        result = gate.evaluate(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("registry" in f for f in result["failures"]))

    def test_bogus_agent_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["agents"].append({"agent": "ghost_agent", "tier": "maker",
                                                 "publish": False, "trade": False,
                                                 "spend": False, "secrets": False}))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_paid_dependency_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["lifetime_free"].update(paid_dependency_allowed=True))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_laptop_requirement_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["lifetime_free"].update(laptop_required=True))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_open_trading_lock_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["trading_lock"].update(live_access=True))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_tier_without_a_limit_fails(self):
        self._edit("agent-authority-matrix.json",
                   lambda d: d["tiers"]["lead"].update(max_concurrent_tasks="unlimited"))
        self.assertFalse(gate.evaluate(self.root)["ok"])

    def test_missing_matrix_fails_closed(self):
        (self.root / "config" / "agent-authority-matrix.json").unlink()
        self.assertFalse(gate.evaluate(self.root)["ok"])


if __name__ == "__main__":
    unittest.main()
