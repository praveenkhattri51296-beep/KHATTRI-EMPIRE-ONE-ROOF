#!/usr/bin/env python3
"""Generate an evidence-only Toonbaazi team accountability report."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/team-scorecard.json"

def load(path:Path)->dict:
    return json.loads(path.read_text(encoding="utf-8"))

def main()->int:
    agents=load(ROOT/"toonbaazi/creative-agents.json")
    registry=load(ROOT/"config/agent-registry.json")
    contract=load(ROOT/"toonbaazi/production/team-accountability-system.json")
    board=load(ROOT/"toonbaazi/production/reality-check-board.json")
    audit=load(ROOT/"toonbaazi/production/reality-board-structure-audit.json")
    ledger=load(ROOT/"toonbaazi/production/reference-intake-ledger.json")
    discovery=load(ROOT/"toonbaazi/production/reference-discovery-policy.json")
    actual=[row.get("id") for row in agents.get("agents",[])]
    expected=registry.get("creative_agents",[])
    dimensions=contract.get("task_scorecard_100",{})
    mandatory=set(contract.get("mandatory_final_roles",[]))
    board_members=set(board.get("independence",{}).get("members",[]))
    reference_math=all(row.get("raw_score")==sum(row.get("scores",{}).values()) and row.get("reported_score")==min(row.get("raw_score",0),ledger.get("evidence_cap",0)) for row in ledger.get("entries",[]))
    checks={
        "exact_agent_registry":sorted(actual)==sorted(expected) and len(actual)==len(set(actual)),
        "task_scorecard_totals_100":sum(dimensions.values())==100,
        "mandatory_roles_on_board":mandatory.issubset(board_members),
        "reference_scores_capped":reference_math,
        "reference_discovery_backlog_honest":len(discovery.get("discovery_domains",[]))>=14 and {row.get("id") for row in discovery.get("discovery_domains",[])}=={row.get("domain") for row in discovery.get("research_backlog",[])} and all(row.get("status")=="pending_lawful_multi_source_research" for row in discovery.get("research_backlog",[])),
        "board_structure_score_math":audit.get("score")==sum(row.get("points",0) for row in audit.get("checks",[]) if row.get("passed"))==audit.get("maximum")==100,
        "release_fail_closed":board.get("release_ready") is False,
        "execution_unscored_without_receipts":contract.get("current_execution_score") is None,
    }
    ok=all(checks.values())
    report={
        "version":1,
        "generated_at":datetime.now(timezone.utc).isoformat(),
        "ok":ok,
        "scope":"team_governance_and_evidence_readiness",
        "checks":checks,
        "registry_integrity_score":100 if checks["exact_agent_registry"] else 0,
        "governance_readiness_score":audit.get("score") if checks["board_structure_score_math"] else 0,
        "team_execution_score":contract.get("current_execution_score"),
        "team_execution_reason":contract.get("current_execution_reason"),
        "agents":[{"id":row.get("id"),"owns":row.get("owns"),"current_task_score":None,"state":"unscored_waiting_task_receipt"} for row in agents.get("agents",[])],
        "reference_entries":[{"id":row.get("id"),"raw_score":row.get("raw_score"),"reported_score":row.get("reported_score"),"evidence_cap":ledger.get("evidence_cap"),"decision":row.get("decision")} for row in ledger.get("entries",[])],
        "reference_discovery":{"domains":len(discovery.get("discovery_domains",[])),"pending":sum(row.get("status")=="pending_lawful_multi_source_research" for row in discovery.get("research_backlog",[])),"completed_external_research":0},
        "truth":"Registry/governance scores measure control completeness only. No agent performance or creative quality score exists until exact-candidate task evidence and independent review exist.",
    }
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2,ensure_ascii=False))
    return 0 if ok else 1

if __name__=="__main__": raise SystemExit(main())
