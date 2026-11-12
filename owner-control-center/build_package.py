#!/usr/bin/env python3
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "owner-control-center"
OUT = HERE / "Owner-Secure-Control-Center-v1.9.zip"
FILES = [
    HERE / "START-HERE.cmd",
    HERE / "control-center.ps1",
    HERE / "README.md",
    ROOT / "bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip",
    ROOT / "personal-vault/Owner-Secure-Vault-v2.zip",
    ROOT / "owner-guardian/Owner-Guardian-v4.zip",
]
PREFIX = "Owner-Secure-Control-Center-v1.9"

def main():
    missing = [str(p) for p in FILES if not p.is_file()]
    if missing:
        raise SystemExit("Missing required package files: " + ", ".join(missing))
    with ZipFile(OUT, "w", ZIP_DEFLATED, compresslevel=9) as zf:
        for path in FILES:
            info = ZipInfo(f"{PREFIX}/{path.name}", (2025, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes())
    digest=hashlib.sha256(OUT.read_bytes()).hexdigest()
    (HERE/"PACKAGE-SHA256.txt").write_text(f"{digest}  {OUT.name}\n",encoding="utf-8")
    print(OUT)

if __name__ == "__main__":
    main()
