#!/usr/bin/env python3
"""Khattri Blind Laptop Inspector v11 — Zero File Content Read + Ed25519 Owner Sign.

NEVER reads file contents, NEVER opens vaults, NEVER connects to internet.
Skips all 9 sacred zones strictly. Separates SAFE-UPLOAD-TO-DRIVE (public files)
from the private key directory, which lives OUTSIDE any cloud-synced folder.

OWNER FIX 2026-11-21: the private key directory used to be created inside the
kit folder. On this laptop the kit folder sits inside a synced Google Drive
mount, so the key was synced to Drive four times (17, 18, 19, 19 Nov 2026).
The docstring above always said "NEVER upload private key to Drive" but no code
enforced it. This version refuses paths matching known cloud-sync markers. That
heuristic cannot detect every custom mount or sync client and does NOT prove a
candidate is local or unsynced; verify the destination on the Owner's device
before generating or storing any private key.
"""
from __future__ import annotations
import hashlib, json, os, shutil, string, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

FORBIDDEN = (
    "trading", "finance", "khattri", "cryptomator", "my-vault-01",
    "personal_vault", "crypto_wallets", "vault", "token-security",
    "private-keep", "credentials", "windows", "program files", "$recycle.bin",
    "system volume information", "appdata", "programdata",
)

# Any folder whose resolved path contains one of these is treated as cloud-synced.
# The private key must NEVER be written under any of them.
CLOUD_SYNC_MARKERS = (
    "my drive", "google drive", "googledrive", "drivefs", "onedrive",
    "dropbox", "icloud", "box sync", "mega sync", "pcloud",
)

def is_cloud_synced(path: Path) -> bool:
    """True when the resolved path sits inside a known cloud-synced root."""
    text = str(path.resolve()).replace("/", "\\").lower()
    return any(marker in text for marker in CLOUD_SYNC_MARKERS)

def private_key_dir(base: Path) -> Path:
    """Choose a candidate outside paths matching known cloud-sync markers.

    This string/path heuristic is NOT proof that a path is local or unsynced.
    Custom mounts, junctions, sync clients, and OS-managed sync roots can evade
    marker matching. Owner must verify the destination on-device before use.

    Preference order:
      1. ~/.khattri-vault, if no known marker matches
      2. <base>/PRIVATE-KEEP-..., if no known marker matches
    Raises only when both candidates match known markers; it cannot certify
    either candidate safe from synchronization.
    """
    local = Path.home() / ".khattri-vault"
    if not is_cloud_synced(local):
        return local
    fallback = base / "PRIVATE-KEEP-IN-CRYPTOMATOR-MY-VAULT-01"
    if not is_cloud_synced(fallback):
        return fallback
    raise RuntimeError(
        "REFUSED: every candidate private-key path is cloud-synced. "
        "Move the kit out of Drive, or set a local HOME, before running."
    )

def find_openssl() -> str:
    found = shutil.which("openssl")
    if found:
        return found
    for cand in (
        r"C:\Program Files\Git\usr\bin\openssl.exe",
        r"C:\Program Files\Git\mingw64\bin\openssl.exe",
        r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
    ):
        if Path(cand).is_file():
            return cand
    raise RuntimeError("OpenSSL not found. Install Git for Windows or OpenSSL.")

def main() -> int:
    base = Path(__file__).resolve().parent / "KHATTRI-BLIND-OUTPUT"
    safe_dir = base / "SAFE-UPLOAD-TO-DRIVE"
    # FIX 2026-11-21: never place the private key under a cloud-synced root.
    priv_dir = private_key_dir(base)
    if is_cloud_synced(safe_dir):
        print("WARN: public output folder is cloud-synced (that is intended; only public files live here).")
    safe_dir.mkdir(parents=True, exist_ok=True)
    priv_dir.mkdir(parents=True, exist_ok=True)
    if is_cloud_synced(priv_dir):
        raise RuntimeError("REFUSED: private key directory is cloud-synced: " + str(priv_dir))

    drives = []
    folders = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            d = Path(f"{letter}:\\")
            if d.exists():
                drives.append(f"{letter}:")
                try:
                    for entry in sorted(d.iterdir()):
                        if not entry.is_dir() or entry.is_symlink():
                            continue
                        low = entry.name.casefold()
                        if any(tok in low for tok in FORBIDDEN) or entry.name.startswith("."):
                            continue
                        try:
                            cnt = sum(1 for _ in entry.iterdir())
                        except OSError:
                            cnt = 0
                        folders.append({"drive": f"{letter}:", "name": entry.name, "item_count": cnt})
                except OSError:
                    pass
    else:
        drives = ["/"]

    manifest = {
        "schema": "khattri-blind-laptop-manifest-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "blind_mode": True,
        "zero_file_content_read": True,
        "remote_execution_enabled": False,
        "vault_opened": False,
        "drives_checked": drives,
        "important_folders": folders[:200],
    }
    manifest_path = safe_dir / "blind-manifest.json"
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    openssl = find_openssl()
    priv_key = priv_dir / "owner-priv.pem"
    pub_key = safe_dir / "owner-pub.pem"
    if not priv_key.is_file():
        subprocess.run([openssl, "genpkey", "-algorithm", "ED25519", "-out", str(priv_key)], check=True)
    subprocess.run([openssl, "pkey", "-in", str(priv_key), "-pubout", "-out", str(pub_key)], check=True)

    attestation = {
        "owner_id": "Parveen-Puri-Khattri-Owner",
        "signed_at_utc": datetime.now(timezone.utc).isoformat(),
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "trading_finance_access": False,
        "allowed_channels": ["CH1", "CH2"],
        "blind_manifest_sha256": manifest_sha,
    }
    att_path = safe_dir / "owner-attestation.json"
    att_path.write_text(json.dumps(attestation, indent=2) + "\n", encoding="utf-8")
    sig_path = safe_dir / "owner-attestation.sig"
    subprocess.run(
        [openssl, "pkeyutl", "-sign", "-inkey", str(priv_key), "-rawin", "-in", str(att_path), "-out", str(sig_path)],
        check=True,
    )
    print("OK: Signed blind manifest generated.")
    print("  SAFE TO UPLOAD ONLY ->", safe_dir)
    print("  PRIVATE KEY CANDIDATE (sync status NOT verified) ->", priv_dir)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
