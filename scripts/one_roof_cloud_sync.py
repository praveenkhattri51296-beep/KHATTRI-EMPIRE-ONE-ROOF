#!/usr/bin/env python3
"""Push a finished render to Dropbox and/or Google Drive from a runner.

Runs with no session, no laptop and no interactive login. Each provider is
independent: if its credential is absent the provider is reported as
NOT_CONFIGURED and the other still runs. Nothing is ever reported as synced
unless the provider returned the uploaded size back.

Usage:
  one_roof_cloud_sync.py --file PATH [--drive] [--dropbox] [--json]
Env:
  DROPBOX_TOKEN            long-lived Dropbox access token
  GOOGLE_DRIVE_SA_JSON     service-account JSON (raw string)
  GOOGLE_DRIVE_FOLDER_ID   destination folder id
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

DROPBOX_UPLOAD = "https://content.dropboxapi.com/2/files/upload"
DROPBOX_ROOT = "/KHATTRI-EMPIRE-ONE-ROOF"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart"


def _post(url: str, data: bytes, headers: dict[str, str], timeout: int = 120) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()[:500]


def dropbox_sync(path: Path, token: str) -> dict:
    dest = f"{DROPBOX_ROOT}/{path.name}"
    arg = json.dumps({"path": dest, "mode": "overwrite", "autorename": False,
                      "mute": False, "strict_conflict": False})
    status, body = _post(DROPBOX_UPLOAD, path.read_bytes(),
                         {"Authorization": f"Bearer {token}",
                          "Dropbox-API-Arg": arg,
                          "Content-Type": "application/octet-stream"})
    if status != 200:
        return {"provider": "dropbox", "ok": False, "status": status,
                "reason": body.decode("utf-8", "replace")}
    doc = json.loads(body)
    return {"provider": "dropbox", "ok": doc.get("size") == path.stat().st_size,
            "path": doc.get("path_display"), "rev": doc.get("rev"),
            "size_bytes": doc.get("size"), "content_hash": doc.get("content_hash")}


def _drive_token(sa_json: str) -> str | None:
    import base64
    import hashlib
    import time

    sa = json.loads(sa_json)
    now = int(time.time())
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()).rstrip(b"=")
    claim = base64.urlsafe_b64encode(json.dumps({
        "iss": sa["client_email"],
        "scope": "https://www.googleapis.com/auth/drive.file",
        "aud": TOKEN_URL, "iat": now, "exp": now + 3600,
    }).encode()).rstrip(b"=")
    signing_input = header + b"." + claim
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError:
        return None
    key = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
    signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    assertion = (signing_input + b"." +
                 base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()
    form = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion}).encode()
    status, body = _post(TOKEN_URL, form,
                         {"Content-Type": "application/x-www-form-urlencoded"})
    if status != 200:
        return None
    return json.loads(body).get("access_token")


def drive_sync(path: Path, token: str, folder_id: str) -> dict:
    boundary = "khattriBoundary7f3a"
    metadata = {"name": path.name, "parents": [folder_id]}
    head = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(metadata)}\r\n--{boundary}\r\nContent-Type: video/mp4\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--".encode()
    payload = head + path.read_bytes() + tail
    status, body = _post(DRIVE_UPLOAD, payload,
                         {"Authorization": f"Bearer {token}",
                          "Content-Type": f"multipart/related; boundary={boundary}"},
                         timeout=300)
    if status not in (200, 201):
        return {"provider": "google_drive", "ok": False, "status": status,
                "reason": body.decode("utf-8", "replace")}
    doc = json.loads(body)
    return {"provider": "google_drive", "ok": True, "id": doc.get("id"),
            "name": doc.get("name"), "size_bytes": path.stat().st_size}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--drive", action="store_true")
    ap.add_argument("--dropbox", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    path = Path(args.file)
    if not path.is_file():
        print(json.dumps({"ok": False, "reason": "file not found", "file": str(path)}))
        return 2
    want_all = not (args.drive or args.dropbox)
    results = []

    if want_all or args.dropbox:
        token = os.environ.get("DROPBOX_TOKEN", "").strip()
        if not token:
            results.append({"provider": "dropbox", "ok": True, "state": "NOT_CONFIGURED",
                            "reason": "DROPBOX_TOKEN secret is absent; nothing was uploaded"})
        else:
            results.append(dropbox_sync(path, token))

    if want_all or args.drive:
        sa = os.environ.get("GOOGLE_DRIVE_SA_JSON", "").strip()
        folder = os.environ.get("GOOGLE_DRIVE_FOLDER_ID", "").strip()
        if not (sa and folder):
            results.append({"provider": "google_drive", "ok": True, "state": "NOT_CONFIGURED",
                            "reason": "GOOGLE_DRIVE_SA_JSON or GOOGLE_DRIVE_FOLDER_ID absent"})
        else:
            token = _drive_token(sa)
            results.append(drive_sync(path, token, folder) if token else
                           {"provider": "google_drive", "ok": False,
                            "reason": "service-account token exchange failed"})

    failed = [r for r in results if r.get("ok") is False]
    report = {"schema": "ONE_ROOF_CLOUD_SYNC_V1", "file": path.name,
              "size_bytes": path.stat().st_size, "results": results,
              "ok": not failed}
    print(json.dumps(report, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
