#!/usr/bin/env python3
"""Build deterministic, secret-free Owner Guardian V4 package."""
import hashlib
import zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
FILES=("guardian.ps1","storage-inventory.ps1","storage-plan.ps1","install.ps1","remove.ps1","README.md","START-HERE.cmd","Disable-Guardian.cmd","Remove-Guardian.cmd")
MANIFEST=ROOT/"SHA256SUMS.txt"
PACKAGE=ROOT/"Owner-Guardian-v4.zip"
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
    MANIFEST.write_text("".join(f"{digest(ROOT/name)}  {name}\n" for name in FILES),encoding="utf-8")
    with zipfile.ZipFile(PACKAGE,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name in (*FILES,MANIFEST.name):
            info=zipfile.ZipInfo(f"Owner-Guardian-v4/{name}",(2026,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100600<<16
            archive.writestr(info,(ROOT/name).read_bytes(),compresslevel=9)
    (ROOT/"PACKAGE-SHA256.txt").write_text(f"{digest(PACKAGE)}  {PACKAGE.name}\n",encoding="utf-8")
if __name__=="__main__":main()
