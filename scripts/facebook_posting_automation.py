#!/usr/bin/env python3
"""Fail-closed local queue for Facebook-native variants.

This module has no Meta API/network code. It independently checks the
Facebook quality manifest and re-hashes the rendered video, captions and CH2
source before creating a local queue record. The default path queues nothing;
even the explicit local-queue option does not post externally.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VARIANTS_DIR_REL = Path("facebook/production/variants")
QUEUE_DIR_REL = Path("facebook/production/post-queue")
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.facebook_quality_gate import evaluate_asset
    from scripts.facebook_crosspost_engine import eligible_source_assets
except ModuleNotFoundError:
    from facebook_quality_gate import evaluate_asset
    from facebook_crosspost_engine import eligible_source_assets


def _safe_file(root: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    pure = PurePosixPath(rel)
    if pure.is_absolute() or ".." in pure.parts or "\\" in rel:
        return None
    candidate = root / Path(*pure.parts)
    try:
        cursor = root
        for part in pure.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root.resolve()) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _safe_directory(root: Path, rel: Path, *, create: bool = False) -> Path | None:
    if rel.is_absolute() or ".." in rel.parts:
        return None
    candidate = root / rel
    try:
        candidate_part = root
        for part in rel.parts:
            candidate_part = candidate_part / part
            if candidate_part.is_symlink():
                return None
        if create:
            candidate.mkdir(parents=True, exist_ok=True)
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root.resolve()) or not resolved.is_dir():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def eligible_variants(root: Path = ROOT) -> list[dict[str, Any]]:
    root = Path(root).resolve()
    directory = _safe_directory(root, VARIANTS_DIR_REL)
    if directory is None:
        return []
    eligible_sources = {row["source_video_sha256"]: row for row in eligible_source_assets(root)}
    eligible: list[dict[str, Any]] = []
    for manifest_path in sorted(directory.glob("*.json")):
        if manifest_path.is_symlink():
            continue
        try:
            resolved_manifest = manifest_path.resolve(strict=True)
            if not resolved_manifest.is_relative_to(directory) or not resolved_manifest.is_file():
                continue
            variant = json.loads(resolved_manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError):
            continue
        if not isinstance(variant, dict):
            continue
        source = eligible_sources.get(variant.get("source_video_sha256"))
        if source is None or source.get("source_release_path") != variant.get("source_release_path"):
            continue
        source_binding_fields = (
            "source_video_path", "source_video_sha256",
            "captions_srt_path", "captions_srt_sha256",
            "source_release_sha256",
        )
        if any(variant.get(field) != source.get(field) for field in source_binding_fields):
            continue
        if variant.get("page_post_text") != source.get("facebook_post_text"):
            continue
        file_fields = (
            ("source_video_path", "source_video_sha256"),
            ("rendered_video_path", "rendered_video_sha256"),
            ("captions_srt_path", "captions_srt_sha256"),
        )
        files_ok = True
        for path_field, hash_field in file_fields:
            actual_path = _safe_file(root, variant.get(path_field))
            if actual_path is None or _sha256(actual_path) != variant.get(hash_field):
                files_ok = False
                break
            if path_field == "rendered_video_path" and not actual_path.is_relative_to(directory):
                files_ok = False
                break
        if files_ok:
            captions_path = _safe_file(root, variant.get("captions_srt_path"))
            try:
                if captions_path is None or captions_path.stat().st_size > 5 * 1024 * 1024:
                    continue
                captions_srt_text = captions_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if not evaluate_asset(variant, captions_srt_text=captions_srt_text).get("ok"):
                continue
            eligible.append({
                "manifest_path": str(resolved_manifest.relative_to(root)).replace("\\", "/"),
                "variant": variant,
            })
    return eligible


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def schedule(root: Path = ROOT, *, queue_local_only: bool = False) -> dict[str, Any]:
    root = Path(root).resolve()
    eligible = eligible_variants(root)
    if queue_local_only is not True:
        return {
            "ok": True,
            "eligible_found": len(eligible),
            "scheduled": 0,
            "state": "DEFERRED_LOCAL_QUEUE_NOT_REQUESTED",
            "external_network_calls": 0,
            "publishing_performed": False,
        }
    if not eligible:
        return {
            "ok": True,
            "eligible_found": 0,
            "scheduled": 0,
            "state": "NO_ELIGIBLE_VARIANTS",
            "external_network_calls": 0,
            "publishing_performed": False,
        }

    queue_dir = _safe_directory(root, QUEUE_DIR_REL, create=True)
    if queue_dir is None:
        return {
            "ok": False,
            "eligible_found": len(eligible),
            "scheduled": 0,
            "state": "BLOCKED_UNSAFE_QUEUE_PATH",
            "external_network_calls": 0,
            "publishing_performed": False,
        }
    queued: list[str] = []
    already_queued: list[str] = []
    for row in eligible:
        variant = row["variant"]
        slot = str(variant.get("post_id") or variant.get("slot_id") or "")
        if not slot or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_." for char in slot):
            continue
        queue_path = queue_dir / f"{slot}.json"
        payload = {
            "schema": "FACEBOOK_LOCAL_POST_QUEUE_V1",
            "source_manifest": row["manifest_path"],
            "variant_sha256": variant["rendered_video_sha256"],
            "state": "QUEUED_LOCAL_NOT_POSTED",
            "external_network_calls": 0,
        }
        if queue_path.is_symlink():
            continue
        if queue_path.exists():
            try:
                existing = json.loads(queue_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(existing, dict) and existing.get("variant_sha256") == payload["variant_sha256"]:
                already_queued.append(str(queue_path.relative_to(root)).replace("\\", "/"))
            # A different asset for the same post id is never overwritten;
            # require an explicit versioned slot instead.
            continue
        _atomic_write(queue_path, payload)
        queued.append(str(queue_path.relative_to(root)).replace("\\", "/"))

    return {
        "ok": True,
        "eligible_found": len(eligible),
        "scheduled": len(queued),
        "queued_paths": queued,
        "already_queued": already_queued,
        "state": "QUEUED_LOCAL_NOT_POSTED",
        "external_network_calls": 0,
        "publishing_performed": False,
        "note": "This script creates a local queue record only; it has no Meta API publisher.",
    }


def main() -> int:
    # Explicit argv can enable only a local queue record, never external
    # publication. The separate Meta publishing adapter is not implemented.
    queue_local_only = len(sys.argv) > 1 and sys.argv[1] == "QUEUE_LOCAL_ONLY"
    print(json.dumps(schedule(ROOT, queue_local_only=queue_local_only), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
