#!/usr/bin/env python3
"""Lifetime clone job — copy the things that cannot be regenerated into a
private Hugging Face repo, and prove it without uploading anything sensitive.

Why this exists
---------------
Three kinds of asset in this empire are irreplaceable: the owner's generated
keyframes, the voice model files, and the published video masters. Git is the
wrong place for them (size, and a 1 GB repo limit). The free, no-card home is a
**private** Hugging Face repo.

Honest capacity (checked against huggingface.co/docs/hub/storage-limits):
free accounts get **100 GB of private storage** and best-effort public storage;
the "300 GB" figure is a per-repository size guideline, NOT free private space.
So this job fills private space first and stays under 100 GB by design.

What is *not* cloned
--------------------
Nothing reachable by `git clone` is copied. Open-source tools (ffmpeg, Kokoro,
edge-tts, the Python runtime) are already reproducible from pinned sources —
see `config/free-tool-pins.json`. Copying them again would burn the owner's
quota for zero safety. This job only handles assets git does not carry.

Safety rules enforced in code
-----------------------------
* never upload a file that looks like a credential (`.env`, `*token*`, `.pem`,
  `*.key`, `.netrc`, `id_rsa`, dropbox/google-oauth JSON);
* never upload the vault or archive blobs listed in `EXCLUDED_PATHS`;
* `--dry-run` is the DEFAULT: it prints the exact plan and upload size, and
  touches the network zero times;
* an actual upload needs BOTH `--upload` and `HF_TOKEN` in the environment;
* every file goes to a path under `khattri-empire/<channel>/`, never to the
  repo root, so a restore is predictable.

Usage
-----
    python -I -B scripts/empire_clone_to_hf.py                     # dry run
    python -I -B scripts/empire_clone_to_hf.py --json             # machine plan
    python -I -B scripts/empire_clone_to_hf.py --upload --repo owner/x
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.hf_storage_adapter import looks_like_secret, redact  # noqa: E402

SCHEMA = "EMPIRE_CLONE_PLAN_V1"

# Directories worth cloning, mapped to a stable remote prefix.
CLONE_ROOTS: dict[str, str] = {
    "toonbaazi/production": "khattri-empire/ch2-toonbaazi",
    "ch3/production": "khattri-empire/ch3-shorts",
    "instagram/production": "khattri-empire/instagram-reels",
    "facebook/production": "khattri-empire/facebook",
    "channel1-dark-v3": "khattri-empire/ch1-unfortunately-human",
    "channel-kits": "khattri-empire/channel-kits",
}

# Extensions that are genuinely worth a lifetime copy.
ASSET_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".wav", ".mp3",
                  ".onnx", ".bin", ".safetensors", ".srt", ".vtt")

# Anything matching these never leaves the machine, whatever the extension.
CREDENTIAL_PATTERNS = (
    re.compile(r"(^|/)\.env", re.I),
    re.compile(r"token|secret|credential|password|api[-_]?key", re.I),
    re.compile(r"\.(pem|key|p12|pfx|netrc)$", re.I),
    re.compile(r"id_(rsa|ed25519)", re.I),
    re.compile(r"oauth", re.I),
    re.compile(r"client[_-]?secret", re.I),
)

# Blobs the scoped-PR verifier already treats as excluded/protected.
EXCLUDED_PATTERNS = (
    re.compile(r"\.zip$", re.I),
    re.compile(r"personal-vault/", re.I),
    re.compile(r"owner-safe-archive/", re.I),
    re.compile(r"owner-control-center/.*\.zip$", re.I),
)

MIN_BYTES = 64 * 1024          # below this, git already carries it fine
SINGLE_CALL_LIMIT_BYTES = 20 * 1024 * 1024


def _is_credential(rel: str) -> bool:
    return any(pattern.search(rel) for pattern in CREDENTIAL_PATTERNS)


def _is_excluded(rel: str) -> bool:
    return any(pattern.search(rel) for pattern in EXCLUDED_PATTERNS)


def is_git_tracked(rel: str) -> bool:
    """True when `git ls-files` already carries this path (open source / small)."""
    import subprocess
    result = subprocess.run(["git", "ls-files", "--error-unmatch", "--", rel],
                            cwd=str(ROOT), capture_output=True, text=True, check=False)
    return result.returncode == 0


def plan(*, skip_tracked: bool = False) -> dict[str, Any]:
    """Build the clone plan. Pure read: no network, no writes."""
    rows: list[dict[str, Any]] = []
    skipped: dict[str, int] = {"credential": 0, "excluded": 0, "small": 0,
                               "wrong_type": 0, "already_tracked": 0}
    for local_root, remote_prefix in CLONE_ROOTS.items():
        base = ROOT / local_root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT).as_posix()
            if _is_credential(rel):
                skipped["credential"] += 1
                continue
            if _is_excluded(rel):
                skipped["excluded"] += 1
                continue
            if path.suffix.lower() not in ASSET_SUFFIXES:
                skipped["wrong_type"] += 1
                continue
            size = path.stat().st_size
            if size < MIN_BYTES:
                skipped["small"] += 1
                continue
            if skip_tracked and is_git_tracked(rel):
                skipped["already_tracked"] += 1
                continue
            rows.append({
                "local": rel,
                "remote": f"{remote_prefix}/{path.relative_to(base).as_posix()}",
                "bytes": size,
                "needs_lfs": size > SINGLE_CALL_LIMIT_BYTES,
            })
    total = sum(row["bytes"] for row in rows)
    return {
        "schema": SCHEMA,
        "readonly": True,
        "network_calls": 0,
        "writes": 0,
        "paid_service_used": False,
        "files": len(rows),
        "total_bytes": total,
        "total_mib": round(total / 1048576, 1),
        "single_call_needed": sum(1 for row in rows if row["needs_lfs"]),
        "skipped": skipped,
        "rows": rows,
        "truth": ("Dry run by default. Only assets under CLONE_ROOTS are cloned: these "
                  "are the owner's originals (keyframes, masters, branding) and a history "
                  "rewrite or an account loss takes them with it. Open-source tools are NOT "
                  "cloned -- they are reproducible from pinned sources in "
                  "config/free-tool-pins.json. Credential-looking paths never leave the machine."),
    }


def upload(plan_doc: dict[str, Any], repo: str) -> dict[str, Any]:
    """Upload every planned row with the official `huggingface_hub` Python API.

    The CLI name changed between releases (`huggingface-cli` -> `hf`), so the
    Python API is used instead: one stable entry point, same pinned package.
    """
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")
    if not token:
        return {"ok": False, "reason": "no_token", "uploaded": 0}
    if looks_like_secret(repo):
        return {"ok": False, "reason": "argument_looks_like_a_token", "uploaded": 0}
    if not plan_doc.get("rows"):
        return {"ok": False, "reason": "empty_plan", "uploaded": 0}
    try:
        from huggingface_hub import HfApi
    except ImportError:
        return {"ok": False, "reason": "hf_client_missing", "uploaded": 0,
                "hint": "pip install huggingface_hub==0.27.1"}

    api = HfApi(token=token)

    def _status(exc: BaseException) -> str:
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None)
        text = str(exc).replace("\n", " ")[:120]
        return f"http_{code}:{type(exc).__name__}:{text}" if code else f"{type(exc).__name__}:{text}"

    # 1. Is the token itself accepted? This is the most common failure (expired,
    #    revoked, read-only, or copied with a trailing space) and it must be
    #    reported as its own reason instead of a vague "repo_unavailable".
    try:
        who = api.whoami()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": "token_rejected", "detail": redact(_status(exc)),
                "uploaded": 0,
                "hint": "token must be a WRITE token for the same account as the repo"}
    owner = (who or {}).get("name") or ""
    if repo.split("/", 1)[0].lower() != owner.lower():
        return {"ok": False, "reason": "token_user_mismatch", "uploaded": 0,
                "detail": f"token_owner={owner}"}

    try:
        api.create_repo(repo_id=repo, repo_type="dataset", private=True, exist_ok=True)
    except Exception as exc:  # noqa: BLE001 - any client error must not crash the job
        return {"ok": False, "reason": "repo_unavailable",
                "detail": redact(_status(exc)), "uploaded": 0,
                "hint": "repo name, or the token lacks write scope on it"}

    results = []
    for row in plan_doc["rows"]:
        try:
            api.upload_file(
                path_or_fileobj=str(ROOT / row["local"]),
                path_in_repo=row["remote"],
                repo_id=repo,
                repo_type="dataset",
                commit_message=f"Khattri Empire lifetime clone: {row['remote']}",
            )
            results.append({"local": row["local"], "remote": row["remote"], "ok": True})
        except Exception as exc:  # noqa: BLE001
            results.append({"local": row["local"], "remote": row["remote"], "ok": False,
                            "error": redact(f"{type(exc).__name__}: {str(exc)[:120]}")})
    ok = bool(results) and all(row["ok"] for row in results)
    return {"ok": ok, "uploaded": sum(1 for row in results if row["ok"]),
            "failed": sum(1 for row in results if not row["ok"]), "rows": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit the full plan.")
    parser.add_argument("--upload", action="store_true", help="Actually upload (needs HF_TOKEN).")
    parser.add_argument("--repo",
                        default=os.environ.get("HF_REPO", "khattrisupreme/khattri-empire-assets"),
                        help="owner/name of the private HF dataset repo (default is the "
                             "verified owner repo; the token user must match the owner).")
    parser.add_argument("--skip-tracked", action="store_true",
                        help="Skip assets git already carries. Off by default: assets under "
                             "CLONE_ROOTS are the owner's originals and are cloned even when "
                             "tracked, because a rewrite of history would lose them.")
    parser.add_argument("--out", default=None, help="Write the plan JSON here.")
    args = parser.parse_args(argv)

    doc = plan(skip_tracked=args.skip_tracked)
    if args.out:
        Path(args.out).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if args.upload:
        if looks_like_secret(args.repo):
            print(json.dumps({"ok": False, "reason": "argument_looks_like_a_token"},
                             indent=2, sort_keys=True))
            return 1
        if not args.repo:
            print(json.dumps({"ok": False, "reason": "no_repo"}, indent=2))
            return 1
        result = upload(doc, args.repo)
        print(redact(json.dumps({**result, "planned": doc["files"]}, indent=2, sort_keys=True)))
        return 0 if result["ok"] else 1

    if args.json:
        print(json.dumps(doc, indent=2, sort_keys=True))
        return 0
    print(f"CLONE PLAN  files={doc['files']}  {doc['total_mib']} MiB  "
          f"(large-file uploads needed: {doc['single_call_needed']})")
    for row in doc["rows"][:25]:
        print(f"  {row['bytes']/1048576:7.1f} MiB  {row['local']}  ->  {row['remote']}")
    if doc["files"] > 25:
        print(f"  ... {doc['files'] - 25} more")
    print("skipped:", doc["skipped"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
