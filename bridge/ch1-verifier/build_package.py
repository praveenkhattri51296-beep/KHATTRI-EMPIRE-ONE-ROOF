#!/usr/bin/env python3
"""Build a deterministic, secret-free Windows verifier package."""
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = (
    "bridge.js", "dpapi.ps1", "node-runner.ps1", "install.ps1", "remove.ps1", "README.md",
    "START-HERE.cmd", "Run-Once.cmd", "Disable-Bridge.cmd", "Remove-Bridge.cmd",
)
PACKAGE = ROOT / "UnfortunatelyHuman-ReadOnly-Verifier-v8.zip"
MANIFEST = ROOT / "SHA256SUMS.txt"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    MANIFEST.write_text("".join(f"{digest(ROOT / name)}  {name}\n" for name in FILES), encoding="utf-8")
    with zipfile.ZipFile(PACKAGE, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in (*FILES, MANIFEST.name):
            info = zipfile.ZipInfo(f"UnfortunatelyHuman-ReadOnly-Verifier-v8/{name}", (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, (ROOT / name).read_bytes(), compresslevel=9)
    (ROOT / "PACKAGE-SHA256.txt").write_text(f"{digest(PACKAGE)}  {PACKAGE.name}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
