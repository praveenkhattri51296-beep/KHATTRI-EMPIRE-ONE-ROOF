#!/usr/bin/env python3
"""Fail-closed legacy release gate. It never uploads anything.

A previously generated quality report and rights booleans do not bind a final
render, independent QC, rights and owner approval to the exact media. Until a
reviewed final-media verifier exists, this legacy entry point cannot pass even
when its configuration and environment switches are enabled.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--slug")  # Retained for CLI compatibility; no upload is attempted.
    parser.parse_args(argv)
    config = load(ROOT / "config/control-plane.json", {})
    autonomy = config.get("autonomy") if isinstance(config, dict) else None
    if not isinstance(autonomy, dict) or autonomy.get("external_publish") is not True:
        print("BLOCKED: external_publish must be the Boolean true")
        return 2
    if os.environ.get("ENABLE_PRODUCTION_PUBLISH") != "I_UNDERSTAND_AND_ENABLE":
        print("BLOCKED: explicit production environment lock is absent")
        return 2
    print("BLOCKED: legacy gate cannot independently verify the exact final media, rights, QC and owner approval; no upload attempted")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
