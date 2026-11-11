#!/usr/bin/env python3
from __future__ import annotations
import json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from autopilot.backtest import backtest
if __name__ == "__main__":
    result=backtest(ROOT)
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["status"] in ("waiting-data","calibrated") else 1)
