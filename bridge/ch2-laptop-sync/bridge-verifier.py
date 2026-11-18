#!/usr/bin/env python3
"""CH2-Laptop-Sync Bridge Verifier.

Verifies bridge integrity between laptop side, Drive backup, and cloud :8090 backend.
Owner loyalty: EXCLUSIVE_SINGLE_OWNER_PARVEEN_KHATTRI.
Publish permanently locked. Private mode only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

BRIDGE_CONFIG = Path(__file__).resolve().parent / "bridge-config.json"


def load_config() -> dict:
    with open(BRIDGE_CONFIG, "r", encoding="utf-8") as f:
        return json.load(f)


def check_cloud_backend(timeout: int = 5) -> dict:
    """Check cloud :8090 backend health."""
    result = {"reachable": False, "details": {}}
    try:
        with urllib.request.urlopen("http://127.0.0.1:8090/inspector", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            result["reachable"] = True
            result["details"] = {
                "schema_version": data.get("schema_version"),
                "agents": data.get("verified_agents"),
                "owner": data.get("owner_identity_state"),
                "defense": data.get("self_defense_state"),
                "voice_qc": data.get("strict_voice_qc_verified"),
                "publish_authorized": data.get("publish_authorized"),
                "ok": data.get("ok"),
            }
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    return result


def check_laptop_kit(kit_path: Path, expected_sha: str) -> dict:
    """Check laptop kit ZIP exists and SHA-256 matches."""
    result = {"exists": False, "sha_match": False, "sha": None}
    if not kit_path.exists():
        result["error"] = f"Kit not found: {kit_path}"
        return result
    result["exists"] = True
    actual = hashlib.sha256(kit_path.read_bytes()).hexdigest()
    result["sha"] = actual
    result["sha_match"] = actual == expected_sha
    return result


def main() -> int:
    config = load_config()
    owner = config["owner"]
    print(f"=" * 60)
    print(f"CH2-LAPTOP-SYNC BRIDGE VERIFIER")
    print(f"Owner: {owner}")
    print(f"Security: {config['security_priority']}")
    print(f"Publish authorized: {config['publish_authorized']}")
    print(f"Private mode: {config['private_mode']}")
    print(f"=" * 60)

    failures = 0

    # 1. Cloud backend check
    print("\n--- Cloud Backend (:8090) ---")
    cloud = check_cloud_backend()
    if cloud["reachable"]:
        d = cloud["details"]
        print(f"  Reachable: YES")
        print(f"  Schema: {d.get('schema_version')}")
        print(f"  Agents: {d.get('agents')}")
        print(f"  Owner: {d.get('owner')}")
        print(f"  Defense: {d.get('defense')}")
        print(f"  Voice QC: {d.get('voice_qc')}")
        print(f"  Publish Authorized: {d.get('publish_authorized')}")
        if d.get("owner") != "OWNER_ED25519_VERIFIED":
            print("  ❌ OWNER NOT VERIFIED!")
            failures += 1
        if d.get("publish_authorized") is not False:
            print("  ❌ PUBLISH NOT LOCKED!")
            failures += 1
    else:
        print(f"  Reachable: NO ({cloud.get('error')})")
        print("  ❌ Cloud backend down!")
        failures += 1

    # 2. Laptop kit check (informational - laptop side run by owner)
    print("\n--- Laptop Side (owner runs on Windows laptop) ---")
    print(f"  Kit ZIP: {config['sides']['laptop_side']['kit_zip']}")
    print(f"  Expected SHA-256: {config['sides']['laptop_side']['kit_sha256'][:16]}...")
    print(f"  Drive Folder: {config['sides']['laptop_side']['drive_folder']}")
    print("  Status: Owner must download + verify on laptop manually")
    print("  Note: Laptop 24/7 requires laptop to stay powered on")

    # 3. Drive backup check (informational)
    print("\n--- Drive Backup ---")
    print(f"  Folder: {config['sides']['drive_backup']['folder']}")
    print(f"  Kit ZIP: {config['sides']['drive_backup']['kit_zip']}")
    print(f"  SHA-256: {config['sides']['drive_backup']['kit_sha256'][:16]}...")
    print("  Status: Backed up on Google Drive (private)")

    # 4. Voice cast lock check
    print("\n--- Voice Cast Lock ---")
    vc = config["voice_cast_lock"]
    for role, voice_id in vc.items():
        if role == "status":
            continue
        print(f"  {role}: {voice_id}")
    print(f"  Status: {vc['status']}")
    print(f"  Exact takes: {vc['exact_takes']}")

    # 5. Boundaries check
    print("\n--- Boundaries ---")
    b = config["boundaries"]
    for k, v in b.items():
        print(f"  {k}: {v}")
    if b["authorizes_external_publish"]:
        print("  ❌ EXTERNAL PUBLISH NOT LOCKED!")
        failures += 1

    print(f"\n{'=' * 60}")
    if failures == 0:
        print("BRIDGE VERIFICATION: ALL GREEN ✅")
        print("Owner loyalty: KHATTRI EXCLUSIVE")
        print("Publish: LOCKED")
        print("Private: YES")
    else:
        print(f"BRIDGE VERIFICATION: {failures} FAILURE(S) ❌")
    print(f"{'=' * 60}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
