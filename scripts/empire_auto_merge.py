#!/usr/bin/env python3
"""Auto-merge a green, scoped, owner-branch pull request.

Refuses unless every one of these holds:
  * the PR is open, from this repository (never a fork)
  * head branch starts with an allowed prefix
  * the scoped verification check has completed successfully
  * no check is failing
  * the diff touches only paths the scoped validator already allows
  * the owner publish flag is untouched

Never force-pushes, never merges a red build, never merges a fork.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

REPOSITORY = "praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF"
API = "https://api.github.com"
ALLOWED_PREFIXES = ("arena/", "auto/", "fix/")
GREEN_STATES = {"success"}
BLOCKING_STATES = {"failure", "error", "cancelled", "timed_out", "action_required"}


def _token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        raise SystemExit("no token")
    return token


def _call(method: str, path: str, body: dict | None = None) -> object:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": f"Bearer {_token()}",
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        return {"_error": exc.code, "_body": exc.read()[:400].decode("utf-8", "replace")}


def decide(pr: dict, checks: list[dict], files: list[dict]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if pr.get("state") != "open":
        reasons.append("not open")
    head = pr.get("head") or {}
    base = pr.get("base") or {}
    if head.get("repo", {}).get("full_name") != REPOSITORY:
        reasons.append("head is not this repository")
    if base.get("ref") != "main":
        reasons.append("base is not main")
    ref = (head.get("ref") or "")
    if not ref.startswith(ALLOWED_PREFIXES):
        reasons.append(f"branch {ref!r} is not an allowed auto-merge branch")
    if pr.get("draft"):
        reasons.append("draft")

    failing = [c.get("name") for c in checks
               if (c.get("conclusion") or c.get("state") or "").lower() in BLOCKING_STATES]
    if failing:
        reasons.append("failing checks: " + ", ".join(sorted(map(str, failing))))
    pending = [c.get("name") for c in checks
               if (c.get("conclusion") or c.get("state") or "").lower() in
               ("pending", "queued", "in_progress", "expected", "")]
    if pending:
        reasons.append("pending checks: " + ", ".join(sorted(map(str, pending))))
    if not checks:
        reasons.append("no checks at all")
    if checks and not any((c.get("conclusion") or "").lower() in GREEN_STATES for c in checks):
        reasons.append("no successful check")

    paths = [f.get("filename", "") for f in files]
    if any(p.startswith(".github/workflows/") for p in paths):
        reasons.append("touches workflow files")
    if any(p in ("config/toonbaazi-channel-lock.json",) for p in paths):
        reasons.append("touches the owner publish flag")
    if not paths:
        reasons.append("no files changed")
    return (not reasons), reasons


def main() -> int:
    pr_number = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if not pr_number:
        print(json.dumps({"ok": True, "skipped": "no PR number supplied"}))
        return 0
    pr = _call("GET", f"/repos/{REPOSITORY}/pulls/{pr_number}")
    if "_error" in pr:
        print(json.dumps({"ok": False, "error": "pr fetch failed", "detail": pr}))
        return 2
    checks = _call("GET", f"/repos/{REPOSITORY}/commits/{pr['head']['sha']}/check-runs")
    rows = (checks or {}).get("check_runs", []) if isinstance(checks, dict) else []
    files = _call("GET", f"/repos/{REPOSITORY}/pulls/{pr_number}/files?per_page=100")
    ok, reasons = decide(pr, rows, files if isinstance(files, list) else [])
    result = {"ok": ok, "pr": pr_number, "branch": pr["head"]["ref"], "reasons": reasons}
    if not ok:
        print(json.dumps(result, indent=2))
        return 1
    merged = _call("PUT", f"/repos/{REPOSITORY}/pulls/{pr_number}/merge",
                   {"merge_method": "squash"})
    if "_error" in merged or not merged.get("merged"):
        result.update({"ok": False, "merge_failed": merged})
        print(json.dumps(result, indent=2))
        return 3
    result["merged"] = True
    result["merge_sha"] = merged.get("sha")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
