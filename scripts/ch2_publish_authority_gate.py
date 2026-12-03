#!/usr/bin/env python3
"""Fail-closed CH2 publishing authority check for this local gate only.

A successful preflight reports that this gate has no publisher adapter and
publishing remains disabled here. It does not inspect separate workflows,
verify a live account, trust root, owner grant, platform receipt, upload, or
external operation. There is intentionally no publish function or network
client in this module.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.ch2_control_gate import evaluate as evaluate_control  # noqa: E402


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    _control_report, control_failures = evaluate_control(root)
    failures = list(control_failures)
    ok = not control_failures
    return {
        "schema": "CH2_PUBLISH_AUTHORITY_GATE_V1",
        "ok": ok,
        "state": "PUBLISH_DISABLED_NO_ADAPTER" if ok else "CONTRACT_INVALID",
        "authority_scope": "LOCAL_CH2_GATE_ONLY",
        "channel": "CH2",
        "publisher_configured": False,
        "trusted_owner_grant_verified": False,
        "publish_authorized": False,
        "publish_attempted": False,
        "publishing_performed": False,
        "platform_publish_receipt_state": "NOT_OBSERVED",
        "platform_publish_receipt_read": False,
        "preflight_success_is_platform_receipt": False,
        "owner_credentials_read": False,
        "external_network_calls": 0,
        "failures": failures,
        "truth": "This deny-only report is scoped to this local gate: its publisher_configured=false value does not inventory separate workflows. It did not inspect platform receipts and makes no claim about any prior external result. Configuration flags, missing accounts, or this report cannot enable publishing.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    report = evaluate()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
