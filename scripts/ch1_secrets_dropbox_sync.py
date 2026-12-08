#!/usr/bin/env python3
"""Push CH1 secret files from a local folder into GitHub Actions secrets.

This does NOT talk to Google Drive itself (that needs its own credential,
which would just move the chicken-and-egg problem one step sideways).
The actual flow is:

  1. Owner drops files into the Drive folder "CH1-SECRETS-DROPBOX"
     (see config/ch1-secrets-dropbox.json for the exact filenames).
  2. The agent downloads those files from Drive (via the Drive connector,
     in-session) into one local folder.
  3. This script reads config/ch1-secrets-dropbox.json, finds each
     expected file in that local folder, and pushes its content into the
     matching GitHub Actions secret with `gh secret set`. A file that is
     not present is skipped (not an error) -- e.g. EXPECTED_CHANNEL_ID is
     optional.

Never prints secret values. Requires `gh` to already be logged into an
account with admin/write access to the repo (same one-time requirement
as scripts/ch1_youtube_oauth_consent.py and the SET-*-GITHUB-SECRETS.cmd
helpers).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MAPPING_PATH = ROOT / "config" / "ch1-secrets-dropbox.json"
DEFAULT_REPO = "praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF"


def load_mapping(path: Path = MAPPING_PATH) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    files = data.get("files")
    if not isinstance(files, list):
        raise ValueError("ch1-secrets-dropbox.json: 'files' must be a list")
    for row in files:
        if not isinstance(row, dict) or not row.get("drive_filename") or not row.get("github_secret"):
            raise ValueError("ch1-secrets-dropbox.json: each file entry needs drive_filename + github_secret")
    return files


def sync(local_dir: Path, *, repo: str = DEFAULT_REPO, gh_path: str | None = None,
          mapping: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    gh_path = gh_path or shutil.which("gh")
    if not gh_path:
        return {"ok": False, "reason": "gh CLI not found"}
    mapping = mapping if mapping is not None else load_mapping()

    pushed: list[str] = []
    missing: list[str] = []
    failed: list[dict[str, str]] = []

    for row in mapping:
        file_path = local_dir / row["drive_filename"]
        if not file_path.is_file():
            missing.append(row["drive_filename"])
            continue
        content = file_path.read_text(encoding="utf-8").strip()
        if not content:
            missing.append(row["drive_filename"])
            continue
        proc = subprocess.run(
            [gh_path, "secret", "set", row["github_secret"], "--repo", repo, "--body", content],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            failed.append({"secret": row["github_secret"], "reason": proc.stderr.strip()})
            continue
        pushed.append(row["github_secret"])

    return {"ok": not failed, "pushed": pushed, "missing": missing, "failed": failed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("local_dir", type=Path, help="Folder containing the downloaded Drive secret files")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    args = parser.parse_args(argv)

    result = sync(args.local_dir, repo=args.repo)
    print(json.dumps(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
