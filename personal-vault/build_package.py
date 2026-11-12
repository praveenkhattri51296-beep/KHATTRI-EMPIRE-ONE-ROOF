#!/usr/bin/env python3
"""Build a deterministic, secret-free Owner Secure Vault V2 Windows package."""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "Owner-Secure-Vault-v2.zip"
FILES = (
    "START-HERE.cmd", "vault-gui.ps1", "auto-backup.ps1", "vault.js",
    "Disable-Auto-Backup.cmd", "Remove-Automation.cmd", "README.md", "SECURITY.txt",
)
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def main() -> None:
    for name in FILES:
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"missing package file: {name}")
    forbidden_names = ("pass.txt", "private-key", "client_secret", "token.json", ".env")
    for name in FILES:
        if any(term in name.lower() for term in forbidden_names):
            raise SystemExit(f"refusing secret-like package member: {name}")
    temporary = OUTPUT.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(FILES):
            info = zipfile.ZipInfo(f"Owner-Secure-Vault-v2/{name}", FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, (ROOT / name).read_bytes())
    temporary.replace(OUTPUT)
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    (ROOT / "PACKAGE-SHA256.txt").write_text(f"{digest}  {OUTPUT.name}\n", encoding="ascii")
    print(f"built {OUTPUT.name}\nsha256 {digest}")


if __name__ == "__main__":
    main()
