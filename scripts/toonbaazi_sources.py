#!/usr/bin/env python3
"""Offline, immutable import/verification for owner-exported Drive canon files."""
from __future__ import annotations
import argparse, hashlib, json, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "toonbaazi/dna/drive-source-manifest.json"
DEST = ROOT / "toonbaazi/dna/sources"

def sha256(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024), b""): h.update(block)
    return h.hexdigest()

def main(argv=None) -> int:
    ap=argparse.ArgumentParser(description="Verify or immutably import owner-exported Toonbaazi source files")
    ap.add_argument("source_dir", type=Path)
    ap.add_argument("--import-verified", action="store_true")
    args=ap.parse_args(argv)
    manifest=json.loads(MANIFEST.read_text())
    rows=[]; verified=[]
    for item in manifest["sources"]:
        name=item["name"]
        if Path(name).name != name:
            print("REFUSED unsafe manifest filename",file=sys.stderr); return 2
        source=args.source_dir/name
        actual=sha256(source) if source.is_file() else None
        ok=actual == item["sha256"]
        rows.append({"role":item["role"],"file":name,"present":source.is_file(),"verified":ok})
        if ok: verified.append((source, name, item["sha256"]))
    all_ok=len(verified) == len(manifest["sources"])
    imported=False
    if all_ok and args.import_verified:
        DEST.mkdir(parents=True,exist_ok=True)
        for _, name, expected in verified:
            target=DEST/name
            if target.exists() and sha256(target) != expected:
                print(f"REFUSED overwrite of changed locked source: {target}",file=sys.stderr); return 2
        for source, name, _ in verified:
            target=DEST/name
            if not target.exists(): shutil.copyfile(source,target)
        imported=True
    print(json.dumps({"ok":all_ok,"imported":imported,"sources":rows},indent=2))
    return 0 if all_ok else 1
if __name__ == "__main__": raise SystemExit(main())
