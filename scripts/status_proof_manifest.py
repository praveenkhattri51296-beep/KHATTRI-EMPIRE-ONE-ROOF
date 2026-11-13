#!/usr/bin/env python3
"""Build a deterministic SHA-256 manifest for the bounded CI status artifact."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXED = [
    ROOT / "config/retention-policy.json",
    ROOT / "state/rights-manifest.json",
    ROOT / "state/toonbaazi-development.json",
]


def candidates():
    return sorted(set((ROOT / "reports").glob("*.json")) | set(FIXED), key=lambda p: p.as_posix())


def build():
    failures = []
    files = []
    for path in candidates():
        if not path.is_file() or path.is_symlink():
            failures.append("missing or unsafe artifact input: " + path.relative_to(ROOT).as_posix())
            continue
        resolved = path.resolve()
        if ROOT not in resolved.parents:
            failures.append("artifact input escapes repository: " + path.as_posix())
            continue
        data = path.read_bytes()
        files.append({
            "path": path.relative_to(ROOT).as_posix(),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    return {
        "version": 1,
        "name": "ULTIMATE EXTREME GOD-TIER — Status Proof Manifest",
        "ok": not failures,
        "commit": os.environ.get("GITHUB_SHA") or None,
        "run_id": os.environ.get("GITHUB_RUN_ID") or None,
        "algorithm": "sha256",
        "files": files,
        "failures": failures,
        "truth": "This manifest binds the exact bounded status files uploaded by CI. It does not authenticate owner/external evidence or grant mutation authority."
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    report = build()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not args.verify and not args.output:
        parser.error("use --verify or --output")
    return 1 if not report["ok"] else 0


if __name__ == "__main__":
    sys.exit(main())
