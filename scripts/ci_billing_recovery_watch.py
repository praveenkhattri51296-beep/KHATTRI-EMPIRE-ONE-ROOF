#!/usr/bin/env python3
"""Read-only observation of historical billing-blocked pull_request CI for PR184.

Uses the already-authenticated GitHub CLI for metadata only. Automatic hosted
reruns are held: a billing failure is not authority to spend or retry CI.
Never changes repository settings, retries jobs or activates another branch.
Legacy state helpers remain available, but observation does not write state.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPOSITORY = "praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF"
PR_NUMBER = 184
BRANCH = "arena/b9a0cf4e-youtube-uploader"
WORKFLOW = "Creator Control Plane"
BILLING_HINTS = (
    "recent account payments have failed",
    "spending limit needs to be increased",
)
BACKOFF_SECONDS = 6 * 60 * 60
POLL_SECONDS = 30 * 60
STATE_PATH = Path(os.environ.get("CI_RECOVERY_STATE", "/tmp/youtube-uploader-ci-recovery.json"))


def gh_json(*args: str):
    result = subprocess.run(["gh", *args], check=True, text=True, capture_output=True,
                            stdin=subprocess.DEVNULL, timeout=15)
    return json.loads(result.stdout)


def billing_blocked(annotations) -> bool:
    for annotation in annotations:
        text = (annotation.get("message") or "").lower()
        if all(hint in text for hint in BILLING_HINTS):
            return True
    return False


def load_state() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def save_state(state: dict) -> None:
    parent = STATE_PATH.parent
    parent.mkdir(parents=True, exist_ok=True)
    if parent.is_symlink() or STATE_PATH.is_symlink():
        raise OSError("CI recovery state path must not be a symlink")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{STATE_PATH.name}.", suffix=".tmp", dir=parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(state, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck before atomic replace; replace never follows a target symlink.
        if STATE_PATH.is_symlink():
            raise OSError("CI recovery state path became a symlink")
        os.replace(temporary, STATE_PATH)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def retry_candidate() -> tuple[str, int] | None:
    pr = gh_json("api", f"repos/{REPOSITORY}/pulls/{PR_NUMBER}")
    head = pr["head"]["sha"]
    runs = gh_json(
        "run", "list", "--repo", REPOSITORY, "--branch", BRANCH,
        "--workflow", WORKFLOW, "--limit", "30",
        "--json", "databaseId,headSha,event,status,conclusion,createdAt",
    )
    # Inspect only the newest failed PR run for the current exact head.
    candidates = [r for r in runs if r.get("headSha") == head and r.get("event") == "pull_request"]
    candidates.sort(key=lambda r: r.get("createdAt", ""), reverse=True)
    for run in candidates:
        if run.get("status") != "completed" or run.get("conclusion") != "failure":
            continue
        jobs = gh_json("api", f"repos/{REPOSITORY}/actions/runs/{run['databaseId']}/jobs")
        for job in jobs.get("jobs", []):
            if job.get("conclusion") != "failure" or job.get("name") not in {"scoped-pr", "scoped-final"}:
                continue
            check_id = (job.get("check_run_url") or "").rstrip("/").split("/")[-1]
            if not check_id.isdigit():
                continue
            annotations = gh_json("api", f"repos/{REPOSITORY}/check-runs/{check_id}/annotations")
            if billing_blocked(annotations):
                return head, int(run["databaseId"])
        # If latest failed run is not billing-blocked, do not retry an older one.
        return None
    return None


def run_once(now: float | None = None) -> bool:
    """Observe an eligible historical failure; never trigger or authorize a retry."""
    del now  # Retained for caller compatibility; no retry/backoff state is needed.
    candidate = retry_candidate()
    if candidate is None:
        print("No current-head billing-only PR failure; no action.", flush=True)
        return False
    print("Billing-only failure observed; automatic hosted reruns are held. No action.", flush=True)
    return False


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        run_once()
        return 0
    print(f"Read-only observation of historical PR {PR_NUMBER}; 30m checks, automatic reruns held.", flush=True)
    while True:
        try:
            run_once()
        except Exception as exc:  # keep monitor alive through transient API/network errors
            print(f"Monitor check failed ({type(exc).__name__}); will retry at next interval.", flush=True)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
