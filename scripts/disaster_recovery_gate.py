#!/usr/bin/env python3
"""Validate the owner-gated isolated disaster-recovery rehearsal plan."""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/disaster-recovery-gate.json"
SHA256 = re.compile(r"^[a-f0-9]{64}$")
GIT_SHA = re.compile(r"^[a-f0-9]{40}$")
EXPECTED_STEPS = [
    "declare_incident_and_scope",
    "authorize_protected_source_read",
    "prepare_empty_isolation",
    "verify_source_metadata",
    "verify_archive_before_extract",
    "extract_without_execution",
    "verify_manifest_and_count",
    "run_offline_repository_gates",
    "record_privacy_minimal_receipt",
    "owner_disposition",
]


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def head_sha(root: Path) -> str | None:
    try:
        from scripts.safe_improvement_runner import _task_environment
    except ModuleNotFoundError:
        from safe_improvement_runner import _task_environment
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True, capture_output=True,
            stdin=subprocess.DEVNULL, env=_task_environment(), timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and GIT_SHA.fullmatch(value) else None


def evaluate(root: Path = ROOT, current_head: str | None = None) -> tuple[dict[str, Any], list[str]]:
    plan = load(root / "config/disaster-recovery-plan.json")
    receipt = load(root / "state/google-drive-owner-vault-backup-2026-11-13.json")
    failures: list[str] = []
    source = plan.get("source", {})
    package = receipt.get("package", {})
    security = receipt.get("security", {})

    source_matches_receipt = (
        source.get("receipt") == "state/google-drive-owner-vault-backup-2026-11-13.json"
        and source.get("provider") == "google_drive"
        and source.get("protected_folder") == receipt.get("target_folder")
        and source.get("source_commit") == receipt.get("source_commit")
        and source.get("package_name") == package.get("name")
        and source.get("package_sha256") == package.get("sha256")
        and source.get("manifest_name") == receipt.get("manifest")
        and source.get("tracked_file_count") == receipt.get("tracked_file_count")
        and GIT_SHA.fullmatch(source.get("source_commit", "")) is not None
        and SHA256.fullmatch(source.get("package_sha256", "")) is not None
    )
    if not source_matches_receipt:
        failures.append("recovery source does not match the locked backup receipt")

    backup_security_ok = (
        security.get("folder_owner_only") is True
        and security.get("package_owner_only") is True
        and security.get("manifest_owner_only") is True
        and security.get("public_permission") is False
        and security.get("domain_permission") is False
        and package.get("zip_integrity_test") == "PASS"
        and receipt.get("mutations", {}).get("future_mutation_authorized") is False
    )
    if not backup_security_ok:
        failures.append("locked backup security or integrity receipt drift")

    steps = plan.get("rehearsal_steps", [])
    steps_ok = (
        [row.get("order") for row in steps] == list(range(1, len(EXPECTED_STEPS) + 1))
        and [row.get("id") for row in steps] == EXPECTED_STEPS
        and all(row.get("automatic") is False for row in steps)
        and all(isinstance(row.get("action"), str) and row.get("action") for row in steps)
    )
    if not steps_ok:
        failures.append("isolated recovery step order or owner gate drift")

    boundaries = plan.get("boundaries", {})
    boundaries_ok = bool(boundaries) and all(value is False for value in boundaries.values())
    if not boundaries_ok:
        failures.append("recovery plan mutation or overclaim boundary drift")

    required = plan.get("required_before_execution", [])
    prerequisites_ok = (
        plan.get("mode") == "PLAN_ONLY_OWNER_GATED"
        and any("fresh exact owner permission" in row for row in required)
        and any("empty isolated destination" in row for row in required)
        and any("external publishing" in row for row in required)
    )
    if not prerequisites_ok:
        failures.append("recovery execution prerequisites drift")

    gaps = plan.get("known_gaps", [])
    gaps_ok = (
        len(gaps) >= 5
        and any("older commit" in row for row in gaps)
        and any("Ignored databases" in row for row in gaps)
        and any("full-disaster restore" in row for row in gaps)
        and "full disaster recovery remains unproven" in plan.get("success_scope", "")
    )
    if not gaps_ok:
        failures.append("recovery gaps or scoped-success truth drift")

    current = current_head or head_sha(root)
    source_commit = source.get("source_commit")
    report = {
        "version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": not failures,
        "state": "PLAN_READY_OWNER_GATED" if not failures else "BLOCKED",
        "source_receipt_match": source_matches_receipt,
        "source_commit": source_commit,
        "current_head": current,
        "backup_commit_is_current": bool(current and current == source_commit),
        "steps": len(steps),
        "owner_actions_required": sum(row.get("automatic") is False for row in steps),
        "full_disaster_recovery_proven": False,
        "execution_performed": False,
        "failures": failures,
        "boundaries": boundaries,
        "truth": "The plan is executable only after fresh exact owner permission to read the protected backup. This gate neither reads that folder nor performs a restore, and the older committed snapshot cannot prove current full disaster recovery.",
    }
    return report, failures


def main() -> int:
    report, failures = evaluate()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
