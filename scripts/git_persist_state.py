#!/usr/bin/env python3
"""Conflict-safe cross-run state persistence with JSON union merging.

Replaces naive `git pull --rebase ... || true && git push HEAD:<branch>` loops
that silently lose commits when concurrent workflows modify shared state files
(such as `state/telegram-event-dedup.json` or `state/telegram-render-dedup.json`).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _run(cmd: list[str], *, cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, check=check)


def _merge_json(rel_path: str, remote_raw: bytes | None, local_raw: bytes) -> bytes:
    if not remote_raw:
        return local_raw
    try:
        remote_doc = json.loads(remote_raw.decode("utf-8"))
        local_doc = json.loads(local_raw.decode("utf-8"))
    except Exception:
        return local_raw
    if not isinstance(remote_doc, dict) or not isinstance(local_doc, dict):
        return local_raw

    name = Path(rel_path).name

    if name == "telegram-event-dedup.json":
        merged_recent: dict[str, Any] = {}
        for src in (remote_doc.get("recent") or {}, local_doc.get("recent") or {}):
            if not isinstance(src, dict):
                continue
            for k, v in src.items():
                if not isinstance(v, dict):
                    continue
                prev = merged_recent.get(k)
                if not prev or float(v.get("ts") or 0) >= float(prev.get("ts") or 0):
                    merged_recent[k] = v
        # Keep most recent 200 entries
        if len(merged_recent) > 200:
            items = sorted(merged_recent.items(), key=lambda kv: float((kv[1] or {}).get("ts") or 0))
            merged_recent = dict(items[-200:])
        out = {"version": int(local_doc.get("version") or remote_doc.get("version") or 1), "recent": merged_recent}
        return (json.dumps(out, indent=2, sort_keys=True) + "\n").encode("utf-8")

    if name == "telegram-render-dedup.json":
        def _dedup_list(rows_a: Any, rows_b: Any, key_fields: tuple[str, ...], limit: int) -> list[dict[str, Any]]:
            seen: set[tuple[Any, ...]] = set()
            merged: list[dict[str, Any]] = []
            for row in list(rows_a or []) + list(rows_b or []):
                if not isinstance(row, dict):
                    continue
                sig = tuple(row.get(f) for f in key_fields)
                if sig in seen:
                    continue
                seen.add(sig)
                merged.append(row)
            return merged[-limit:]

        sent = _dedup_list(
            remote_doc.get("sent_renders"),
            local_doc.get("sent_renders"),
            ("channel", "script_id", "video_sha256", "recorded_at_utc"),
            200,
        )
        blocked = _dedup_list(
            remote_doc.get("blocked_attempts"),
            local_doc.get("blocked_attempts"),
            ("channel", "script_id", "video_sha256", "blocked_at_utc", "reason"),
            50,
        )
        rejected = sorted(
            {str(x) for x in (remote_doc.get("rejected_video_sha256s") or [])}
            | {str(x) for x in (local_doc.get("rejected_video_sha256s") or [])}
        )
        out = {
            "version": int(local_doc.get("version") or remote_doc.get("version") or 1),
            "sent_renders": sent,
            "blocked_attempts": blocked,
            "rejected_video_sha256s": rejected,
        }
        return (json.dumps(out, indent=2, sort_keys=True) + "\n").encode("utf-8")

    if name == "ch3-topic-rotation.json":
        urls = list(dict.fromkeys([str(u) for u in (remote_doc.get("used_urls") or [])] + [str(u) for u in (local_doc.get("used_urls") or [])]))
        out = dict(remote_doc)
        out.update(local_doc)
        out["used_urls"] = urls
        out["edition_index"] = max(int(remote_doc.get("edition_index") or 0), int(local_doc.get("edition_index") or 0))
        return (json.dumps(out, indent=2) + "\n").encode("utf-8")

    if name == "instagram-topic-rotation.json":
        topics = list(dict.fromkeys([str(t) for t in (remote_doc.get("used_topic_ids") or [])] + [str(t) for t in (local_doc.get("used_topic_ids") or [])]))
        out = dict(remote_doc)
        out.update(local_doc)
        out["used_topic_ids"] = topics
        out["edition_index"] = max(int(remote_doc.get("edition_index") or 0), int(local_doc.get("edition_index") or 0))
        return (json.dumps(out, indent=2) + "\n").encode("utf-8")

    if name == "voice-theme-heal-log.json":
        events: dict[str, dict[str, Any]] = {}
        for row in list(remote_doc.get("events") or []) + list(local_doc.get("events") or []):
            if not isinstance(row, dict):
                continue
            key = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            events[key] = row
        merged_events = sorted(
            events.values(), key=lambda row: str(row.get("at_utc") or "")
        )[-1000:]
        out = {
            "schema": str(local_doc.get("schema") or remote_doc.get("schema") or "OWNER_VOICE_THEME_HEAL_LOG_V1"),
            "events": merged_events,
        }
        return (json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")

    if name == "premium-audit.json":
        # Concurrent produce runs (CH1/CH3/IG) each record gate entries; the
        # audit is an append-only history, so union both sides by channel +
        # graded_at_utc instead of letting the last writer erase the others.
        seen: set[tuple[str, str]] = set()
        merged_entries: list[dict[str, Any]] = []
        for row in list(remote_doc.get("entries") or []) + list(local_doc.get("entries") or []):
            if not isinstance(row, dict):
                continue
            key = (str(row.get("channel") or ""), str(row.get("graded_at_utc") or row.get("recorded_at_utc") or ""))
            if key in seen:
                continue
            seen.add(key)
            merged_entries.append(row)
        merged_entries.sort(key=lambda r: str(r.get("graded_at_utc") or r.get("recorded_at_utc") or ""))
        if len(merged_entries) > 200:
            del merged_entries[:-200]
        out: dict[str, Any] = {"version": int(local_doc.get("version") or remote_doc.get("version") or 1), "entries": merged_entries}
        stamp = max(str(local_doc.get("updated_at_utc") or ""), str(remote_doc.get("updated_at_utc") or ""))
        if stamp:
            out["updated_at_utc"] = stamp
        return (json.dumps(out, indent=1, ensure_ascii=False) + "\n").encode("utf-8")

    if name == "ch1-publish-quota.json":
        if remote_doc.get("date") == local_doc.get("date"):
            out = dict(local_doc)
            out["uploads_today"] = max(int(remote_doc.get("uploads_today") or 0), int(local_doc.get("uploads_today") or 0))
            return (json.dumps(out, indent=2) + "\n").encode("utf-8")

    return local_raw


def persist_state(
    *,
    cwd: Path,
    branch: str,
    message: str,
    files: list[str],
    remote: str = "origin",
    discard_paths: list[str] | None = None,
    max_attempts: int = 5,
    sleep_seconds: float = 1.5,
) -> dict[str, Any]:
    existing = [f for f in files if (cwd / f).is_file()]
    if not existing:
        return {"ok": True, "committed": False, "reason": "no_state_files_exist"}

    status_proc = _run(["git", "status", "--porcelain", "--", *existing], cwd=cwd)
    if not status_proc.stdout.strip():
        return {"ok": True, "committed": False, "reason": "state_unchanged"}

    if discard_paths:
        for d in discard_paths:
            _run(["git", "checkout", "--", d], cwd=cwd, check=False)

    snapshots: dict[str, bytes] = {}
    for rel in existing:
        # Snapshot only changed or untracked files so untouched files stay cleanly at remote HEAD
        st = _run(["git", "status", "--porcelain", "--", rel], cwd=cwd)
        if st.stdout.strip():
            snapshots[rel] = (cwd / rel).read_bytes()

    if not snapshots:
        return {"ok": True, "committed": False, "reason": "state_unchanged"}

    _run(["git", "config", "user.name", "github-actions[bot]"], cwd=cwd, check=False)
    _run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], cwd=cwd, check=False)

    last_err = ""
    for attempt in range(1, max_attempts + 1):
        # Abort any stale rebase and reset cleanly onto latest remote branch
        _run(["git", "rebase", "--abort"], cwd=cwd, check=False)
        fetch_proc = _run(["git", "fetch", remote, branch], cwd=cwd, check=False)
        if fetch_proc.returncode == 0:
            _run(["git", "reset", "--hard", "FETCH_HEAD"], cwd=cwd, check=True)

        merged_paths: list[str] = []
        for rel, local_raw in snapshots.items():
            dest = cwd / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            remote_raw = dest.read_bytes() if dest.is_file() else None
            dest.write_bytes(_merge_json(rel, remote_raw, local_raw))
            merged_paths.append(rel)

        _run(["git", "add", "-f", "--", *merged_paths], cwd=cwd, check=True)
        diff_proc = _run(["git", "diff", "--cached", "--quiet"], cwd=cwd, check=False)
        if diff_proc.returncode == 0:
            return {"ok": True, "committed": False, "reason": "merged_equals_remote", "attempts": attempt}

        _run(["git", "commit", "-m", message], cwd=cwd, check=True)
        push_proc = _run(["git", "push", remote, f"HEAD:{branch}"], cwd=cwd, check=False)
        if push_proc.returncode == 0:
            return {
                "ok": True,
                "committed": True,
                "files": merged_paths,
                "attempts": attempt,
            }
        last_err = (push_proc.stderr or push_proc.stdout or "").strip()[:300]
        if attempt < max_attempts and sleep_seconds > 0:
            time.sleep(min(6.0, sleep_seconds * attempt))

    return {"ok": False, "committed": False, "reason": f"push_failed:{last_err}", "attempts": max_attempts}


def _resolve_remote_from_env() -> str:
    token = os.environ.get("GH_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if token and repo:
        return f"https://x-access-token:{token}@github.com/{repo}.git"
    return "origin"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Conflict-safe git state persistence with JSON merge")
    parser.add_argument("--branch", default=os.environ.get("GITHUB_REF_NAME", "main"))
    parser.add_argument("--message", required=True)
    parser.add_argument("--files", nargs="+", required=True)
    parser.add_argument("--discard", nargs="*", default=[])
    parser.add_argument("--remote", default="")
    args = parser.parse_args(argv)

    remote = args.remote.strip() or _resolve_remote_from_env()
    res = persist_state(
        cwd=Path.cwd(),
        branch=args.branch,
        message=args.message,
        files=args.files,
        remote=remote,
        discard_paths=args.discard,
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
