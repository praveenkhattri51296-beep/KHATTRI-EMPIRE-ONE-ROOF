#!/usr/bin/env python3
"""Strictly ingest or verify privacy-minimal CH1 Policy Diagnostic V1 output."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULT = ROOT / "state/ch1-policy-diagnostic-result.json"
OWNER_STATEMENT = "I ran Policy Diagnostic V1 once without Administrator mode or security changes."
EXPECTED_VALUES = {
    "CMD_DIAGNOSTIC_LAUNCHED": {"YES"},
    "POWERSHELL_PRESENT": {"YES", "NO"},
    "MACHINE_POWERSHELL_POLICY": {"SET_AND_VISIBLE", "NOT_SET_OR_NOT_VISIBLE"},
    "USER_POWERSHELL_POLICY": {"SET_AND_VISIBLE", "NOT_SET_OR_NOT_VISIBLE"},
    "APPLOCKER_SERVICE_QUERY": {"AVAILABLE", "NOT_AVAILABLE"},
    "WDAC_POLICY_FILE": {"OBSERVED", "NOT_OBSERVED"},
    "POWERSHELL_INVOKED": {"NO"},
    "EXECUTION_POLICY_BYPASS": {"NO"},
    "OAUTH_STARTED": {"NO"},
    "NETWORK_REQUESTS": {"NO"},
    "FILES_WRITTEN": {"NO"},
    "TASKS_CHANGED": {"NO"},
    "CHANNEL_WRITES": {"NO"},
    "ADMIN_REQUIRED": {"NO"},
}
RESULT_KEYS = {
    "schema",
    "observed_at",
    "cmd_diagnostic_launched",
    "powershell_present",
    "machine_powershell_policy",
    "user_powershell_policy",
    "applocker_service_query",
    "wdac_policy_file",
    "owner_statement",
}


class DiagnosticResultError(ValueError):
    pass


def parse_output(text: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if "=" not in line:
            raise DiagnosticResultError(f"line {number} is not a KEY=VALUE row")
        key, value = (part.strip() for part in line.split("=", 1))
        if key not in EXPECTED_VALUES:
            raise DiagnosticResultError(f"line {number} contains an unexpected key")
        if key in rows:
            raise DiagnosticResultError(f"line {number} duplicates {key}")
        if value not in EXPECTED_VALUES[key]:
            raise DiagnosticResultError(f"line {number} has an invalid value for {key}")
        rows[key] = value
    missing = sorted(set(EXPECTED_VALUES) - set(rows))
    if missing:
        raise DiagnosticResultError("missing required rows: " + ", ".join(missing))
    return rows


def build_receipt(rows: dict[str, str], observed_at: str | None = None) -> dict[str, Any]:
    return {
        "schema": 1,
        "observed_at": observed_at or datetime.now(timezone.utc).isoformat(),
        "cmd_diagnostic_launched": rows["CMD_DIAGNOSTIC_LAUNCHED"] == "YES",
        "powershell_present": rows["POWERSHELL_PRESENT"] == "YES",
        "machine_powershell_policy": rows["MACHINE_POWERSHELL_POLICY"],
        "user_powershell_policy": rows["USER_POWERSHELL_POLICY"],
        "applocker_service_query": rows["APPLOCKER_SERVICE_QUERY"],
        "wdac_policy_file": rows["WDAC_POLICY_FILE"],
        "owner_statement": OWNER_STATEMENT,
    }


def validate_receipt(receipt: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if set(receipt) != RESULT_KEYS:
        failures.append("receipt fields are incomplete or unexpected")
    if receipt.get("schema") != 1:
        failures.append("receipt schema is unsupported")
    if not isinstance(receipt.get("observed_at"), str) or not receipt.get("observed_at"):
        failures.append("receipt timestamp is missing")
    if receipt.get("cmd_diagnostic_launched") is not True:
        failures.append("CMD diagnostic launch is not proven")
    if not isinstance(receipt.get("powershell_present"), bool):
        failures.append("PowerShell presence signal is invalid")
    if receipt.get("machine_powershell_policy") not in EXPECTED_VALUES["MACHINE_POWERSHELL_POLICY"]:
        failures.append("machine policy signal is invalid")
    if receipt.get("user_powershell_policy") not in EXPECTED_VALUES["USER_POWERSHELL_POLICY"]:
        failures.append("user policy signal is invalid")
    if receipt.get("applocker_service_query") not in EXPECTED_VALUES["APPLOCKER_SERVICE_QUERY"]:
        failures.append("AppLocker signal is invalid")
    if receipt.get("wdac_policy_file") not in EXPECTED_VALUES["WDAC_POLICY_FILE"]:
        failures.append("WDAC signal is invalid")
    if receipt.get("owner_statement") != OWNER_STATEMENT:
        failures.append("exact owner run statement is missing")
    return failures


def verify(path: Path) -> tuple[dict[str, Any], int]:
    if not path.is_file():
        return {
            "ok": True,
            "state": "PENDING_OWNER_RUN",
            "present": False,
            "proves_channel_control": False,
            "truth": "No owner diagnostic result is recorded. The pending state is not a failure and does not authorize Verifier V9 retry.",
        }, 0
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "state": "BLOCKED", "present": True, "failures": [f"receipt cannot be read: {type(exc).__name__}"]}, 1
    failures = validate_receipt(receipt)
    return {
        "ok": not failures,
        "state": "PASS_PRIVACY_MINIMAL_DIAGNOSTIC_ONLY" if not failures else "BLOCKED",
        "present": True,
        "proves_channel_control": False,
        "failures": failures,
        "truth": "A valid result proves only that CMD Diagnostic V1 launched with the recorded coarse signals. It does not prove the Windows block cause, OAuth, installation, channel identity or channel control.",
    }, 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--record", action="store_true")
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT_RESULT)
    parser.add_argument("--owner-confirmed", action="store_true")
    args = parser.parse_args()

    if args.verify:
        report, code = verify(args.output)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return code
    if not args.owner_confirmed or args.input is None:
        parser.error("--record requires --input and explicit --owner-confirmed")
    try:
        rows = parse_output(args.input.read_text(encoding="utf-8"))
        receipt = build_receipt(rows)
    except (OSError, DiagnosticResultError) as exc:
        print(json.dumps({"ok": False, "state": "REJECTED", "error": str(exc)}, indent=2))
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    report, code = verify(args.output)
    report["recorded"] = code == 0
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
