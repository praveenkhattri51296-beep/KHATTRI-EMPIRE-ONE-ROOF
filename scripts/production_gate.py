#!/usr/bin/env python3
"""Validate privacy-minimal EP01 production receipts without manufacturing evidence."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.rights_clearance_gate import evaluate as evaluate_rights
except ModuleNotFoundError:  # direct `python scripts/production_gate.py`
    from rights_clearance_gate import evaluate as evaluate_rights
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

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/production-gate.json"


def load(path: Path) -> dict[str,Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate(root: Path=ROOT) -> tuple[dict[str,Any],list[str]]:
    contract=load(root/"toonbaazi/production/receipt-contract.json")
    evidence=root/contract["evidence_directory"]
    rows={};failures=[]
    for filename,spec in contract.get("receipts",{}).items():
        path=evidence/filename
        if not path.is_file():
            rows[filename]={"state":"PENDING","present":False,"passed":False}
            continue
        try:raw=load(path)
        except (OSError,ValueError) as exc:
            failures.append(f"{filename}: invalid JSON")
            rows[filename]={"state":"BLOCKED","present":True,"passed":False,"reason":str(exc)[:120]}
            continue
        if raw.get("schema") != 1 or raw.get("episode") != contract.get("episode"):
            failures.append(f"{filename}: schema or episode mismatch")
        missing=[key for key in spec.get("required_true",[]) if raw.get(key) is not True]
        forbidden=[key for key in ("token","credentials","passphrase","private_conversation","personal_filename") if key in raw]
        if missing:failures.append(f"{filename}: required evidence not true: {','.join(missing)}")
        if forbidden:failures.append(f"{filename}: forbidden private fields present")
        passed=not missing and not forbidden and raw.get("schema") == 1 and raw.get("episode") == contract.get("episode")
        if filename=="originality-review.json":
            originality_report,originality_failures=evaluate_originality(root)
            if originality_failures or originality_report.get("state")!="VERIFIED":
                failures.extend(f"{filename}: {reason}" for reason in originality_failures or ["independent exact-expression review is not verified"])
                passed=False
        if filename=="animatic-qc.json":
            animatic_report,animatic_failures=evaluate_animatic_qc(root)
            if animatic_failures or animatic_report.get("state")!="VERIFIED":
                failures.extend(f"{filename}: {reason}" for reason in animatic_failures or ["rendered human-observed animatic QC is not verified"])
                passed=False
        if filename=="table-read.json":
            table_report,table_failures=evaluate_table_read(root)
            if table_failures or table_report.get("state")!="VERIFIED":
                failures.extend(f"{filename}: {reason}" for reason in table_failures or ["consented recorded human-listened table read is not verified"])
                passed=False
        if filename=="platform-policy-review.json":
            policy_report,policy_failures=evaluate_platform_policy(root)
            if policy_failures or policy_report.get("state")!="VERIFIED":
                failures.extend(f"{filename}: {reason}" for reason in policy_failures or ["current official platform-policy review is not verified"])
                passed=False
        if filename=="rights-clearance.json":
            rights_report,rights_failures=evaluate_rights(root)
            if rights_failures or rights_report.get("state")!="VERIFIED":
                failures.extend(f"{filename}: {reason}" for reason in rights_failures or ["exact-asset rights evidence is not verified"])
                passed=False
        rows[filename]={"state":"VERIFIED" if passed else "BLOCKED","present":True,"passed":passed}
    release_ready=bool(rows) and all(row["passed"] for row in rows.values()) and not failures
    report={
        "version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"episode":contract.get("episode"),
        "overall":"BLOCKED" if failures else "READY" if release_ready else "PENDING",
        "release_ready":release_ready,"receipts":rows,"failures":failures,
        "counts":{"verified":sum(row["state"]=="VERIFIED" for row in rows.values()),
                  "pending":sum(row["state"]=="PENDING" for row in rows.values()),
                  "blocked":sum(row["state"]=="BLOCKED" for row in rows.values())},
        "boundaries":{"evidence_created":False,"owner_approval_bypassed":False,"rights_assumed":False,"publish_authorized":False},
    }
    return report,failures


def main() -> int:
    report,failures=evaluate()
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 1 if failures else 0


if __name__=="__main__":raise SystemExit(main())
