#!/usr/bin/env python3
"""Build a deterministic non-executable archive of separate owner packages."""
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "owner-safe-archive"
OUT = HERE / "Owner-Safe-Archive-v1.zip"
PREFIX = "Owner-Safe-Archive-v1"
SOURCES = {
    "UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip": ROOT / "bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip",
    "Owner-Guardian-v4.zip": ROOT / "owner-guardian/Owner-Guardian-v4.zip",
    "Owner-Secure-Vault-v2.zip": ROOT / "personal-vault/Owner-Secure-Vault-v2.zip",
    "README.md": HERE / "README.md",
}
MANIFEST = HERE / "ARCHIVE-MANIFEST-SHA256.json"


def main():
    missing = [str(path) for path in SOURCES.values() if not path.is_file()]
    if missing:
        raise SystemExit("Missing source package: " + ", ".join(missing))
    manifest = {
        "schema": 1,
        "name": "Owner Safe Archive V1",
        "algorithm": "sha256",
        "archive_type": "storage_only_no_launcher",
        "packages_remain_separate": True,
        "contains_secrets": False,
        "files": {
            name: {
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            for name, path in sorted(SOURCES.items())
        },
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    entries = {**SOURCES, MANIFEST.name: MANIFEST}
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in sorted(entries.items()):
            info = zipfile.ZipInfo(f"{PREFIX}/{name}", (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    (HERE / "PACKAGE-SHA256.txt").write_text(f"{digest}  {OUT.name}\n", encoding="utf-8")
    print(digest)


if __name__ == "__main__":
    main()
