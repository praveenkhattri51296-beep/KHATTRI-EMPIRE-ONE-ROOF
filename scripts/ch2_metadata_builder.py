#!/usr/bin/env python3
"""CH2 (Toonbaazi) metadata builder -- episode package -> title/description/tags
/thumbnail-candidate list/best-upload-time, with no invented facts.

Mirrors scripts/ch1_metadata_builder.py's discipline (every word traces back
to the episode package on disk; this module only formats) plus a condensed
version of scripts/ch1_launch_schedule_gate.py's anti-fearbait title
discipline, scoped to what CH2 actually needs today rather than CH1's much
larger, history-specific rule set.

Usage:
    python3 scripts/ch2_metadata_builder.py --package toonbaazi/production/episodes/tb-s01e01/active-selection.json --out runtime/ch2-metadata.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.viral_caption_seo_framework import build_caption_seo  # noqa: E402

CHANNEL_NAME = "Toonbaazi"
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000
BASE_TAGS = ["toonbaazi", "hindi animation", "cartoon comedy", "animated series"]

# Deliberately small and specific, not CH1's full accumulated list -- this is
# a starting floor, meant to grow only when a real flagged title is reviewed,
# never pre-emptively padded to look thorough.
FEARBAIT_TERMS = re.compile(
    r"\b(you won'?t believe|shocking|gone wrong|destroyed|exposed|insane secret)\b",
    re.IGNORECASE,
)
IST = timezone(timedelta(hours=5, minutes=30))
# India-audience comedy/animation slot, chosen as a reasonable starting default
# (early evening IST, after school/college hours) -- not based on any real
# CH2 analytics yet, since CH2 has zero published videos to analyze. Must be
# revisited once real CH2 watch-time data exists.
DEFAULT_UPLOAD_HOUR_IST = 18


def _clip(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "\u2026"


def title_hook_violations(title: str) -> list[str]:
    violations = []
    if len(title) > MAX_TITLE_CHARS:
        violations.append(f"title exceeds {MAX_TITLE_CHARS} chars")
    if FEARBAIT_TERMS.search(title):
        violations.append("title matches a fearbait/clickbait term")
    if title.isupper() and len(title) > 8:
        violations.append("title is all-caps shouting")
    if not title.strip():
        violations.append("title is empty")
    return violations


def next_upload_slot(now: datetime | None = None, hour_ist: int = DEFAULT_UPLOAD_HOUR_IST) -> str:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    candidate = now.replace(hour=hour_ist, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate.isoformat()


def _load_active_script(package: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    """Load only the hash-bound CH2 script selected by the local receipt."""
    value = package.get("active_script")
    if value is None:
        return None, None, None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("CH2 active_script path is invalid")
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or chr(92) in value:
        raise ValueError("CH2 active_script path is unsafe")
    expected_hash = package.get("active_script_sha256")
    if (
        not isinstance(expected_hash, str)
        or len(expected_hash) != 64
        or any(char not in "0123456789abcdef" for char in expected_hash)
    ):
        raise ValueError("CH2 active_script_sha256 is missing or malformed")

    try:
        root = ROOT.resolve(strict=True)
        candidate = root
        for part in pure.parts:
            candidate = candidate / part
            if candidate.is_symlink():
                raise ValueError("CH2 active_script path traverses a symlink")
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("CH2 active_script is not a regular repo-local file")
        raw = resolved.read_bytes()
    except (OSError, RuntimeError) as exc:
        raise ValueError("CH2 active_script cannot be read safely") from exc

    actual_hash = hashlib.sha256(raw).hexdigest()
    if actual_hash != expected_hash:
        raise ValueError("CH2 active_script_sha256 does not match the selected script bytes")
    try:
        script_text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("CH2 active_script is not valid UTF-8") from exc
    return script_text, pure.as_posix(), actual_hash


def _script_metadata(script_text: str | None) -> tuple[str, str, str]:
    if not script_text:
        return "", "", ""

    lines = script_text.splitlines()
    title = ""
    for line in lines:
        if not line.startswith("## "):
            continue
        heading = line[3:].strip()
        is_scene_heading = (
            len(heading) > 1
            and heading[0].upper() == "S"
            and heading[1].isdigit()
        )
        if heading and not is_scene_heading:
            title = heading
            break

    hook = ""
    opening_start = next((index for index, line in enumerate(lines) if line.startswith("## S01")), None)
    if opening_start is not None:
        opening_end = next(
            (index for index in range(opening_start + 1, len(lines)) if lines[index].startswith("## S02")),
            len(lines),
        )
        for line in lines[opening_start + 1 : opening_end]:
            bold_start = line.find("**")
            if bold_start < 0:
                continue
            bold_end = line.find("**", bold_start + 2)
            if bold_end < 0:
                continue
            candidate = " ".join(line[bold_start + 2 : bold_end].split())
            if candidate and len(candidate) <= 120:
                hook = candidate
                break

    summary = ""
    target_prefix = "**Target:**"
    for line in lines:
        if not line.startswith(target_prefix):
            continue
        segments = line[len(target_prefix) :].split("·")
        summary = next(
            (
                segment.strip()
                for segment in segments
                if any(term in segment.casefold() for term in ("original", "mystery", "comedy", "animation", "story"))
            ),
            "",
        )
        break
    return title, hook, summary


def build_metadata(package: dict[str, Any]) -> dict[str, Any]:
    for field in ("channel_id", "source_channel"):
        declared_channel = package.get(field)
        if declared_channel is not None and declared_channel != "CH2":
            raise ValueError(f"CH2 metadata builder rejects {field}={declared_channel!r}")
    script_text, script_path, script_sha256 = _load_active_script(package)
    script_title, script_hook, script_summary = _script_metadata(script_text)
    episode_id = str(package.get("episode_id") or package.get("episode") or "")
    episode_title = str(package.get("title") or package.get("episode_title") or script_title)
    logline = str(package.get("logline") or package.get("synopsis") or script_summary)
    episode_number = package.get("episode_number")

    title_core = episode_title or (f"Toonbaazi Episode {episode_number}" if episode_number else episode_id)
    title = _clip(f"{CHANNEL_NAME}: {title_core}".strip(": "), MAX_TITLE_CHARS)
    caption_seo = build_caption_seo(
        "CH2",
        title=title,
        hook=str(package.get("hook") or script_hook or title_core),
        body=logline or title_core,
        caption=str(package.get("caption") or ""),
        cta=str(package.get("cta_line") or ""),
        source_channel="CH2",
    )
    description = _clip(caption_seo["caption"], MAX_DESCRIPTION_CHARS)
    tags = list(dict.fromkeys(BASE_TAGS + caption_seo["search_terms"]))

    violations = title_hook_violations(title)
    bundle = {
        "schema": "TOONBAAZI_CH2_METADATA_V1",
        "episode_id": episode_id,
        "source_script_path": script_path,
        "source_script_sha256": script_sha256,
        "source_script_state": "HASH_VERIFIED" if script_sha256 else "NOT_PROVIDED",
        "title": title,
        "description": description,
        "tags": tags,
        "caption_seo": caption_seo,
        "thumbnail_text": title_core.upper() if title_core else "",
        "thumbnail_candidates_source": "owner-approved character image only -- this builder never generates a thumbnail image itself",
        "best_upload_time_ist": next_upload_slot(),
        "best_upload_time_basis": "DEFAULT_SLOT_NO_REAL_ANALYTICS_YET",
        "title_policy_violations": violations,
        "publish_eligible_on_title_policy": not violations,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    return bundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    package = json.loads(Path(args.package).read_text(encoding="utf-8"))
    bundle = build_metadata(package)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(bundle, indent=2))
    return 0 if bundle["publish_eligible_on_title_policy"] else 1


if __name__ == "__main__":
    sys.exit(main())
