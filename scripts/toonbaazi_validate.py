#!/usr/bin/env python3
"""Validate versioned Toonbaazi canon and production inventory without network access."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from autopilot.toonbaazi import audit


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = audit(ROOT)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("PASS" if result["ok"] else "FAIL", "TOONBAAZI ULTIMATE EXTREME GOD TIER V3")
        print(f"Episodes: {result['episodes']} | Drive sources: {result['drive_sources']}")
        for error in result["errors"]:
            print(f"- {error}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
