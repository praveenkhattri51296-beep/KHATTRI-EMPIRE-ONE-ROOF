#!/usr/bin/env python3
"""Khattri Blind Laptop Inspector v11 — Zero File Content Read + Ed25519 Owner Sign.

NEVER reads file contents, NEVER opens vaults, NEVER connects to internet.
Skips all 9 sacred zones strictly. Separates SAFE-UPLOAD-TO-DRIVE (public files)
from PRIVATE-KEEP-IN-CRYPTOMATOR-MY-VAULT-01 (NEVER upload private key to Drive!).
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
    priv_dir = base / "PRIVATE-KEEP-IN-CRYPTOMATOR-MY-VAULT-01"
    safe_dir.mkdir(parents=True, exist_ok=True)
    priv_dir.mkdir(parents=True, exist_ok=True)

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
    print("  NEVER UPLOAD TO DRIVE ->", priv_dir, "(move owner-priv.pem into Cryptomator My-Vault-01!)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
