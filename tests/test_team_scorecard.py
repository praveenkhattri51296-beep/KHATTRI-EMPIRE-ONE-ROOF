import json
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class TeamScorecardTests(unittest.TestCase):
    def test_team_governance_scores_are_honest_and_execution_stays_unscored(self):
        result=subprocess.run(["python3",str(ROOT/"scripts/team_scorecard.py")],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/team-scorecard.json").read_text())
        registry=json.loads((ROOT/"config/agent-registry.json").read_text())
        self.assertTrue(report["ok"])
        self.assertEqual(report["registry_integrity_score"],100)
        self.assertEqual(report["governance_readiness_score"],100)
        self.assertIsNone(report["team_execution_score"])
        self.assertEqual({row["id"] for row in report["agents"]},set(registry["creative_agents"]))
        self.assertTrue(all(row["current_task_score"] is None for row in report["agents"]))
        self.assertIn("No agent performance",report["truth"])

    def test_reference_scores_are_math_checked_and_evidence_capped(self):
        ledger=json.loads((ROOT/"toonbaazi/production/reference-intake-ledger.json").read_text())
        self.assertEqual(ledger["evidence_cap"],60)
        for row in ledger["entries"]:
            self.assertEqual(row["raw_score"],sum(row["scores"].values()))
            self.assertEqual(row["reported_score"],min(row["raw_score"],ledger["evidence_cap"]))
        self.assertIn("not completed external research",ledger["truth"])

if __name__=="__main__":unittest.main()
