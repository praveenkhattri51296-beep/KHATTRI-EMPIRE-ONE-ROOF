#!/usr/bin/env python3
"""Instagram posting-automation engine — queues QC-passed drafts locally;
never calls any real Instagram API by itself.

Fail-closed, same pattern as CH1's publish gate: this script never posts
anything unless `publish_authorized` is explicitly True, and even then it
only writes a local queue file — it has no network code path to Instagram at
all. Actually posting is a separate, owner-authorized integration that must
run on the owner's own machine with a real authenticated session, matching
`automation: {"external publishing": DISABLED}` in
`config/ultimate-master-workboard.json`'s existing boundaries.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DRAFTS_DIR_REL = Path("instagram/production/drafts")
QUEUE_DIR_REL = Path("instagram/production/post-queue")

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.instagram_quality_gate import evaluate_asset
except ModuleNotFoundError:
    from instagram_quality_gate import evaluate_asset


def eligible_drafts(root: Path = ROOT) -> list[dict[str, Any]]:
    drafts_dir = root / DRAFTS_DIR_REL
    if not drafts_dir.is_dir():
        return []
    eligible = []
    for path in sorted(drafts_dir.glob("*.json")):
        try:
            asset = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(asset, dict):
            continue
        qc = evaluate_asset(asset)
        if qc["ok"]:
            eligible.append({"path": str(path.relative_to(root)), "asset": asset})
    return eligible


def schedule(root: Path = ROOT, *, publish_authorized: bool = False) -> dict[str, Any]:
    eligible = eligible_drafts(root)
    if not publish_authorized:
        return {
            "ok": True,
            "eligible_found": len(eligible),
            "scheduled": 0,
            "state": "DEFERRED_NO_PUBLISH_AUTHORITY",
            "note": "Owner has not granted Instagram publish authority yet; nothing was queued.",
        }
    queue_dir = root / QUEUE_DIR_REL
    queue_dir.mkdir(parents=True, exist_ok=True)
    queued_paths = []
    for row in eligible:
        slot_id = row["asset"].get("slot_id", Path(row["path"]).stem)
        queue_path = queue_dir / f"{slot_id}.json"
        queue_path.write_text(
            json.dumps({"source_draft": row["path"], "asset": row["asset"]}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        queued_paths.append(str(queue_path.relative_to(root)))
    return {
        "ok": True,
        "eligible_found": len(eligible),
        "scheduled": len(queued_paths),
        "state": "QUEUED_LOCAL_NOT_POSTED",
        "queued_paths": queued_paths,
        "note": "Queued locally only. No network call to Instagram was made by this script.",
    }


def main() -> int:
    # Deliberately opt-in only: publish authority is never assumed from argv
    # alone, it must be the literal string 'AUTHORIZED'.
    publish_authorized = len(sys.argv) > 1 and sys.argv[1] == "AUTHORIZED"
    print(json.dumps(schedule(ROOT, publish_authorized=publish_authorized), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
