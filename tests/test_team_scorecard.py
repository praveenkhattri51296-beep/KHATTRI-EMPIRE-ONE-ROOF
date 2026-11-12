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
        self.assertEqual(report["reference_discovery"],{"domains":14,"pending":14,"completed_external_research":0})
        self.assertIn("No agent performance",report["truth"])

    def test_reference_scores_are_math_checked_and_evidence_capped(self):
        ledger=json.loads((ROOT/"toonbaazi/production/reference-intake-ledger.json").read_text())
        self.assertEqual(ledger["evidence_cap"],60)
        for row in ledger["entries"]:
            self.assertEqual(row["raw_score"],sum(row["scores"].values()))
            self.assertEqual(row["reported_score"],min(row["raw_score"],ledger["evidence_cap"]))
        self.assertIn("not completed external research",ledger["truth"])
        pushpa=next(row for row in ledger["entries"] if row["id"]=="pushpa_rooted_defiance")
        self.assertEqual(pushpa["raw_score"],79)
        self.assertEqual(pushpa["reported_score"],60)

    def test_reference_discovery_and_executive_coordination_do_not_fake_research_or_approval(self):
        discovery=json.loads((ROOT/"toonbaazi/production/reference-discovery-policy.json").read_text())
        orchestration=json.loads((ROOT/"toonbaazi/production/executive-orchestration-charter.json").read_text())
        self.assertGreaterEqual(len(discovery["discovery_domains"]),14)
        self.assertEqual({row["id"] for row in discovery["discovery_domains"]},{row["domain"] for row in discovery["research_backlog"]})
        self.assertTrue(all(row["status"]=="pending_lawful_multi_source_research" for row in discovery["research_backlog"]))
        self.assertIn("does not need to list every famous actor",discovery["answer_to_owner"])
        self.assertTrue(any("self-award" in row for row in orchestration["coordinator_may_not"]))
        self.assertIn("never a score",orchestration["satisfaction_rule"])

if __name__=="__main__":unittest.main()
