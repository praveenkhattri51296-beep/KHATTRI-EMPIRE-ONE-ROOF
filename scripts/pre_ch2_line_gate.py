#!/usr/bin/env python3
"""Verify every safe pre-CH2 process is complete without inflating readiness evidence."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "config/ultimate-master-workboard.json"
EXPECTED_PRE_CH2 = [
    "CH1 Owner Control",
    "Backend Safety",
    "Recovery",
    "Storage Hygiene",
    "Rights and Security",
    "Laptop Owner-Approved Bridge",
]


def main():
    board = json.loads(BOARD.read_text(encoding="utf-8"))
    failures = []
    lines = board.get("work_lines", [])
    policy = board.get("execution_policy", {})
    pre = lines[:-1] if lines else []

    if [row.get("name") for row in pre] != EXPECTED_PRE_CH2:
        failures.append("pre-CH2 line order drift")
    if not lines or lines[-1].get("name") != "CH2 Toonbaazi — Pending Last":
        failures.append("CH2 is not last pending")
    for row in pre:
        if row.get("process_completion") != 100:
            failures.append("pre-CH2 process is not 100: " + str(row.get("name")))
        if row.get("discipline_label") != "ULTIMATE EXTREME GOD-TIER ✅ PROCESS VERIFIED":
            failures.append("verified process lacks exact project-name tick: " + str(row.get("name")))
        expected_evidence = "✅ EVIDENCE VERIFIED IN NAMED SCOPE" if row.get("score") == 100 else "⏳ EVIDENCE PENDING"
        if row.get("evidence_label") != expected_evidence:
            failures.append("process/evidence label conflation: " + str(row.get("name")))
    if lines and (lines[-1].get("discipline_label") != "ULTIMATE EXTREME GOD-TIER ⏳ PROCESS PENDING" or lines[-1].get("evidence_label") != "⏳ EVIDENCE PENDING"):
        failures.append("CH2 pending labels drift")
    by_name = {row.get("name"): row for row in pre}
    try:
        from scripts.ch1_owner_receipt_gate import evaluate as receipt_evaluate
    except ModuleNotFoundError:
        from ch1_owner_receipt_gate import evaluate as receipt_evaluate
    receipt, receipt_fail = receipt_evaluate(ROOT)
    ch1_score = by_name.get("CH1 Owner Control", {}).get("score")
    if ch1_score != 47 and not (ch1_score == 83 and not receipt_fail and receipt.get("state") == "VERIFIED_READ_ONLY_OWNER_CONTROL"):
        failures.append("CH1 readiness was inflated")
    if by_name.get("Rights and Security", {}).get("score") is not None:
        failures.append("rights clearance was fabricated")
    if by_name.get("Laptop Owner-Approved Bridge", {}).get("score") != 0:
        failures.append("live laptop bridge readiness was fabricated")
    required_policy = (
        "pre_ch2_process_lines_required_100",
        "stop_at_ch2_boundary",
        "no_skip_owner_evidence",
        "process_100_does_not_raise_readiness_scores",
    )
    if any(policy.get(key) is not True for key in required_policy):
        failures.append("pre-CH2 execution policy drift")
    if policy.get("repeated_owner_prompting") is not False:
        failures.append("repeated owner prompting was enabled")
    boundaries = board.get("boundaries", {})
    if any(value is not False for value in boundaries.values()):
        failures.append("unsafe parent boundary enabled")

    report = {
        "ok": not failures,
        "pre_ch2_process_lines": len(pre),
        "pre_ch2_process_completion": 100 if not any(row.get("process_completion") != 100 for row in pre) else None,
        "ch1_readiness": by_name.get("CH1 Owner Control", {}).get("score"),
        "rights_clearance": by_name.get("Rights and Security", {}).get("score"),
        "live_laptop_bridge_readiness": by_name.get("Laptop Owner-Approved Bridge", {}).get("score"),
        "ch2_last_pending": bool(lines and lines[-1].get("name") == "CH2 Toonbaazi — Pending Last"),
        "failures": failures,
        "truth": policy.get("truth"),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
