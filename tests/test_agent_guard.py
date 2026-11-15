import json
import subprocess
import unittest
from pathlib import Path

from autopilot.agents import AGENTS

ROOT=Path(__file__).resolve().parents[1]


class AgentGuardTests(unittest.TestCase):
    def test_exact_registry_matches_current_runtime_and_creative_agents(self):
        registry=json.loads((ROOT/"config/agent-registry.json").read_text(encoding="utf-8"))
        creative=json.loads((ROOT/"toonbaazi/creative-agents.json").read_text(encoding="utf-8"))
        self.assertEqual({agent.__name__ for agent in AGENTS},set(registry["runtime_agents"]))
        self.assertEqual({item["id"] for item in creative["agents"]},set(registry["creative_agents"]))
        self.assertEqual(len(registry["runtime_agents"]),12)
        self.assertEqual(len(registry["creative_agents"]),22)

    def test_guard_passes_and_has_no_mutation_authority(self):
        result=subprocess.run(["python3",str(ROOT/"scripts/agent_guard.py")],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/agent-guard.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertFalse(report["retired_family_hits"])
        self.assertFalse(any(report["boundaries"].values()))

    def test_agent_guard_step_is_legacy_pr64_only(self):
        workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
        audit=workflow.split("\n  audit:\n",1)[1].split("\n  scoped_pr:\n",1)[0]
        self.assertIn("if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}",audit)
        self.assertIn("python scripts/agent_guard.py",audit)


if __name__=="__main__":unittest.main()
