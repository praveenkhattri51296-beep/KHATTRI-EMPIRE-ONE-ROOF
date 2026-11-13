#!/usr/bin/env python3
"""Validate score scopes, lineage totals and active-candidate honesty."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];P=ROOT/"toonbaazi/production/creative-lineage-scorecard-v1.json";REPORT=ROOT/"reports/creative-lineage-preflight.json"
def load(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
 x=load(P);fail=[];active=x["active_candidate"];script=ROOT/active["path"]
 if active["sha256"]!=sha(script):fail.append("active candidate hash drift")
 comp=load(ROOT/x["ep01_page_comparison"]["source"]);totals={c:sum(row[c] for row in comp["dimensions"].values()) for c in ("owner_original","repository_v1","version_a","version_b")}
 if totals!=x["ep01_page_comparison"]["scores"]:fail.append("page score total drift")
 for dim,row in x["best_by_page_dimension"].items():
  source=comp["dimensions"].get(dim,{});best=max(source.values()) if source else None;winners=sorted(k for k,v in source.items() if v==best)
  if row["score"]!=best or sorted(row["best"])!=winners:fail.append("dimension winner drift: "+dim)
 governance=load(ROOT/"toonbaazi/production/reality-board-structure-audit.json");agents=load(ROOT/"toonbaazi/creative-agents.json")
 if governance.get("score")!=100 or x["current_system_scores"]["reality_board_governance"]["score"]!=100:fail.append("governance score drift")
 if len(agents.get("agents",[]))!=22 or x["fixed_team"]["specialized_roles"]!=22:fail.append("fixed team count drift")
 if active.get("score") is not None or x["current_system_scores"]["team_creative_execution"]["score"] is not None or x["current_system_scores"]["final_release_readiness"]["score"] is not None or x["practical_winners"]["best_final_episode"] is not None:fail.append("unearned score or winner")
 r={"version":1,"ok":not fail,"failures":fail,"active_candidate_sha256":sha(script),"historical_page_scores":totals,"page_winner":comp["room_result"]["winner_on_paper"],"active_revision_score":None,"governance_score":100,"team_roles":len(agents["agents"]),"team_execution_score":None,"final_readiness_score":None,"truth":"Score scopes are locked; no changed candidate inherits an old score."}
 REPORT.parent.mkdir(exist_ok=True);REPORT.write_text(json.dumps(r,indent=2)+"\n");print(json.dumps(r,indent=2));return 1 if fail else 0
if __name__=="__main__":sys.exit(main())
