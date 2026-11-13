#!/usr/bin/env python3
"""Verify this historical package without writing or replacing artifacts."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.legacy_package_verifier import run


if __name__ == '__main__':
    raise SystemExit(run('ch1-policy-diagnostic'))
