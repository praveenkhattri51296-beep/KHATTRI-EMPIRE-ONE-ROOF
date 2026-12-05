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
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL_TAG = "Unfortunately Human"
BASE_TAGS = ["dark psychology", "psychology facts", "human behavior", "unfortunately human"]
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000


def _clip(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "\u2026"


def build_long_metadata(topic_title: str, topic_id: str, hook: str, cta_line: str) -> dict[str, Any]:
    title = _clip(f"{topic_title}: {hook}", MAX_TITLE_CHARS)
    description_lines = [
        hook,
        "",
        cta_line,
        "",
        f"#{CHANNEL_TAG.replace(' ', '')} #DarkPsychology #{topic_id.replace('-', '')}",
    ]
    description = _clip("\n".join(description_lines), MAX_DESCRIPTION_CHARS)
    tags = list(dict.fromkeys(BASE_TAGS + [topic_title.lower(), topic_id.replace("-", " ")]))
    return {
        "kind": "long",
        "title": title,
        "description": description,
        "tags": tags,
        "thumbnail_text": topic_title.upper(),
    }


def build_short_metadata(
    topic_title: str,
    topic_id: str,
    hook: str,
    index: int,
    mechanism_point: str | None = None,
) -> dict[str, Any]:
    angle = (mechanism_point or "").strip().rstrip(".")
    if angle:
        short_angle = _clip(angle, 48)
        title = _clip(f"{topic_title}: {short_angle} #shorts", MAX_TITLE_CHARS)
        desc_lead = f"{hook}\n\nKey Sign #{index + 1}: {angle}."
    else:
        title = _clip(f"{topic_title} (Sign #{index + 1}) #shorts", MAX_TITLE_CHARS)
        desc_lead = hook
    description = _clip(
        f"{desc_lead}\n\n#Shorts #{CHANNEL_TAG.replace(' ', '')} #DarkPsychology #{topic_id.replace('-', '')}",
        MAX_DESCRIPTION_CHARS,
    )
    tags = list(dict.fromkeys(BASE_TAGS + ["shorts", topic_title.lower()]))
    return {
        "kind": "short",
        "index": index,
        "title": title,
        "description": description,
        "tags": tags,
        "thumbnail_text": topic_title.upper(),
    }


def build_metadata_bundle(scripts_doc: dict[str, Any], topic: dict[str, Any] | None = None) -> dict[str, Any]:
    topic_title = scripts_doc.get("topic_title", "")
    topic_id = scripts_doc.get("topic_id", "")
    long_script = scripts_doc.get("long") or {}
    hook = (topic or {}).get("hook") or long_script.get("title", topic_title)
    cta_line = (topic or {}).get("cta_line", "")
    mech_points = (topic or {}).get("mechanism_points") or []

    bundle = {
        "schema": "KHATTRI_CH1_METADATA_V1",
        "topic_id": topic_id,
        "long": build_long_metadata(topic_title, topic_id, hook, cta_line),
        "shorts": [],
    }
    for short in scripts_doc.get("shorts", []):
        if not isinstance(short, dict):
            continue
        idx = int(short.get("index", len(bundle["shorts"])))
        point = mech_points[idx] if isinstance(mech_points, list) and 0 <= idx < len(mech_points) else None
        bundle["shorts"].append(
            build_short_metadata(topic_title, topic_id, hook, idx, mechanism_point=point)
        )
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
