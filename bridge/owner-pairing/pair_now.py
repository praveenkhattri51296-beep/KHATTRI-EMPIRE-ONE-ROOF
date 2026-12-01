"""One-shot orchestrator for the owner-pairing flow.

This does NOT change any security behaviour of bridge_pair.py. It only
removes the manual menu/copy-paste friction by chaining the same CLI
actions (init -> request -> approve -> confirm -> status) in one run,
using the existing script's own JSON output to carry the device
fingerprint between steps instead of asking the owner to retype it.

The owner's private key path is still typed by the owner, at runtime,
interactively. It is never hardcoded, never read by this file, never
logged, never written to any state file, and never leaves this single
local process (bridge_pair.py's own OpenSSL subprocess is what touches
the key bytes, exactly as before).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BRIDGE_PAIR = HERE / "bridge_pair.py"


def run(args: list[str]) -> dict:
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(BRIDGE_PAIR), *args, "--json"],
        capture_output=True, text=True, cwd=str(HERE),
    )
    out = (proc.stdout or "").strip()
    try:
        payload = json.loads(out) if out else {}
    except json.JSONDecodeError:
        payload = {}
    payload.setdefault("_returncode", proc.returncode)
    payload.setdefault("_stderr", (proc.stderr or "").strip())
    return payload


def main() -> int:
    kit_root_args: list[str] = []
    if len(sys.argv) > 1 and sys.argv[1]:
        kit_root_args = ["--kit-root", sys.argv[1]]

    print("=" * 78)
    print("  KHATTRI SUPREME V1 - OWNER PAIRING (one double-click, one-time)")
    print("  Zero network. Your private key stays on this computer and is")
    print("  never printed, copied, or sent anywhere.")
    print("=" * 78)

    status = run(["--status", *kit_root_args])
    if status.get("ok") and status.get("paired"):
        print("\nAlready paired. Nothing to do.")
        print(json.dumps(status, indent=2, sort_keys=True))
        return 0

    if not status.get("device_fingerprint"):
        print("\n[1/4] Generating this laptop's device key...")
        init_result = run(["--init"])
        if not init_result.get("ok"):
            print("BLOCKED:", init_result.get("blocked", init_result))
            return 2
        print("      Done.")

    print("\n[2/4] Writing a one-time pairing request...")
    request_result = run(["--request", *kit_root_args])
    if not request_result.get("ok"):
        print("BLOCKED:", request_result.get("blocked", request_result))
        return 2
    fingerprint = request_result.get("device_fingerprint")
    if not fingerprint:
        print("BLOCKED: no device fingerprint returned; nothing approved.")
        return 2
    print(f"      Device fingerprint: {fingerprint}")

    print("\n[3/4] Owner approval - this needs YOUR private key, once.")
    priv_path = input("      Path to owner-priv.pem (inside your unlocked vault): ").strip().strip('"')
    if not priv_path:
        print("BLOCKED: no key path given; nothing approved.")
        return 2

    approve_result = run(["--approve", *kit_root_args,
                           "--owner-priv", priv_path,
                           "--device-fingerprint", fingerprint])
    priv_path = ""  # noqa: F841 - drop the reference as soon as it is no longer needed
    if not approve_result.get("ok"):
        print("BLOCKED:", approve_result.get("blocked", approve_result))
        return 2
    print("      Signature verified against the pinned owner key. Approved.")

    print("\n[4/4] Confirming pairing...")
    confirm_result = run(["--confirm", *kit_root_args])
    if not confirm_result.get("ok"):
        print("BLOCKED:", confirm_result.get("blocked", confirm_result))
        return 2

    print("\nPAIRED.")
    print(json.dumps(confirm_result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
