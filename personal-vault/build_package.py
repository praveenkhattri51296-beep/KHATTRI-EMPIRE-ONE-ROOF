#!/usr/bin/env python3
"""Build a deterministic, secret-free Personal Vault Windows package."""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "Personal-Encrypted-Vault-v1.zip"
FILES = ("START-HERE.cmd", "vault.js", "README.md", "SECURITY.txt")
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def main() -> None:
    for name in FILES:
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"missing package file: {name}")
    forbidden = ("pass.txt", "private-key", "oauth", "token.json", ".env")
    for name in FILES:
        if any(term in name.lower() for term in forbidden):
            raise SystemExit(f"refusing secret-like package member: {name}")
    temporary = OUTPUT.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(FILES):
            info = zipfile.ZipInfo(f"Personal-Encrypted-Vault-v1/{name}", FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, (ROOT / name).read_bytes())
    temporary.replace(OUTPUT)
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    (ROOT / "PACKAGE-SHA256.txt").write_text(f"{digest}  {OUTPUT.name}\n", encoding="ascii")
    print(f"built {OUTPUT.name}\nsha256 {digest}")


if __name__ == "__main__":
    main()
