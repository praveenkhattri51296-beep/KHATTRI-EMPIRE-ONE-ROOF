#!/usr/bin/env python3
"""Materialize the CH1 owner-control state files from GitHub Actions secrets.

The two CH1 owner files (`state/ch1-owner-control-receipt.json` and
`state/ch1-independent-channel-pin.json`) are gitignored on purpose and are
never committed. A CI runner starts from a clean checkout, so without them
`ch1_control_gate` is not green and the CH1 publisher refuses every upload.

This helper rebuilds those two files at runtime from two repository secrets:

  CH1_OWNER_RECEIPT_JSON   the owner receipt JSON (schema 2, no tokens)
  CH1_CHANNEL_PIN_JSON     the independent channel pin JSON (schema 1)

It never prints secret values, never commits anything, writes the files with
mode 0600, and then re-runs the existing read-only gates. If the receipt does
not verify, the files it wrote are removed again so a broken secret cannot
leave a half-valid state behind.

Exit codes: 0 = read-only control verified, 2 = secrets not set (nothing
written), 1 = secrets present but invalid or the gate is not green.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

RECEIPT_ENV = "CH1_OWNER_RECEIPT_JSON"
PIN_ENV = "CH1_CHANNEL_PIN_JSON"
RECEIPT_REL = Path("state/ch1-owner-control-receipt.json")
PIN_REL = Path("state/ch1-independent-channel-pin.json")
MAX_JSON_BYTES = 20_000


def _parse_object(raw: str, label: str) -> tuple[dict[str, Any] | None, str]:
    if not raw or not raw.strip():
        return None, f"{label}_NOT_SET"
    if len(raw.encode("utf-8")) > MAX_JSON_BYTES:
        return None, f"{label}_TOO_LARGE"
    try:
        data = json.loads(raw)
    except ValueError:
        return None, f"{label}_NOT_JSON"
    if not isinstance(data, dict):
        return None, f"{label}_NOT_OBJECT"
    return data, ""


def _write_private(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, path)


def _remove(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def materialize(root: Path, receipt_raw: str, pin_raw: str) -> dict[str, Any]:
    """Validate secret payloads, write the two state files, and run the gates."""
    receipt, receipt_problem = _parse_object(receipt_raw, RECEIPT_ENV)
    pin, pin_problem = _parse_object(pin_raw, PIN_ENV)
    problems = [p for p in (receipt_problem, pin_problem) if p]
    if problems:
        state = "SECRETS_NOT_SET" if all(p.endswith("_NOT_SET") for p in problems) else "SECRETS_INVALID"
        return {"schema": "CH1_OWNER_STATE_MATERIALIZE_V1", "ok": False, "state": state,
                "problems": problems, "files_written": False, "publishing_performed": False}

    receipt_path, pin_path = root / RECEIPT_REL, root / PIN_REL
    _write_private(receipt_path, receipt)
    _write_private(pin_path, pin)

    # Imported here so the module stays importable without the gate deps.
    from ch1_owner_receipt_gate import evaluate as evaluate_owner_receipt
    from ch1_control_gate import evaluate as evaluate_control

    try:
        owner_report, owner_failures = evaluate_owner_receipt(root)
        control_report, control_failures = evaluate_control(root)
    except Exception as exc:  # any gate error must not leave unverified files behind
        _remove([receipt_path, pin_path])
        return {"schema": "CH1_OWNER_STATE_MATERIALIZE_V1", "ok": False,
                "state": "GATE_ERROR_FILES_REMOVED", "error_type": type(exc).__name__,
                "files_written": False, "publishing_performed": False}
    ready = bool(control_report.get("readonly_control_ready")) and not control_failures and not owner_failures
    if not ready:
        _remove([receipt_path, pin_path])
    return {
        "schema": "CH1_OWNER_STATE_MATERIALIZE_V1",
        "ok": ready,
        "state": "READ_ONLY_CONTROL_VERIFIED" if ready else "GATE_NOT_GREEN_FILES_REMOVED",
        "owner_receipt_state": owner_report.get("state"),
        "control_overall": control_report.get("overall"),
        "readonly_control_ready": bool(control_report.get("readonly_control_ready")),
        "activation_ready": bool(control_report.get("activation_ready")),
        "failure_count": len(owner_failures) + len(control_failures),
        "files_written": ready,
        "publishing_performed": False,
    }


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    result = materialize(root, os.environ.get(RECEIPT_ENV, ""), os.environ.get(PIN_ENV, ""))
    print(json.dumps(result, indent=2, sort_keys=True))
    if result["state"] == "SECRETS_NOT_SET":
        return 2
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
