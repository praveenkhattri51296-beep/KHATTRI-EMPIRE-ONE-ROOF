#!/usr/bin/env python3
"""Validate privacy-minimal EP01 production receipts without manufacturing evidence."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

try:
    from scripts.rights_clearance_gate import (
        evaluate as evaluate_rights,
        load as _load_evidence,
        forbidden_keys as _forbidden_keys,
    )
except ModuleNotFoundError:  # direct `python scripts/production_gate.py`
    from rights_clearance_gate import (
        evaluate as evaluate_rights,
        load as _load_evidence,
        forbidden_keys as _forbidden_keys,
    )
try:
    from scripts.originality_review_gate import evaluate as evaluate_originality
except ModuleNotFoundError:  # direct `python scripts/production_gate.py`
    from originality_review_gate import evaluate as evaluate_originality
try:
    from scripts.platform_policy_review_gate import evaluate as evaluate_platform_policy
except ModuleNotFoundError:  # direct `python scripts/production_gate.py`
    from platform_policy_review_gate import evaluate as evaluate_platform_policy
try:
    from scripts.table_read_review_gate import evaluate as evaluate_table_read
except ModuleNotFoundError:  # direct `python scripts/production_gate.py`
    from table_read_review_gate import evaluate as evaluate_table_read
try:
    from scripts.animatic_qc_review_gate import evaluate as evaluate_animatic_qc
except ModuleNotFoundError:  # direct `python scripts/production_gate.py`
    from animatic_qc_review_gate import evaluate as evaluate_animatic_qc

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/production-gate.json"
EXPECTED_PRODUCTION_RECEIPTS = frozenset(
    {
        "originality-review.json",
        "platform-policy-review.json",
        "table-read.json",
        "animatic-qc.json",
        "rights-clearance.json",
        "render-qc.json",
        "owner-approval.json",
    }
)


def load(path: Path) -> dict[str, Any]:
    return _load_evidence(path)


def _result(episode, rows, failures):
    """One report shape for successful, pending and invalid-input observations."""
    release_ready = (
        bool(rows) and all(row["passed"] for row in rows.values()) and not failures
    )
    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "episode": episode,
        "overall": "BLOCKED" if failures else "READY" if release_ready else "PENDING",
        "release_ready": release_ready,
        "receipts": rows,
        "failures": failures,
        "counts": {
            "verified": sum(row["state"] == "VERIFIED" for row in rows.values()),
            "pending": sum(row["state"] == "PENDING" for row in rows.values()),
            "blocked": sum(row["state"] == "BLOCKED" for row in rows.values()),
        },
        "boundaries": {
            "evidence_created": False,
            "owner_approval_bypassed": False,
            "rights_assumed": False,
            "publish_authorized": False,
        },
    }
    return report, failures


def evaluate(root: Path = ROOT) -> tuple[dict[str, Any], list[str]]:
    try:
        contract = load(root / "toonbaazi/production/receipt-contract.json")
        if (
            type(contract.get("version")) is not int
            or contract["version"] != 1
            or contract.get("release_requires_all") is not True
            or not isinstance(contract.get("episode"), str)
            or not contract["episode"].strip()
            or not isinstance(contract.get("evidence_directory"), str)
            or not contract["evidence_directory"].strip()
            or not isinstance(contract.get("receipts"), dict)
            or set(contract["receipts"]) != EXPECTED_PRODUCTION_RECEIPTS
        ):
            raise ValueError("invalid production contract")
        directory = contract["evidence_directory"]
        if (
            Path(directory).is_absolute()
            or PureWindowsPath(directory).anchor
            or ".." in PureWindowsPath(directory).parts
            or "\u0000" in directory
        ):
            raise ValueError("evidence directory must remain local and relative")
        for filename, spec in contract["receipts"].items():
            if (
                not isinstance(filename, str)
                or not filename.strip()
                or Path(filename).name != filename
                or PureWindowsPath(filename).name != filename
                or PureWindowsPath(filename).anchor
                or filename in (".", "..")
                or chr(0) in filename
                or not isinstance(spec, dict)
                or not isinstance(spec.get("required_true"), list)
                or not spec["required_true"]
                or not all(
                    isinstance(key, str) and key.strip()
                    for key in spec["required_true"]
                )
            ):
                raise ValueError("invalid production receipt declaration")
        evidence = root / contract["evidence_directory"]
        # Reject linked ancestors even when the final receipt does not exist.
        # Otherwise a dangling/redirected tree is mislabeled as ordinary PENDING.
        if any(part.is_symlink() for part in (evidence, *evidence.parents)):
            raise ValueError("evidence directory must not traverse symbolic links")
    except (OSError, ValueError, RecursionError):
        return _result(None, {}, ["Production contract is invalid or unavailable"])
    specialists = {
        "originality-review.json": (
            evaluate_originality,
            "independent exact-expression review is not verified",
        ),
        "animatic-qc.json": (
            evaluate_animatic_qc,
            "rendered human-observed animatic QC is not verified",
        ),
        "table-read.json": (
            evaluate_table_read,
            "consented recorded human-listened table read is not verified",
        ),
        "platform-policy-review.json": (
            evaluate_platform_policy,
            "current official platform-policy review is not verified",
        ),
        "rights-clearance.json": (
            evaluate_rights,
            "exact-asset rights evidence is not verified",
        ),
    }
    rows = {}
    failures = []
    for filename, spec in contract.get("receipts", {}).items():
        path = evidence / filename
        try:
            path.lstat()
        except FileNotFoundError:
            rows[filename] = {"state": "PENDING", "present": False, "passed": False}
            continue
        except OSError:
            failures.append(f"{filename}: receipt presence is unconfirmed")
            rows[filename] = {"state": "BLOCKED", "present": None, "passed": False}
            continue
        try:
            raw = load(path)
        except (OSError, ValueError, RecursionError):
            failures.append(f"{filename}: invalid JSON")
            rows[filename] = {
                "state": "BLOCKED",
                "present": True,
                "passed": False,
                "reason": "Receipt could not be safely parsed",
            }
            continue
        if (
            type(raw.get("schema")) is not int
            or raw.get("schema") != 1
            or raw.get("episode") != contract.get("episode")
        ):
            failures.append(f"{filename}: schema or episode mismatch")
        missing = [
            key for key in spec.get("required_true", []) if raw.get(key) is not True
        ]
        forbidden = _forbidden_keys(
            raw,
            {
                "token",
                "credentials",
                "passphrase",
                "private_conversation",
                "personal_filename",
            },
        )
        if missing:
            failures.append(
                f"{filename}: required evidence not true: {','.join(missing)}"
            )
        if forbidden:
            failures.append(f"{filename}: forbidden private fields present")
        passed = (
            not missing
            and not forbidden
            and type(raw.get("schema")) is int
            and raw.get("schema") == 1
            and raw.get("episode") == contract.get("episode")
        )
        if filename in specialists:
            specialist, fallback = specialists[filename]
            try:
                detail_report, detail_failures = specialist(root)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                # A boolean outer receipt cannot replace unavailable authority.
                # Never publish child exception text, which may expose paths.
                detail_report = {"state": "BLOCKED"}
                detail_failures = [
                    "specialist authority inputs are invalid or unavailable"
                ]
            if detail_failures or detail_report.get("state") != "VERIFIED":
                failures.extend(
                    f"{filename}: {reason}" for reason in detail_failures or [fallback]
                )
                passed = False
        rows[filename] = {
            "state": "VERIFIED" if passed else "BLOCKED",
            "present": True,
            "passed": passed,
        }
    return _result(contract.get("episode"), rows, failures)


def main() -> int:
    report, failures = evaluate()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
