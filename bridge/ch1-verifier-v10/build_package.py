#!/usr/bin/env python3
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10"
OUT = ROOT / (NAME + ".zip")
PAYLOAD_FILES = [
    "APPROVE-READONLY.cmd",
    "README.md",
    "RUN-READONLY.cmd",
    "START-HERE.cmd",
    "verifier.py",
]
MANIFEST = "PACKAGE-CONTENTS-SHA256.json"
manifest = {
    "schema": 1,
    "algorithm": "sha256",
    "files": {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        for name in PAYLOAD_FILES
    },
}
(ROOT / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for name in PAYLOAD_FILES + [MANIFEST]:
        info = zipfile.ZipInfo(f"{NAME}/{name}", (2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        archive.writestr(info, (ROOT / name).read_bytes())
digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
(ROOT / "PACKAGE-SHA256.txt").write_text(f"{digest}  {OUT.name}\n")
print(digest)
