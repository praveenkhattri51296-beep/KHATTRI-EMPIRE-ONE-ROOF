#!/usr/bin/env python3
"""Lock active execution to CH1, preserve downstream work, laptop ordering and CH2 voice state."""
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/strict-line-progression.json"
BOARD = ROOT / "config/ultimate-master-workboard.json"
VOICE = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
CASTING = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json"
CH1_CANON = ROOT / "config/ch1-subline-canon.json"
EXPECTED_SOURCE_HASHES = {
    "owner_directive": "ecde1d3969fbfe78c6daf5586c92dc98a237d1833550912b0ae983e7fe5345c2",
    "lock_matrix": "23a4c10b98a6f650b3277dc9afac0e3418cfc23fa793ffed045651071111f1a4",
    "handover_map": "aa6069b1ef51d2fc01b2b5e446e2efdd71c000f44b2f1daad0955f9a049cf47a",
    "continuity_protocol": "6315c326cda2f052b8b6a52e8cb3c0edf821933580e1f893a268962497afc1d4",
    "master_handoff": "531821e77c21f196389d145f29d03ced6d7e59bfb40d024318ac410719386f3b",
}
EXPECTED_SEQUENCE = ["CH1 Owner Control", "Backend Safety", "Recovery", "Storage Hygiene", "Rights and Security", "Laptop Owner-Approved Bridge", "CH2 Toonbaazi — Pending Last"]
REQUIRED_BOUNDARIES = {"skip_ch1", "activate_line_2_without_ch1_receipt", "claim_laptop_live", "change_golu_identity", "select_golu_exact_take", "start_instagram_without_concept", "publish"}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def main():
    try:
        if CH1_CANON.is_symlink() or CH1_CANON.parent.is_symlink() or CH1_CANON.stat().st_size > 20_000:
            raise ValueError("unsafe CH1 canon record")
        contract, board, voice, casting, canon = [json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object) for path in (CONTRACT, BOARD, VOICE, CASTING, CH1_CANON)]
        if not all(isinstance(value, dict) for value in (contract, board, voice, casting, canon)):
            raise ValueError("expected JSON objects")
        canon_hash = hashlib.sha256(CH1_CANON.read_bytes()).hexdigest()
    except (OSError, ValueError):
        print(json.dumps({"ok": False, "failures": ["progression input unreadable, invalid or has duplicate JSON object members"], "line_2_active": False}, indent=2))
        return 1
    receipt_run = subprocess.run([sys.executable, str(ROOT / "scripts/ch1_owner_receipt_gate.py")], cwd=ROOT, capture_output=True, text=True)
    failures = []
    try:
        receipt = json.loads(receipt_run.stdout, object_pairs_hook=unique_object)
        if not isinstance(receipt, dict):
            raise ValueError("expected receipt report object")
    except ValueError:
        receipt = {}
        failures.append("CH1 receipt gate did not return unambiguous JSON")

    review = canon.get("source_review")
    if (set(canon) != {"version", "state", "line_requirements", "owner_confirmed_mapping", "advance_authorized", "source_review"}
            or type(canon.get("version")) is not int or canon.get("version") != 1
            or canon.get("state") != "PENDING_OWNER_CANON" or canon.get("line_requirements") != ["REPOSITORY_RECEIPT_LOCK_READ_ONLY", None, None, None, None]
            or canon.get("owner_confirmed_mapping") is not False or canon.get("advance_authorized") is not False
            or not isinstance(review, dict) or set(review) != {"reviewed_at_utc", "scope", "historical_source_checksums", "finding", "limitations", "owner_clarification"}
            or review.get("historical_source_checksums") != EXPECTED_SOURCE_HASHES
            or review.get("reviewed_at_utc") != "2026-11-13T12:01:07Z"
            or canon_hash != "62e7358eaadc9bbcc6e5cad317ae512717bf10c8dfa7506f6b8569da18ac93bb"
            or any(not isinstance(review.get(key), str) or not review[key] or len(review[key]) > 1000 for key in ("scope", "finding", "limitations"))):
        failures.append("CH1 sub-line canon is ambiguous, unsupported or permits advancement")

    lines = board.get("work_lines")
    if not isinstance(lines, list) or not all(isinstance(row, dict) for row in lines):
        lines = []
        failures.append("parent work lines are malformed")
    names = [row.get("name") for row in lines]
    if names != EXPECTED_SEQUENCE or contract.get("sequence") != EXPECTED_SEQUENCE:
        failures.append("parent line sequence drift")
    if type(contract.get("active_line")) is not int or contract.get("active_line") != 1 or contract.get("active_name") != "CH1 Owner Control":
        failures.append("active line skipped CH1")
    if receipt_run.returncode != 0 or not ((receipt.get("state") == "PENDING_OWNER_RECEIPT" and receipt.get("present") is False) or (receipt.get("state") in ("PENDING_INDEPENDENT_CHANNEL_ID_PIN", "VERIFIED_READ_ONLY_OWNER_CONTROL") and receipt.get("present") is True)):
        failures.append("CH1 owner receipt is invalid or gate output is inconsistent")
    if contract.get("downstream_execution_paused") is not True or contract.get("completed_foundations_preserved") is not True:
        failures.append("downstream pause/preservation drift")
    laptop_name = "Laptop Owner-Approved Bridge"
    ch2_name = "CH2 Toonbaazi — Pending Last"
    laptop_before_ch2 = (
        names.count(laptop_name) == 1
        and names.count(ch2_name) == 1
        and names.index(laptop_name) < names.index(ch2_name)
    )
    if not laptop_before_ch2:
        failures.append("laptop line is missing, duplicated, or not before CH2")

    def obj(value):
        return value if isinstance(value, dict) else {}
    preserved = obj(contract.get("ch2_preservation"))
    roles = obj(voice.get("roles"))
    golu_registry = obj(roles.get("GOLU"))
    golu_casting = obj(obj(casting.get("cast")).get("GOLU"))
    locked_golu_id = golu_casting.get("voice_id")
    if preserved.get("golu_identity_voice_id") != locked_golu_id:
        failures.append("contract Golu identity drift")
    if (not locked_golu_id or golu_registry.get("identity_voice_id") != locked_golu_id
            or golu_casting.get("identity_state") != "OWNER_LOCKED_IDENTITY_CONFIRMED"):
        failures.append("Golu identity differs from owner casting lock")
    if golu_registry.get("exact_take_id") is not None or golu_casting.get("exact_performance_take_locked") is not False:
        failures.append("Golu exact take was silently selected")
    if preserved.get("automatic_voice_selection") is not False or preserved.get("golu_exact_take_locked") is not False:
        failures.append("automatic Golu voice/take selection enabled")

    instagram = obj(obj(contract.get("future_intake")).get("instagram"))
    if instagram.get("state") != "RESERVED_PENDING_OWNER_CONCEPT" or instagram.get("active_work_line") is not False or instagram.get("automatic_action_allowed") is not False:
        failures.append("Instagram was activated before owner concept")
    boundaries = obj(contract.get("boundaries"))
    if set(boundaries) != REQUIRED_BOUNDARIES or any(value is not False for value in boundaries.values()):
        failures.append("strict progression boundary drift")

    # This is a derived, narrow evidence view, not a progression mutation or CI attestation.
    try:
        commit_result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
        source_commit = commit_result.stdout.strip()
        dirty_result = subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=ROOT, capture_output=True)
        worktree = "CLEAN_TRACKED" if dirty_result.returncode == 0 else "DIRTY_TRACKED" if dirty_result.returncode == 1 else "UNKNOWN"
        contract_hash = hashlib.sha256(CONTRACT.read_bytes()).hexdigest()
        receipt_contract_hash = hashlib.sha256((ROOT / "config/ch1-control-contract.json").read_bytes()).hexdigest()
    except (OSError, subprocess.CalledProcessError):
        source_commit, worktree, contract_hash, receipt_contract_hash = None, "UNKNOWN", None, None
    receipt_state = receipt.get("state")
    receipt_pending = (receipt_run.returncode == 0
                       and receipt_state == "PENDING_OWNER_RECEIPT"
                       and receipt.get("present") is False)
    receipt_verified = (receipt_run.returncode == 0
                        and receipt_state == "VERIFIED_READ_ONLY_OWNER_CONTROL"
                        and receipt.get("present") is True)
    # Report this evidence item's state independently of unrelated blockers.
    # The overall gate still fails when any other invariant drifts.
    evidence_state = ("PENDING_EXTERNAL_EVIDENCE" if receipt_pending else
                      "VERIFIED" if receipt_verified else "BLOCKED")
    evidence_view = {
        "requirement_id": "CH1-L1-READ-ONLY-RECEIPT",
        "state": evidence_state,
        "evidence_source": "private owner receipt and separately owner-attested private pin (not included in report)",
        "progression_contract_sha256": contract_hash,
        "receipt_contract_sha256": receipt_contract_hash,
        "validator": "scripts/ch1_owner_receipt_gate.py; scripts/strict_line_progression_gate.py",
        "regression_tests": ["tests/test_ch1_owner_receipt_gate.py", "tests/test_strict_line_progression_gate.py"],
        "source_commit": source_commit,
        "tracked_worktree": worktree,
        "ci_result": "NOT_OBSERVED_BY_THIS_GATE",
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Local receipt contract and read-only owner assertions only; not the complete CH1 Line 1 lock.",
        "limitations": "Owner attestation and original timestamp provenance are not independently authenticated; CI and private evidence are separate. No publishing or channel write authority.",
    }
    report = {
        "ok": not failures,
        "project": "ULTIMATE EXTREME GOD-TIER",
        "active_line": contract.get("active_line"),
        "active_name": contract.get("active_name"),
        "ch1_receipt_state": receipt.get("state"),
        "line_2_active": False,
        "laptop_before_ch2": laptop_before_ch2,
        "golu_identity": golu_registry.get("identity_voice_id"),
        "golu_exact_take_locked": golu_registry.get("exact_take_id") is not None,
        "instagram": instagram.get("state"),
        "derived_evidence": [evidence_view],
        "ch1_subline_mapping": {"state": "PENDING_OWNER_CANON", "reason": "Line 1 is the repository receipt lock; the owner-confirmed requirements for Lines 2–5 remain pending and the parent workboard is not that mapping.", "progression_permitted": False, "record": "config/ch1-subline-canon.json", "record_sha256": canon_hash},
        "failures": failures,
        "truth": contract.get("truth")
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
