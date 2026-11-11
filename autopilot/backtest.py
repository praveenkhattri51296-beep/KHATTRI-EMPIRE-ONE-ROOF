"""Leakage-resistant calibration of preregistered creative hypotheses."""
from __future__ import annotations
from datetime import datetime
from pathlib import Path
from typing import Any
import json


def _read(path: Path, default: Any) -> Any:
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return default


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def backtest(root: Path) -> dict[str, Any]:
    hypotheses = _read(root / "state/creative-hypotheses.json", {"hypotheses": []}).get("hypotheses", [])
    videos = _read(root / "state/analytics.json", {"videos": []}).get("videos", [])
    observed = {v.get("slug") or v.get("video_id"): v for v in videos}
    rows=[]; rejected=[]
    for item in hypotheses:
        key=item.get("slug") or item.get("video_id")
        actual=observed.get(key)
        if not actual: continue
        try:
            if _time(item["registered_at"]) >= _time(actual["published_at"]):
                rejected.append({"key":key,"reason":"look-ahead: hypothesis was not registered before publication"}); continue
        except (KeyError, TypeError, ValueError):
            rejected.append({"key":key,"reason":"timestamp evidence missing or invalid"}); continue
        prediction=item.get("prediction", {})
        metrics={}
        for name in ("ctr", "avg_view_percentage"):
            expected=prediction.get(name); value=actual.get(name)
            if isinstance(expected,(int,float)) and isinstance(value,(int,float)):
                metrics[name]={"predicted":float(expected),"observed":float(value),"absolute_error":round(abs(float(expected)-float(value)),3)}
        if metrics: rows.append({"key":key,"metrics":metrics,"sample":actual.get("impressions")})
    errors=[m["absolute_error"] for row in rows for m in row["metrics"].values()]
    status="calibrated" if len(rows)>=5 else "waiting-data"
    return {"status":status,"matched":len(rows),"rejected":rejected,
            "mean_absolute_error":round(sum(errors)/len(errors),3) if errors else None,
            "minimum_matched_for_calibration":5,
            "rule":"No view forecast; only timestamped hypothesis error against owner/official observations."}
