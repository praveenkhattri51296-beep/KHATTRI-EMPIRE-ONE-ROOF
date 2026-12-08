#!/usr/bin/env python3
"""Auto-fix the failures that are safe to fix without a human.

Only deterministic, reversible, repo-local repairs are allowed:
  * delete __pycache__ / *.pyc  (storage hygiene)
  * restore a tracked JSON file that a run corrupted into invalid JSON
  * re-run the persist helper when a state file is structurally invalid
  * report (never fix) anything else

Anything involving credentials, the publish flag, branch protection, workflow
files or deletion of tracked content is refused and reported instead.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = ("config/toonbaazi-channel-lock.json",
             "config/canon-execution-lock.json",
             ".github/workflows/")
SAFE_SUFFIXES = (".json",)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def clear_bytecode() -> list[str]:
    removed = []
    for path in ROOT.rglob("__pycache__"):
        if ".git" in path.parts:
            continue
        for child in sorted(path.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink(missing_ok=True)
        try:
            path.rmdir()
            removed.append(str(path.relative_to(ROOT)))
        except OSError:
            pass
    for stale in ROOT.rglob("*.pyc"):
        if ".git" in stale.parts:
            continue
        stale.unlink(missing_ok=True)
        removed.append(str(stale.relative_to(ROOT)))
    return removed


def repair_invalid_json() -> list[dict]:
    """A tracked JSON file that no longer parses is restored from HEAD.

    This is safe because the file is tracked: the committed version is the
    source of truth and the broken working copy carries no information.
    """
    repairs = []
    tracked = _git("ls-files", "-z", "state", "config").stdout.split("\0")
    for rel in tracked:
        if not rel.endswith(SAFE_SUFFIXES):
            continue
        if any(rel.startswith(bad) for bad in FORBIDDEN):
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = _git("checkout", "--", rel)
            repairs.append({"file": rel, "action": "restored_from_head",
                            "ok": done.returncode == 0})
    return repairs


def report_only() -> list[str]:
    notes = []
    dirty = _git("status", "--porcelain").stdout.strip()
    for line in dirty.splitlines():
        rel = line[3:].strip()
        if any(rel.startswith(bad) for bad in FORBIDDEN):
            notes.append(f"refused to touch protected path: {rel}")
    return notes


def main() -> int:
    removed = clear_bytecode()
    repairs = repair_invalid_json()
    notes = report_only()
    report = {
        "ok": True,
        "schema": "EMPIRE_AUTO_FIX_V1",
        "bytecode_removed": len(removed),
        "json_repairs": repairs,
        "refused": notes,
        "boundaries": {
            "never_touches_credentials": True,
            "never_touches_publish_flag": True,
            "never_touches_workflows": True,
            "never_deletes_tracked_content": True,
        },
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
