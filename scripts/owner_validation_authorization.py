#!/usr/bin/env python3
"""Verify the owner's detached PR authorization and bind it to a checkout.

The owner delegated this authorization to the agent; it is not a claim that a
separate human reviewed the code or that protected/history checks have passed.
GitHub is consulted before the CI marker is issued and again by every guarded
entry point. The marker is not a signature; it carries the expected context and
head, while the live owner comment and exact checkout provide the binding.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER = "praveenkhattri51296-beep"
REPOSITORY = OWNER + "/KHATTRI-EMPIRE-ONE-ROOF"
# The repository was renamed from youtube-uploader after this owner comment was
# written. Live API identity above is the current name; the pinned historical
# document below must keep the name it was hashed under, otherwise the record
# and its sha256 could not both be verified.
HISTORICAL_REPOSITORY = OWNER + "/youtube-uploader"
PR_NUMBER = 64
BRANCH = "arena/7ddb0b1d-youtube-uploader"
INITIAL_HEAD = "fe2f4b5cc8e18ba29e88efd6bd501f6e2316595b"
COMMENT_ID = 6879441618
COMMENT_BODY_SHA256 = "61ba75d7a080cd7937649e7dcaf7f2e14d673bf89f3fe6436d0e7ee869db3dad"
MARKER = "OWNER_DELEGATED_VALIDATION_V1"
EXPECTED_DOCUMENT = {
    "schema": MARKER,
    "owner": OWNER,
    "owner_attested_as_trusted_reviewer": True,
    "repository": HISTORICAL_REPOSITORY,
    "pull_request": PR_NUMBER,
    "branch": BRANCH,
    "authorized_initial_head": INITIAL_HEAD,
    "authorized_subsequent_pr_heads_until_69_checks_pass": True,
    "checkout": True,
    "protected_read_and_extract": True,
    "required_scanner_and_history": True,
    "publish_private_contents": False,
    "independent_third_party_review_claimed": False,
}
SHA = re.compile(r"^[0-9a-f]{40}$")
MAX_RESPONSE_BYTES = 1_000_000


class AuthorizationError(ValueError):
    """Authorization is absent, stale, ambiguous, or unavailable."""


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AuthorizationError("ambiguous response")
        result[key] = value
    return result


def _reject_constant(_value):
    raise AuthorizationError("invalid JSON")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


def github_json(path: str, token: str) -> dict:
    """GET a bounded GitHub API response, without following redirects or logging it."""
    if (not path.startswith("/repos/" + REPOSITORY + "/")
            or not isinstance(token, str) or not token or any(c in token for c in "\r\n")):
        raise AuthorizationError("invalid request")
    request = urllib.request.Request(
        "https://api.github.com" + path,
        headers={"Accept": "application/vnd.github+json", "Authorization": "Bearer " + token,
                 "User-Agent": "owner-delegated-validation", "X-GitHub-Api-Version": "2022-11-28"},
        method="GET",
    )
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=15) as response:
            if response.status != 200 or response.geturl() != request.full_url:
                raise AuthorizationError("unexpected response")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AuthorizationError("response too large")
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                           parse_constant=_reject_constant)
        if type(value) is not dict:
            raise AuthorizationError("invalid response")
        return value
    except (OSError, ValueError, UnicodeError, urllib.error.URLError) as exc:
        raise AuthorizationError("GitHub authorization unavailable") from exc


def _pr_matches(value: dict, head: str) -> bool:
    try:
        return (type(value) is dict and type(value.get("number")) is int
                and value["number"] == PR_NUMBER and value.get("state") == "open"
                and value["head"]["sha"] == head and value["head"]["ref"] == BRANCH
                and value["head"]["repo"]["full_name"] == REPOSITORY
                and value["base"]["ref"] == "main"
                and value["base"]["repo"]["full_name"] == REPOSITORY)
    except (KeyError, TypeError):
        return False


def _comment_matches(comment: dict) -> bool:
    try:
        if (type(comment) is not dict or type(comment.get("id")) is not int
                or comment["id"] != COMMENT_ID or comment["user"]["login"] != OWNER
                or comment["issue_url"] != f"https://api.github.com/repos/{REPOSITORY}/issues/{PR_NUMBER}"):
            return False
        body = comment["body"]
        if (type(body) is not str or len(body) > 10_000
                or hashlib.sha256(body.encode("utf-8")).hexdigest() != COMMENT_BODY_SHA256):
            return False
        pieces = body.split("\n" + MARKER + "\n")
        if len(pieces) != 2:
            return False
        document = json.loads(pieces[1], object_pairs_hook=_unique, parse_constant=_reject_constant)
        # Bool and int compare equal in Python; require exact JSON types too.
        return (type(document) is dict and document == EXPECTED_DOCUMENT
                and all(type(document[key]) is type(value) for key, value in EXPECTED_DOCUMENT.items()))
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def verify_live_pr(head: str, token: str, fetch=github_json) -> None:
    """Verify the owner-authored detached authorization and two live PR snapshots."""
    if type(head) is not str or SHA.fullmatch(head) is None:
        raise AuthorizationError("invalid head")
    pr_path = f"/repos/{REPOSITORY}/pulls/{PR_NUMBER}"
    comment_path = f"/repos/{REPOSITORY}/issues/comments/{COMMENT_ID}"
    first = fetch(pr_path, token)
    comment = fetch(comment_path, token)
    second = fetch(pr_path, token)
    if not (_pr_matches(first, head) and _comment_matches(comment) and _pr_matches(second, head)):
        raise AuthorizationError("owner authorization or live head does not match")


def verify_live_main(head: str, token: str, fetch=github_json) -> None:
    """Check live main metadata only; this is not protected-read authority."""
    if type(head) is not str or SHA.fullmatch(head) is None:
        raise AuthorizationError("invalid head")
    path = f"/repos/{REPOSITORY}/git/ref/heads/main"
    first, second = fetch(path, token), fetch(path, token)
    try:
        ok = all(x["ref"] == "refs/heads/main" and x["object"]["type"] == "commit"
                 and x["object"]["sha"] == head for x in (first, second))
    except (KeyError, TypeError):
        ok = False
    if not ok:
        raise AuthorizationError("live main head does not match")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
           "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
           "GIT_OPTIONAL_LOCKS": "0", "GIT_ALLOW_PROTOCOL": ""}
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                           "-c", "core.hooksPath=/dev/null", *args], cwd=root, env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=20, check=False)


def verify_checkout(root: Path, head: str, *, pr_scope: bool, require_clean: bool) -> bool:
    """Verify the supplied exact head and the local checkout without disclosing paths."""
    if type(head) is not str or SHA.fullmatch(head) is None:
        return False
    try:
        first = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if first.returncode or first.stdout != head.encode("ascii") + b"\n":
            return False
        if pr_scope and _git(root, "merge-base", "--is-ancestor", INITIAL_HEAD, head).returncode:
            return False
        if _git(root, "diff-index", "--cached", "--quiet", "--no-renames", "--no-ext-diff",
                "--no-textconv", "HEAD", "--").returncode:
            return False
        if require_clean:
            status = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal")
            if status.returncode or status.stdout:
                return False
        else:
            # Builders may update reports, state and the generated workboard,
            # but not code, tests, the workflow or other configuration.
            programs = ("scripts", "tests", "autopilot", ".github", "config", "main.py")
            diff = _git(root, "diff", "--quiet", "--no-renames", "--no-ext-diff", "--no-textconv",
                        "HEAD", "--", *programs, ":(exclude)config/ultimate-master-workboard.json")
            if diff.returncode:
                return False
            untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
            if untracked.returncode:
                return False
            for path in untracked.stdout.split(b"\0"):
                if not path:
                    continue
                if (any(path == os.fsencode(p) or path.startswith(os.fsencode(p) + b"/") for p in programs)
                        or path.lower().endswith((b".py", b".pyc", b".pyo", b".pth", b".sh", b".so"))):
                    return False
        last = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
        return last.returncode == 0 and last.stdout == first.stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def stop_requested(root: Path) -> bool:
    return (os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in ("1", "true", "yes", "stop")
            or os.path.lexists(root / "STOP"))


def runtime_authorized(root: Path, *, require_clean: bool = False) -> bool:
    """Recheck the live authority; environment variables alone grant nothing."""
    if stop_requested(root):
        return False
    context = os.environ.get("OWNER_VALIDATION_CONTEXT", "")
    head = os.environ.get("OWNER_VALIDATION_HEAD", "")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if os.environ.get("OWNER_VALIDATION_REPOSITORY") != REPOSITORY or not token:
        return False
    if context == "owner-delegated-pr" and os.environ.get("OWNER_VALIDATION_PR") == str(PR_NUMBER):
        pr_scope = True
    else:
        # A live main ref is not, by itself, owner permission to read the
        # protected material and history in the legacy full audit. PR #64's
        # delegation does not extend to main or later PRs.
        return False
    try:
        if not verify_checkout(root, head, pr_scope=pr_scope, require_clean=require_clean):
            return False
        verify_live_pr(head, token)
        # Detect a stop request or input change while the live lookup was in flight.
        return not stop_requested(root) and verify_checkout(root, head, pr_scope=pr_scope, require_clean=require_clean)
    except (AuthorizationError, OSError, ValueError, TypeError, subprocess.SubprocessError):
        return False


def _verify_pr_event(head: str) -> None:
    """Check the runner-provided event before trusting its requested head."""
    try:
        event_path = Path(os.environ["GITHUB_EVENT_PATH"])
        if event_path.is_symlink() or not event_path.is_file() or event_path.stat().st_size > MAX_RESPONSE_BYTES:
            raise AuthorizationError("unsafe event")
        event = json.loads(event_path.read_text(encoding="utf-8"), object_pairs_hook=_unique,
                           parse_constant=_reject_constant)
        if (type(event) is not dict or event.get("number") != PR_NUMBER
                or type(event.get("number")) is not int
                or event["repository"]["full_name"] != REPOSITORY
                or not _pr_matches(event["pull_request"], head)):
            raise AuthorizationError("event mismatch")
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise AuthorizationError("event unavailable") from exc


def bootstrap(root: Path, head: str, event: str, token: str) -> dict[str, str]:
    if stop_requested(root):
        raise AuthorizationError("control plane stopped")
    if event in ("pull_request", "local-pr"):
        if event == "pull_request":
            _verify_pr_event(head)
        verify_live_pr(head, token)
        context, pr_scope = "owner-delegated-pr", True
    elif event in ("push", "schedule", "workflow_dispatch"):
        raise AuthorizationError("main full audit requires separate owner authorization")
    else:
        raise AuthorizationError("unsupported event")
    if os.environ.get("GITHUB_REPOSITORY", REPOSITORY) != REPOSITORY:
        raise AuthorizationError("repository mismatch")
    if stop_requested(root) or not verify_checkout(root, head, pr_scope=pr_scope, require_clean=True):
        raise AuthorizationError("checkout stopped, mismatched or dirty")
    return {"OWNER_VALIDATION_CONTEXT": context, "OWNER_VALIDATION_HEAD": head,
            "OWNER_VALIDATION_REPOSITORY": REPOSITORY,
            "OWNER_VALIDATION_PR": str(PR_NUMBER) if pr_scope else ""}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--head", required=True)
    parser.add_argument("--event", required=True)
    args = parser.parse_args()
    try:
        marker = bootstrap(ROOT, args.head, args.event,
                           os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "")
    except (AuthorizationError, OSError, ValueError, TypeError):
        print("Owner validation authorization or exact checkout is unavailable.", file=sys.stderr)
        return 1
    # Only fixed identifiers and the externally verified commit are emitted.
    for key, value in marker.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
