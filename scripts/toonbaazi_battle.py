#!/usr/bin/env python3
"""Run an evidence-honest 100-200 option structural battle for one episode."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from autopilot.creative_engine import generate_battle, validate_battle


def main(argv=None) -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("slug")
    parser.add_argument("--count", type=int, default=144)
    parser.add_argument("--output", type=Path)
    args=parser.parse_args(argv)
    try: result=generate_battle(ROOT,args.slug,args.count)
    except (OSError,ValueError,KeyError) as exc:
        print(f"BLOCKED: {exc}",file=sys.stderr); return 2
    errors=validate_battle(result)
    if errors:
        print(json.dumps({"ok":False,"errors":errors},indent=2)); return 1
    output=args.output or ROOT/"reports"/f"battle-{args.slug}.json"
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"ok":True,"episode":args.slug,"generated":result["generated"],
                      "shortlist":len(result["shortlist"]),"digest":result["candidate_digest"],
                      "output":str(output)},indent=2))
    return 0
if __name__ == "__main__": raise SystemExit(main())
