#!/usr/bin/env python3
"""Lock active execution to CH1, preserve downstream work, laptop ordering and CH2 voice state."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/strict-line-progression.json"
BOARD = ROOT / "config/ultimate-master-workboard.json"
VOICE = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
CASTING = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json"


def main():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    board = json.loads(BOARD.read_text(encoding="utf-8"))
    voice = json.loads(VOICE.read_text(encoding="utf-8"))
    casting = json.loads(CASTING.read_text(encoding="utf-8"))
    receipt_run = subprocess.run(["python3", str(ROOT / "scripts/ch1_owner_receipt_gate.py")], cwd=ROOT, capture_output=True, text=True)
    failures = []
    try:
        receipt = json.loads(receipt_run.stdout)
    except json.JSONDecodeError:
        receipt = {}
        failures.append("CH1 receipt gate did not return JSON")

    names = [row.get("name") for row in board.get("work_lines", [])]
    if names != contract.get("sequence"):
        failures.append("parent line sequence drift")
    if contract.get("active_line") != 1 or contract.get("active_name") != "CH1 Owner Control":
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

    preserved = contract.get("ch2_preservation", {})
    roles = voice.get("roles", {})
    golu_registry = roles.get("GOLU", {})
    golu_casting = casting.get("cast", {}).get("GOLU", {})
    if preserved.get("golu_identity_voice_id") != "voice-05":
        failures.append("contract Golu identity drift")
    if golu_registry.get("identity_voice_id") != "voice-05" or golu_casting.get("voice_id") != "voice-05":
        failures.append("Golu voice-05 identity was changed")
    if golu_registry.get("exact_take_id") is not None or golu_casting.get("exact_performance_take_locked") is not False:
        failures.append("Golu exact take was silently selected")
    if preserved.get("automatic_voice_selection") is not False or preserved.get("golu_exact_take_locked") is not False:
        failures.append("automatic Golu voice/take selection enabled")

    instagram = contract.get("future_intake", {}).get("instagram", {})
    if instagram.get("state") != "RESERVED_PENDING_OWNER_CONCEPT" or instagram.get("active_work_line") is not False or instagram.get("automatic_action_allowed") is not False:
        failures.append("Instagram was activated before owner concept")
    boundaries = contract.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("strict progression boundary drift")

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
        "failures": failures,
        "truth": contract.get("truth")
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
