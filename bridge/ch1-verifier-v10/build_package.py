#!/usr/bin/env python3
import hashlib,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent;NAME='UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10';OUT=ROOT/(NAME+'.zip');FILES=['APPROVE-READONLY.cmd','README.md','RUN-READONLY.cmd','START-HERE.cmd','verifier.py']
with zipfile.ZipFile(OUT,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
 for name in FILES:
  info=zipfile.ZipInfo(f'{NAME}/{name}',(2026,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o644<<16;archive.writestr(info,(ROOT/name).read_bytes())
digest=hashlib.sha256(OUT.read_bytes()).hexdigest();(ROOT/'PACKAGE-SHA256.txt').write_text(f'{digest}  {OUT.name}\n');print(digest)
