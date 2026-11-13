#!/usr/bin/env python3
"""Verify the Toonbaazi identity and protected-cloud-folder lock."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "config/toonbaazi-channel-lock.json"
EXPECTED_PUBLIC_NAME = "Toonbaazi"
EXPECTED_SYSTEM_NAME = "TOONBAAZI ULTIMATE EXTREME GOD TIER"
EXPECTED_FOLDER_ID = "14hKKGyvGOrlhAM8dD9Jd7csC0IKe8Cxy"


def verify() -> dict:
    data = json.loads(LOCK.read_text(encoding="utf-8"))
    failures: list[str] = []
    if data.get("channel_identity") != EXPECTED_PUBLIC_NAME or data.get("production_system_name") != EXPECTED_SYSTEM_NAME or data.get("identity_locked") is not True:
        failures.append("Toonbaazi identity lock drift")
    if data.get("parent_project") != "ULTIMATE EXTREME GOD-TIER" or data.get("subproject") != "CH2" or data.get("subproject_status") != "ACTIVE_INTERNAL_PROJECT_LABEL":
        failures.append("ULTIMATE/CH2 project hierarchy drift")
    if "public channel identity remains Toonbaazi" not in data.get("public_identity_rule", ""):
        failures.append("CH2/public identity boundary drift")
    if data.get("production_work_allowed") is not True:
        failures.append("identity lock incorrectly blocks production work")
    for key in (
        "external_publish_authorized",
        "channel_rename_authorized",
        "channel_delete_authorized",
        "external_account_mutation_authorized",
    ):
        if data.get(key) is not False:
            failures.append(f"unsafe channel authority: {key}")
    folder = data.get("protected_google_drive_folder", {})
    if folder.get("id") != EXPECTED_FOLDER_ID or folder.get("metadata_verified") is not True:
        failures.append("protected Khattri folder identity drift")
    if folder.get("contents_read") is not False or folder.get("permissions_changed") is not False or folder.get("sharing_changed") is not False:
        failures.append("protected folder read/sharing boundary violated")
    receipt = ROOT / folder.get("receipt", "")
    if folder.get("mutation_performed") is not True or folder.get("current_mutation_authorized") is not False or not receipt.is_file():
        failures.append("owner-authorized backup receipt/relock drift")
    boundaries = data.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("channel lock boundary authorizes unsafe action")
    return {
        "ok": not failures,
        "channel_identity": data.get("channel_identity"),
        "identity_locked": data.get("identity_locked"),
        "production_work_allowed": data.get("production_work_allowed"),
        "external_publish_authorized": data.get("external_publish_authorized"),
        "protected_folder": {
            "name": folder.get("name"),
            "metadata_verified": folder.get("metadata_verified"),
            "contents_read": folder.get("contents_read"),
            "mutation_performed": folder.get("mutation_performed"),
        },
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not args.verify:
        parser.error("use --verify")
    report = verify()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
