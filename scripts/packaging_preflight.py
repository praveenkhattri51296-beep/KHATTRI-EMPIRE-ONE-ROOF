#!/usr/bin/env python3
"""Validate the EP01 title/thumbnail page tournament without inventing audience results."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"toonbaazi/production/episodes/tb-s01e01/packaging-tournament-v1.json"
REPORT=ROOT/"reports/packaging-preflight.json"


def main() -> int:
    data=json.loads(SOURCE.read_text(encoding="utf-8"));failures=[]
    dimensions=data.get("score_dimensions",{});cap=data.get("evidence_cap")
    titles=data.get("title_candidates",[]);thumbs=data.get("thumbnail_candidates",[])
    expected_dimensions={"honest_promise","specific_conflict","curiosity","spoken_recall","mobile_clarity","originality_distance","ensemble_dignity","episode_identity"}
    if set(dimensions)!=expected_dimensions or sum(dimensions.values())!=100:failures.append("score dimensions must be exact and total 100")
    if cap!=80:failures.append("missing no-audience-evidence cap")
    if len(titles)<6 or len(thumbs)<4:failures.append("candidate exploration is too narrow")
    for row in titles+thumbs:
        if set(row.get("scores",{}))!=expected_dimensions:failures.append(f"score dimensions drift: {row.get('id')}");continue
        raw=sum(row["scores"].values())
        if raw!=row.get("raw_score") or row.get("reported_score")!=min(raw,cap):failures.append(f"score math/cap drift: {row.get('id')}")
        if not row.get("promise_scenes"):failures.append(f"promise evidence missing: {row.get('id')}")
    if any(row.get("focal_elements",99)>3 for row in thumbs):failures.append("thumbnail exceeds three focal elements")
    recommendation=data.get("recommended_pair",{})
    if recommendation.get("title_id") not in {row.get("id") for row in titles} or recommendation.get("thumbnail_id") not in {row.get("id") for row in thumbs}:failures.append("recommended pair is not in tournament")
    experiments=data.get("preregistered_future_tests",[])
    if len(experiments)!=2 or any(row.get("result")!="pending_no_sample" or row.get("variable") not in {"title_only","thumbnail_only"} for row in experiments):failures.append("future tests are missing or overclaim results")
    boundaries=data.get("boundaries",{})
    if not boundaries or any(value is not False for value in boundaries.values()):failures.append("packaging boundaries are unsafe")
    report={"version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"episode":data.get("episode"),"ok":not failures,"failures":failures,"title_candidates":len(titles),"thumbnail_candidates":len(thumbs),"evidence_cap":cap,"recommended_pair":recommendation,"rendered_thumbnail_exists":False,"audience_sample_exists":False,"owner_approved":False,"truth":"A valid page tournament is not a rendered mobile test, audience experiment or owner approval."}
    REPORT.parent.mkdir(parents=True,exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2));return 1 if failures else 0

if __name__=="__main__":sys.exit(main())
