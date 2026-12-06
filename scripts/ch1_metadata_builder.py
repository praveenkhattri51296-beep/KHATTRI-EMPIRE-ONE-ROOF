#!/usr/bin/env python3
"""CH1 metadata builder -- topic + script -> YouTube title/description/tags.

Zero network, zero invented facts: every word comes from the topic bank
entry (config/ch1-topic-bank.json) or from the already-written narration
script (scripts/ch1_script_writer.py output). This module only formats.

Usage:
    python -I -B scripts/ch1_metadata_builder.py --scripts-file runtime/ch1-scripts.json --out runtime/ch1-metadata.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.viral_caption_seo_framework import (  # noqa: E402
    build_caption_seo,
    is_strong_first_line,
)

CHANNEL_TAG = "Unfortunately Human"
BASE_TAGS = ["dark psychology", "psychology facts", "human behavior", "unfortunately human"]
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000


def _clip(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    prefix = text[: max_chars - 1].rstrip()
    if " " in prefix:
        prefix = prefix.rsplit(" ", 1)[0]
    return prefix.rstrip(":-—,; ") + "\u2026"


def _strong_first_line(hook: str) -> str:
    first_line = (hook or "").strip().splitlines()[0].strip() if isinstance(hook, str) and hook.strip() else ""
    if not is_strong_first_line(first_line):
        raise ValueError("CH1 description hook must be a strong, specific first line; generic openers are not accepted")
    return first_line


def _seo_package(
    *,
    title: str,
    hook: str,
    description: str,
    search_context: str,
) -> dict[str, Any]:
    first_line = _strong_first_line(hook)
    return build_caption_seo(
        "CH1",
        title=title,
        hook=first_line,
        caption=description,
        source_channel="CH1",
        search_context=search_context,
    )


def _keyword_tags(search_terms: list[str], *, is_short: bool = False) -> list[str]:
    candidates = [*BASE_TAGS, *search_terms]
    if is_short:
        candidates.append("shorts")
    tags: list[str] = []
    seen: set[str] = set()
    total_chars = 0
    for candidate in candidates:
        key = candidate.casefold()
        if key in seen:
            continue
        separator_cost = 1 if tags else 0
        if total_chars + separator_cost + len(candidate) > 500:
            continue
        seen.add(key)
        tags.append(candidate)
        total_chars += separator_cost + len(candidate)
        if len(tags) >= 25:
            break
    return tags


def build_long_metadata(
    topic_title: str,
    topic_id: str,
    hook: str,
    cta_line: str,
    *,
    search_context: str = "",
) -> dict[str, Any]:
    first_line = _strong_first_line(hook)
    title = _clip(f"{topic_title}: {first_line.rstrip(' .!?')}", MAX_TITLE_CHARS)
    description_lines = [
        first_line,
        "",
        cta_line,
        "",
        f"#{CHANNEL_TAG.replace(' ', '')} #DarkPsychology #{topic_id.replace('-', '')}",
    ]
    description = _clip("\n".join(description_lines), MAX_DESCRIPTION_CHARS)
    seo = _seo_package(title=title, hook=first_line, description=description, search_context=search_context)
    return {
        "kind": "long",
        "title": seo["seo_title"] or title,
        "description": seo["caption"],
        "tags": _keyword_tags(seo["search_terms"]),
        "seo_keywords": seo["search_terms"],
        "caption_seo": seo,
        "thumbnail_text": topic_title.upper(),
    }


def build_short_metadata(
    topic_title: str,
    topic_id: str,
    hook: str,
    index: int,
    mechanism_point: str | None = None,
    *,
    search_context: str = "",
) -> dict[str, Any]:
    first_line = _strong_first_line(hook)
    angle = (mechanism_point or "").strip().rstrip(" .!?;:")
    suffix = " #shorts"
    if angle:
        prefix = f"{topic_title}: "
        available = max(1, MAX_TITLE_CHARS - len(prefix) - len(suffix))
        title = _clip(f"{prefix}{_clip(angle, available)}{suffix}", MAX_TITLE_CHARS)
        desc_lead = f"{first_line}\n\nKey Sign #{index + 1}: {angle}."
    else:
        prefix = f"{topic_title}: "
        title = _clip(f"{prefix}{first_line.rstrip(' .!?')}{suffix}", MAX_TITLE_CHARS)
        desc_lead = first_line
    description = _clip(
        f"{desc_lead}\n\n#Shorts #{CHANNEL_TAG.replace(' ', '')} #DarkPsychology #{topic_id.replace('-', '')}",
        MAX_DESCRIPTION_CHARS,
    )
    seo = _seo_package(title=title, hook=first_line, description=description, search_context=search_context)
    return {
        "kind": "short",
        "index": index,
        "title": seo["seo_title"] or title,
        "description": seo["caption"],
        "tags": _keyword_tags(seo["search_terms"], is_short=True),
        "seo_keywords": seo["search_terms"],
        "caption_seo": seo,
        "thumbnail_text": topic_title.upper(),
    }


def _flatten_source_text(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [part for item in value for part in _flatten_source_text(item)]
    if isinstance(value, dict):
        return [part for item in value.values() for part in _flatten_source_text(item)]
    return []


def _script_opening_hook(scripts_doc: dict[str, Any], topic_title: str) -> str:
    long_script = scripts_doc.get("long") if isinstance(scripts_doc.get("long"), dict) else {}
    explicit = long_script.get("hook")
    if isinstance(explicit, str) and is_strong_first_line(explicit):
        return explicit.strip()
    narration = long_script.get("narration_text")
    if isinstance(narration, str):
        sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", narration) if part.strip()]
        for sentence in sentences:
            if sentence.casefold() == "this is unfortunately human.":
                continue
            if is_strong_first_line(sentence):
                return sentence
    if topic_title and is_strong_first_line(topic_title):
        return topic_title
    raise ValueError("CH1 needs a strong topic hook before metadata can be generated")


def _topic_search_context(
    topic: dict[str, Any] | None,
    scripts_doc: dict[str, Any],
    topic_title: str,
    topic_id: str,
) -> str:
    source_parts = [topic_id, topic_title]
    if isinstance(topic, dict):
        # Use topic-bank text, not invented keywords, as the source for SEO.
        for field in ("hook", "core_concept", "mechanism_points", "real_world_cue", "cta_line", "keywords"):
            source_parts.extend(_flatten_source_text(topic.get(field)))
    else:
        source_parts.extend(_flatten_source_text(scripts_doc.get("long") or {}))
        source_parts.extend(_flatten_source_text(scripts_doc.get("shorts") or []))
    return ". ".join(dict.fromkeys(part.rstrip(". ") for part in source_parts if part))


def build_metadata_bundle(scripts_doc: dict[str, Any], topic: dict[str, Any] | None = None) -> dict[str, Any]:
    topic_title = str((topic or {}).get("title") or scripts_doc.get("topic_title") or "")
    topic_id = str((topic or {}).get("id") or scripts_doc.get("topic_id") or "")
    hook = str((topic or {}).get("hook") or _script_opening_hook(scripts_doc, topic_title))
    first_line = _strong_first_line(hook)
    cta_line = str((topic or {}).get("cta_line") or "")
    mech_points = (topic or {}).get("mechanism_points") or []
    search_context = _topic_search_context(topic, scripts_doc, topic_title, topic_id)

    bundle = {
        "schema": "KHATTRI_CH1_METADATA_V1",
        "topic_id": topic_id,
        "long": build_long_metadata(
            topic_title,
            topic_id,
            first_line,
            cta_line,
            search_context=search_context,
        ),
        "shorts": [],
    }
    for short in scripts_doc.get("shorts", []):
        if not isinstance(short, dict):
            continue
        idx = int(short.get("index", len(bundle["shorts"])))
        point = mech_points[idx] if isinstance(mech_points, list) and 0 <= idx < len(mech_points) else None
        bundle["shorts"].append(
            build_short_metadata(
                topic_title,
                topic_id,
                first_line,
                idx,
                mechanism_point=point,
                search_context=search_context,
            )
        )
    bundle["seo_keywords"] = list(bundle["long"]["seo_keywords"])
    return bundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts-file", required=True)
    parser.add_argument("--topic-bank", default=str(ROOT / "config/ch1-topic-bank.json"))
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    scripts_doc = json.loads(Path(args.scripts_file).read_text(encoding="utf-8"))
    topic = None
    try:
        bank = json.loads(Path(args.topic_bank).read_text(encoding="utf-8"))
        for row in bank.get("topics", []):
            if row.get("id") == scripts_doc.get("topic_id"):
                topic = row
                break
    except (OSError, json.JSONDecodeError):
        pass

    bundle = build_metadata_bundle(scripts_doc, topic)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(bundle))
    return 0


if __name__ == "__main__":
    sys.exit(main())
