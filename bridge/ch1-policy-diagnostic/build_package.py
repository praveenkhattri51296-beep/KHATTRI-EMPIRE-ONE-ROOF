#!/usr/bin/env python3
"""Build the deterministic, secret-free CH1 CMD policy diagnostic."""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = ("START-DIAGNOSTIC.cmd", "README.md")
PACKAGE = ROOT / "UnfortunatelyHuman-Policy-Diagnostic-v1.zip"
MANIFEST = ROOT / "SHA256SUMS.txt"
PACKAGE_MANIFEST = ROOT / "PACKAGE-SHA256.txt"
ARCHIVE_ROOT = "UnfortunatelyHuman-Policy-Diagnostic-v1"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    MANIFEST.write_text(
        "".join(f"{digest(ROOT / name)}  {name}\n" for name in FILES),
        encoding="utf-8",
    )
    with zipfile.ZipFile(PACKAGE, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in (*FILES, MANIFEST.name):
            info = zipfile.ZipInfo(f"{ARCHIVE_ROOT}/{name}", (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, (ROOT / name).read_bytes(), compresslevel=9)
    PACKAGE_MANIFEST.write_text(f"{digest(PACKAGE)}  {PACKAGE.name}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
