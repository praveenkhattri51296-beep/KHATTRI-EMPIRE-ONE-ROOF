#!/usr/bin/env python3
"""Validate EP01 P0 design briefs against the derived production board."""
from __future__ import annotations
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
EP=ROOT/"toonbaazi/production/episodes/tb-s01e01"
SOURCE=EP/"p0-asset-design-briefs-v1.json";BOARD=EP/"asset-production-board-v1.json";REPORT=ROOT/"reports/design-brief-preflight.json"

def main()->int:
 data=json.loads(SOURCE.read_text(encoding="utf-8"));board=json.loads(BOARD.read_text(encoding="utf-8"));fail=[]
 expected={row["id"] for row in board["assets"] if row["priority"]=="P0"};rows=data.get("briefs",[]);actual={row.get("id") for row in rows}
 if data.get("status")!="briefs_ready_assets_not_created":fail.append("brief status overclaims production")
 if actual!=expected or len(rows)!=len(expected)==21:fail.append("P0 brief coverage drift")
 for row in rows:
  if not row.get("brief") or len(row.get("must_show",[]))<3 or len(row.get("avoid",[]))<2 or len(row.get("deliverables",[]))<2:fail.append(f"incomplete brief: {row.get('id')}")
 if not data.get("review_gate") or len(data["review_gate"])<6:fail.append("design review gate incomplete")
 if not data.get("boundaries") or any(v is not False for v in data["boundaries"].values()):fail.append("design brief boundaries unsafe")
 report={"version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"episode":data.get("episode"),"ok":not fail,"failures":fail,"source_sha256":hashlib.sha256(SOURCE.read_bytes()).hexdigest(),"p0_assets":len(expected),"briefs":len(rows),"assets_created":False,"design_review_passed":False,"rights_cleared":False,"truth":"Brief coverage is implementation evidence, not artwork or approval."}
 REPORT.parent.mkdir(parents=True,exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8");print(json.dumps(report,indent=2));return 1 if fail else 0
if __name__=="__main__":sys.exit(main())
