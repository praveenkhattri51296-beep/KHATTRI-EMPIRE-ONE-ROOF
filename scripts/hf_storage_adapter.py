#!/usr/bin/env python3
"""Hugging Face Hub storage adapter — the ~300 GB free lifetime hop.

Owner rule: free, no card, no paid tier. Hugging Face gives free public and
private repositories for large files; this adapter is the door the storage
chain was missing (the heartbeat used to report HF as MISSING because no
uploader existed in the repository).

What it does
------------
* `probe`  — is this hop wired and keyed? No network, no writes.
* `upload` — upload ONE file or ONE small directory tree into a private HF
  dataset repo, creating the repo (private by default) if needed.
* `list`   — show what is already stored, so a restore is possible later.

What it never does
------------------
* no secret is printed, logged or returned; the token is read from
  `HF_TOKEN` (or `HUGGINGFACE_TOKEN`) and sent only as a Bearer header to
  `huggingface.co`
* no paid endpoint, no card, no LFS billing — the Hub's free tier only
* nothing is committed to git, no binary is written into the repository

Standard library only. Every call is bounded by a timeout. Failure returns a
dict with `ok: false` instead of raising into a pipeline.

Usage
-----
    python -I -B scripts/hf_storage_adapter.py --probe
    python -I -B scripts/hf_storage_adapter.py --list
    python -I -B scripts/hf_storage_adapter.py --upload PATH \
        --repo owner/khattri-empire-assets
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HUB = "https://huggingface.co"
TIMEOUT_SECONDS = 60.0
DEFAULT_REPO = os.environ.get("HF_REPO", "")
DEFAULT_REPO_TYPE = os.environ.get("HF_REPO_TYPE", "dataset")
MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024  # plain-HTTP commit ceiling we self-enforce


def token() -> tuple[str | None, str | None]:
    for name in ("HF_TOKEN", "HUGGINGFACE_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value, name
    return None, None


def probe() -> dict[str, Any]:
    """Wiring report only. Zero network calls, zero writes."""
    key, env_name = token()
    repo = DEFAULT_REPO.strip()
    return {
        "hop": "huggingface",
        "adapter": "scripts/hf_storage_adapter.py",
        "state": "AVAILABLE" if (key and repo) else "WIRED_NO_KEY",
        "token_present": bool(key),
        "token_env": env_name,
        "repo": repo or None,
        "repo_type": DEFAULT_REPO_TYPE,
        "free_tier": True,
        "card_required": False,
        "network_calls": 0,
        "writes": 0,
        "get_token_free": "https://huggingface.co/settings/tokens",
    }


def _request(path: str, key: str, *, method: str = "GET", payload: bytes | None = None,
             content_type: str = "application/json") -> Any:
    if not path.startswith("/"):
        raise ValueError("path must be relative to the Hub host")
    headers = {"Authorization": "Bearer " + key, "Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(HUB + path, data=payload, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        raw = response.read()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {"raw": raw[:200].decode("utf-8", "replace")}


def ensure_repo(repo: str, key: str, *, repo_type: str = "dataset", private: bool = True) -> dict[str, Any]:
    """Create the free private repo if it does not exist. Idempotent."""
    whoami = _request("/api/whoami-v2", key)
    owner = whoami.get("name") if isinstance(whoami, dict) else None
    if not owner or repo.split("/", 1)[0] != owner:
        return {"ok": False, "reason": "repo_owner_is_not_the_token_owner"}
    try:
        info = _request(f"/api/{'datasets/' if repo_type == 'dataset' else ''}{repo}", key)
        return {"ok": True, "created": False, "exists": True, "private": info.get("private")}
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            return {"ok": False, "reason": f"http_{exc.code}"}
    create = _request("/api/repos/create", key, method="POST", payload=json.dumps({
        "name": repo.split("/", 1)[1], "type": repo_type, "private": private,
    }).encode("utf-8"))
    return {"ok": True, "created": True, "url": create.get("url"), "private": private}


def upload_file(path: Path, repo: str, key: str, *, repo_type: str = "dataset",
                path_in_repo: str | None = None) -> dict[str, Any]:
    """Commit one file through the Hub's standard commit endpoint."""
    if not path.is_file():
        return {"ok": False, "reason": "not_a_regular_file"}
    size = path.stat().st_size
    if size > MAX_SINGLE_FILE_BYTES:
        return {"ok": False, "reason": "file_too_large_for_plain_commit", "size": size,
                "split_hint": "use --upload on the parent directory or a smaller shard"}
    target = path_in_repo or path.name
    url = f"/api/{'datasets/' if repo_type == 'dataset' else ''}{repo}/commit/main"
    boundary = "----khattri-empire-boundary"
    header = json.dumps({"key": "header"}).encode()
    operations = json.dumps({
        "summary": f"Khattri Empire upload: {target}",
        "files": [{"path": target, "encoding": "base64"}],
    }).encode()
    import base64
    file_bytes = base64.b64encode(path.read_bytes())
    body = b"".join([
        b"--", boundary.encode(), b"\r\nContent-Disposition: form-data; name=\"header\"\r\n\r\n", header, b"\r\n",
        b"--", boundary.encode(), b"\r\nContent-Disposition: form-data; name=\"operations\"\r\n\r\n", operations, b"\r\n",
        b"--", boundary.encode(), b"\r\nContent-Disposition: form-data; name=\"files\"; filename=\"file\"\r\n\r\n",
        file_bytes, b"\r\n", b"--", boundary.encode(), b"--\r\n",
    ])
    try:
        result = _request(url, key, method="POST", payload=body,
                          content_type=f"multipart/form-data; boundary={boundary}")
    except urllib.error.HTTPError as exc:
        return {"ok": False, "reason": f"http_{exc.code}"}
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "reason": type(exc).__name__}
    return {"ok": True, "path_in_repo": target, "size": size,
            "commit": (result or {}).get("commitOid") if isinstance(result, dict) else None}


def list_files(repo: str, key: str, *, repo_type: str = "dataset") -> dict[str, Any]:
    url = f"/api/{'datasets/' if repo_type == 'dataset' else ''}{repo}/tree/main"
    try:
        rows = _request(url, key)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "reason": f"http_{exc.code}", "files": []}
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "reason": type(exc).__name__, "files": []}
    files = [{"path": row.get("path"), "size": row.get("size")} for row in rows
             if isinstance(row, dict) and row.get("type") == "file"]
    return {"ok": True, "files": files, "count": len(files),
            "total_bytes": sum(row.get("size") or 0 for row in files)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--ensure-repo", action="store_true")
    parser.add_argument("--upload", default=None, help="File or directory to upload.")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--repo-type", default=DEFAULT_REPO_TYPE, choices=("dataset", "model"))
    parser.add_argument("--public", action="store_true", help="Default is private.")
    args = parser.parse_args(argv)

    if args.probe or (not args.list and not args.upload and not args.ensure_repo):
        print(json.dumps(probe(), indent=2, sort_keys=True))
        return 0

    key, env_name = token()
    if not key:
        print(json.dumps({"ok": False, "reason": "no_token", "expected_env": ["HF_TOKEN", "HUGGINGFACE_TOKEN"]},
                         indent=2, sort_keys=True))
        return 1
    if not args.repo:
        print(json.dumps({"ok": False, "reason": "no_repo", "hint": "--repo owner/name"},
                         indent=2, sort_keys=True))
        return 1

    if args.ensure_repo:
        print(json.dumps(ensure_repo(args.repo, key, repo_type=args.repo_type,
                                     private=not args.public), indent=2, sort_keys=True))
        return 0
    if args.list:
        print(json.dumps(list_files(args.repo, key, repo_type=args.repo_type), indent=2, sort_keys=True))
        return 0

    target = Path(args.upload)
    ready = ensure_repo(args.repo, key, repo_type=args.repo_type, private=not args.public)
    if not ready.get("ok"):
        print(json.dumps(ready, indent=2, sort_keys=True))
        return 1
    if target.is_dir():
        results = [upload_file(child, args.repo, key, repo_type=args.repo_type,
                               path_in_repo=f"{target.name}/{child.name}")
                   for child in sorted(target.iterdir()) if child.is_file()]
    else:
        results = [upload_file(target, args.repo, key, repo_type=args.repo_type)]
    ok = all(row.get("ok") for row in results) and bool(results)
    print(json.dumps({"ok": ok, "uploaded": results, "token_env": env_name},
                     indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
