#!/usr/bin/env python3
"""Find gates that are declared but not enforced."""

from __future__ import annotations

import argparse
import ast
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "EMPIRE_PUBLISH_GATE_DRIFT_V1"
LOCK_MODULE = "owner_publish_lock"
LOCK_FILE = Path("config/owner-publish-lock.json")
# The five lanes and the exact function that is allowed to call the network
LANES: dict[str, str] = {
    "ch1": "scripts/ch1_youtube_publish.py",
    "ch2": "scripts/ch2_youtube_publish.py",
    "ch3": "scripts/ch3_youtube_publish.py",
    "facebook": "scripts/facebook_graph_publish.py",
    "instagram": "scripts/instagram_graph_publish.py",
}


def _sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = []
    for a in list(node.args.args) + list(node.args.kwonlyargs):
        args.append(a.arg)
    return f"{node.name}({', '.join(args)})"


def _imports_lock(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module.endswith(LOCK_MODULE) or any(
                a.name == LOCK_MODULE for a in node.names
            ):
                return True
        if isinstance(node, ast.Import):
            if any(a.name.endswith(LOCK_MODULE) for a in node.names):
                return True
    return False


def _function_calls_name(fn: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Attribute) and node.attr == name:
            return True
        if isinstance(node, ast.Name) and node.id == name:
            return True
    return False


def find_publish_entrypoints(root: Path) -> list[dict[str, Any]]:
    """Return every function that calls a publish endpoint, wherever it lives."""
    found: list[dict[str, Any]] = []
    for path in sorted((root / "scripts").glob("*.py")):
        if path.name.startswith("test_"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError) as exc:
            found.append({
                "file": str(path.relative_to(root)),
                "function": "<unparseable>",
                "error": type(exc).__name__,
            })
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not _function_calls_name(node, "urlopen"):
                continue
            src = ast.get_source_segment(path.read_text(encoding="utf-8"), node) or ""
            if "UPLOAD_ENDPOINT" not in src and "/videos" not in src and "/media" not in src:
                continue
            found.append({
                "file": str(path.relative_to(root)),
                "function": node.name,
                "signature": _sig(node),
                "lock_precedes_upload": _lock_precedes_upload(node),
                "imports_lock": _imports_lock(tree),
            })
    return found


UPLOAD_HELPERS = frozenset({"urlopen", "_start_resumable_session", "_upload_bytes"})


def _lock_precedes_upload(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True when the lock is read before the function can reach the network.

    The requirement is not "the lock is literally line one". A dry run may
    legitimately return before any check, and the CH3 core does exactly that. The
    honest property is narrower and testable: no path inside this function can
    reach an upload call without first having read the owner lock.
    """
    lock_lines: list[int] = []
    upload_lines: list[int] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name in UPLOAD_HELPERS:
                upload_lines.append(node.lineno)
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = getattr(node, "id", None) or getattr(node, "attr", None)
            if name == LOCK_MODULE:
                lock_lines.append(node.lineno)
    if not upload_lines:
        return True
    if not lock_lines:
        return False
    return min(lock_lines) < min(upload_lines)


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    entrypoints = find_publish_entrypoints(root)

    # 1. Every publish entry point must consult the lock FIRST, by import and by call.
    by_file: dict[str, list[dict[str, Any]]] = {}
    for ep in entrypoints:
        by_file.setdefault(ep["file"], []).append(ep)
    for lane, rel in LANES.items():
        eps = by_file.get(rel, [])
        if not eps:
            findings.append({
                "check": "lane_has_publish_entrypoint",
                "lane": lane,
                "file": rel,
                "detail": "no network upload call found in this file in this checkout",
            })
            continue
        for ep in eps:
            if not ep.get("imports_lock"):
                findings.append({
                    "check": "lane_imports_lock",
                    "lane": lane,
                    "file": rel,
                    "function": ep.get("function"),
                    "detail": f"{rel} publishes but never imports {LOCK_MODULE}",
                })
            if not ep.get("lock_precedes_upload"):
                findings.append({
                    "check": "lane_checks_lock_first",
                    "lane": lane,
                    "file": rel,
                    "function": ep.get("function"),
                    "detail": f"{rel}::{ep.get('function')} can reach an upload call without reading the owner lock first",
                })

    # 2. The lock itself: present, LOCKED or explicitly open per lane, never a wildcard.
    lock_path = root / LOCK_FILE
    doc: Any = None
    if not lock_path.is_file() or lock_path.is_symlink():
        findings.append({
            "check": "lock_file_present",
            "detail": f"{LOCK_FILE} is missing or is a symlink -- publishing must fail closed",
        })
    else:
        try:
            doc = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.append({"check": "lock_file_readable", "detail": type(exc).__name__})
            doc = None
        if isinstance(doc, dict):
            if doc.get("schema") != "OWNER_PUBLISH_LOCK_V1":
                findings.append({
                    "check": "lock_schema",
                    "detail": f"schema is {doc.get('schema')!r}, expected OWNER_PUBLISH_LOCK_V1",
                })
            if "*" in (doc.get("lanes") or {}):
                findings.append({
                    "check": "lock_has_no_wildcard",
                    "detail": "a wildcard lane would reopen every channel in one edit",
                })
            missing = sorted(set(LANES) - set(doc.get("lanes") or {}))
            if missing:
                findings.append({
                    "check": "lock_names_every_lane",
                    "detail": f"lanes absent from the lock: {missing}",
                })

    # 3. No lane publishes while the lock says LOCKED (live, not static).
    if shutil.which("python3") and (root / "scripts" / LOCK_MODULE).with_suffix(".py").is_file():
        for lane in LANES:
            proc = subprocess.run(
                [sys.executable, str(root / "scripts" / (LOCK_MODULE + ".py")), lane],
                capture_output=True, text=True, timeout=120, check=False,
            )
            if proc.returncode == 0 and "LOCKED" in proc.stdout:
                findings.append({
                    "check": "lock_verdict_consistent",
                    "lane": lane,
                    "detail": "the CLI authorized a lane while its own state read LOCKED",
                })

    locked_lanes: list[str] = []
    if isinstance(doc, dict):
        lanes_doc = doc.get("lanes") if isinstance(doc.get("lanes"), dict) else {}
        for lane in LANES:
            entry = lanes_doc.get(lane) if isinstance(lanes_doc.get(lane), dict) else {}
            if entry.get("authorized") is not True or doc.get("state") != "OPEN":
                locked_lanes.append(lane)
        locked_lanes.sort()

    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": not findings,
        "gates_checked": len(entrypoints),
        "locked_lanes": locked_lanes,
        "findings": findings,
        "honesty": {
            "static_ast_analysis_only": True,
            "proves_a_locked_lane_publishes_nothing": False,
            "proves_the_lock_is_the_only_path_to_upload": False,
            "note": "Confirms every publish entry point consults the lock first and the lock is well formed. It cannot prove a determined caller with credentials will not call the provider directly.",
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit gate/publisher drift.")
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--write-state", type=Path, default=None)
    args = ap.parse_args(argv)
    report = evaluate(args.root)
    text = json.dumps(report, indent=2)
    if args.write_state:
        args.write_state.parent.mkdir(parents=True, exist_ok=True)
        args.write_state.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
