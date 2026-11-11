#!/usr/bin/env python3
"""Read-only dark-channel recovery control. It cannot publish."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from autopilot.dark_channel import audit

def main(argv=None):
    ap=argparse.ArgumentParser(); ap.add_argument("command",choices=("audit","plan")); a=ap.parse_args(argv)
    result=audit(ROOT)
    if a.command=="plan":
        result["next_steps"]=["verify exact channel ID with read-only OAuth","import owner YouTube Analytics export","quarantine queue entries whose files do not exist","review claims and rights per candidate","render and QC a small recovery batch","use hardened private-scheduled uploader only after explicit activation"]
    print(json.dumps(result,indent=2)); return 0
if __name__=="__main__": raise SystemExit(main())
