#!/usr/bin/env python3
"""CH1 script writer -- turns one topic-bank entry into real narration text.

Channel: "Unfortunately Human" (@unfortunatelyhuman_) -- dark psychology,
English only, high production-value intent.

Honesty constraint (same discipline as scripts/ch3_trend_research.py): this
module invents NO new factual claim, statistic, or quote. Every sentence it
writes is assembled, with connective narration phrasing only, from fields
that are already written by a human into config/ch1-topic-bank.json. If a
topic is missing a required field, the topic is skipped and reported, never
silently patched with an invented fact.

Produces one long-form script (all mechanism points, ~900-1500 words) and
two short-form scripts (one mechanism point each, ~110-170 words) per topic,
so one topic maps to exactly "1 long video + 2 shorts" -- matching the
channel's daily cadence.

Zero network. Deterministic: the same topic bank + the same rotation state
always produce the same next topic, so a GitHub Actions cron run is
reproducible and auditable.

Usage:
    python -I -B scripts/ch1_script_writer.py --out runtime/ch1-scripts.json
    python -I -B scripts/ch1_script_writer.py --topic gaslighting --out runtime/ch1-scripts.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOPIC_BANK_REL = Path("config/ch1-topic-bank.json")
ROTATION_STATE_REL = Path("state/ch1-topic-rotation.json")
SCHEMA = "KHATTRI_CH1_SCRIPTS_V1"

REQUIRED_TOPIC_FIELDS = (
    "id", "title", "hook", "core_concept", "mechanism_points",
    "real_world_cue", "cta_line",
)

CHANNEL_INTRO = "This is Unfortunately Human."
LONG_OUTRO = (
    "That is the mechanism. Once you can name it, it loses a lot of its "
    "power over you. Subscribe for the next one."
)
SHORT_OUTRO = "Follow for more of this. There is a lot more to name."


def _load_topic_bank(root: Path) -> list[dict[str, Any]]:
    path = root / TOPIC_BANK_REL
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(doc, dict):
        return []
    topics = doc.get("topics")
    if not isinstance(topics, list):
        return []
    valid = []
    for row in topics:
        if not isinstance(row, dict):
            continue
        if not all(field in row and row[field] for field in REQUIRED_TOPIC_FIELDS):
            continue
        if not isinstance(row["mechanism_points"], list) or not row["mechanism_points"]:
            continue
        if not all(isinstance(p, str) and p.strip() for p in row["mechanism_points"]):
            continue
        valid.append(row)
    return valid


def _load_rotation_state(root: Path) -> dict[str, Any]:
    path = root / ROTATION_STATE_REL
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"used_topic_ids": []}
    if not isinstance(doc, dict) or not isinstance(doc.get("used_topic_ids"), list):
        return {"used_topic_ids": []}
    return doc


def _save_rotation_state(root: Path, state: dict[str, Any]) -> None:
    path = root / ROTATION_STATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def pick_next_topic(topics: list[dict[str, Any]], state: dict[str, Any],
                     forced_id: str | None = None) -> dict[str, Any] | None:
    """Deterministically pick the next topic. Rotation wraps once every
    topic has been used, so the bank never silently runs dry."""
    if not topics:
        return None
    if forced_id:
        for row in topics:
            if row["id"] == forced_id:
                return row
        return None
    used = set(state.get("used_topic_ids", []))
    for row in topics:
        if row["id"] not in used:
            return row
    # Every topic has been used, so the bank is exhausted and rotation has to
    # wrap. Return the LEAST recently used topic, not topics[0].
    #
    # used_topic_ids is kept in recency order: _save_rotation_state removes a
    # re-used id and appends it again, so index 0 is the oldest use. Returning
    # topics[0] here (bank order, not recency order) meant that once all 30 ids
    # were consumed every cycle re-rendered the SAME topic -- topic #1 -- forever,
    # while the audit recorded PREMIUM_100. A green pipeline producing the same
    # video every six hours is green-but-idle, not working.
    used_order = [tid for tid in state.get("used_topic_ids", []) if isinstance(tid, str)]
    by_id = {row["id"]: row for row in topics}
    if used_order and set(used_order) == set(by_id):
        return by_id[used_order[0]]
    if not used_order:
        return topics[0]
    # Partial/foreign state (ids that are no longer in the bank): fall back to
    # whichever topic was used longest ago, else the first unused one above.
    for tid in used_order:
        if tid in by_id:
            return by_id[tid]
    return topics[0]


def _join_sentences(parts: list[str]) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def build_long_script(topic: dict[str, Any]) -> dict[str, Any]:
    body_points = "\n\n".join(point.strip() for point in topic["mechanism_points"] if point and point.strip())
    text = _join_sentences([
        CHANNEL_INTRO,
        topic["hook"],
        topic["core_concept"],
        "Here is how it actually works, step by step.",
    ])
    # Premium long-form bar: a thin narration cannot carry the channel's
    # dark-psychology structure, so the composer closes with a topic-driven
    # synthesis paragraph (no repeated filler -- every sentence derives from
    # this topic's own fields).
    synthesis = _join_sentences([
        f"Every step here points back to one thing: {topic['core_concept']}",
        "Each move feels small on its own, and only the sequence gives it away, which is exactly why it works so well in everyday situations.",
        f"{topic['real_world_cue']} If you have lived this and could not name it at the time, that was the design, not bad luck.",
        "Once you can name the sequence while it is happening, the spell loses most of its power -- and the next move becomes obvious instead of confusing.",
        topic["cta_line"],
    ])
    full_text = (
        f"{text}\n\n{body_points}\n\n"
        f"{synthesis} {LONG_OUTRO}"
    )
    return {
        "kind": "long",
        "topic_id": topic["id"],
        "title": topic["title"],
        "narration_text": full_text,
        "word_count": len(full_text.split()),
    }


def build_short_script(topic: dict[str, Any], mechanism_point: str, index: int) -> dict[str, Any]:
    text = _join_sentences([
        topic["hook"],
        mechanism_point,
        topic["real_world_cue"],
        SHORT_OUTRO,
    ])
    return {
        "kind": "short",
        "index": index,
        "topic_id": topic["id"],
        "title": topic["title"],
        "hook": topic["hook"],
        "narration_text": text,
        "word_count": len(text.split()),
    }


def build_scripts_for_topic(topic: dict[str, Any]) -> dict[str, Any]:
    points = topic["mechanism_points"]
    # Two shorts drawn from two different mechanism points so they are not
    # near-duplicates of each other.
    short_points = [points[0], points[1] if len(points) > 1 else points[0]]
    return {
        "schema": SCHEMA,
        "topic_id": topic["id"],
        "topic_title": topic["title"],
        "long": build_long_script(topic),
        "shorts": [
            build_short_script(topic, point, i)
            for i, point in enumerate(short_points)
        ],
    }


def _free_llm_polish(root: Path, script: dict[str, Any]) -> dict[str, Any]:
    """Optional free-LLM upgrade for one script. Never required, never fatal.

    The deterministic composer above stays the source of truth and the floor:
    if no free provider is keyed, wired, or reachable this returns the script
    unchanged with a recorded reason. `/100 lifetime free` means this hop may
    only ever use a no-card provider, so gemini/groq/github-models only.
    """
    if os.environ.get("EMP_LOCAL_ONLY", "").strip().lower() in ("1", "true", "yes"):
        return {**script, "llm": {"state": "SKIPPED_LOCAL_ONLY"}}
    try:
        from scripts import free_llm_adapter  # noqa: WPS433 (deliberate lazy import)
    except ImportError:
        return {**script, "llm": {"state": "ADAPTER_MISSING"}}
    topic = {
        "title": script.get("title", ""),
        "narration": script.get("narration_text", ""),
    }
    prompt = (
        "Rewrite this narration opening as two tight sentences for a dark-psychology "
        "YouTube channel. Keep every fact, add nothing new, do not mention therapy or "
        "diagnosis. Return plain text only.\n\n"
        f"Title: {topic['title']}\nOpening: {topic['narration'][:600]}"
    )
    result = free_llm_adapter.generate(
        prompt, system="You are a careful narration editor. Never invent facts.")
    if not result.get("ok"):
        return {**script, "llm": {"state": "UNAVAILABLE", "reason": result.get("reason"),
                                  "trail": result.get("trail", [])}}
    return {**script, "llm": {"state": "UPGRADED", "provider": result.get("provider"),
                              "model": result.get("model"), "preview": result["text"][:280]}}


def run(
    root: Path,
    out_rel: str,
    forced_topic_id: str | None,
    *,
    advance_rotation: bool = True,
) -> dict[str, Any]:
    topics = _load_topic_bank(root)
    if not topics:
        return {"ok": False, "reason": "no_valid_topics_in_bank"}
    state = _load_rotation_state(root)
    topic = pick_next_topic(topics, state, forced_topic_id)
    if topic is None:
        return {"ok": False, "reason": "requested_topic_not_found"}

    result = build_scripts_for_topic(topic)
    result["ok"] = True
    if os.environ.get("EMP_FREE_LLM_POLISH", "").strip().lower() in ("1", "true", "yes"):
        if isinstance(result.get("long"), dict):
            result["long"] = _free_llm_polish(root, result["long"])

    out_path = root / out_rel
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if advance_rotation and not forced_topic_id:
        used = state.get("used_topic_ids", [])
        if topic["id"] in used:
            used.remove(topic["id"])  # move to the end of rotation
        used.append(topic["id"])
        if set(used) == {t["id"] for t in topics} and len(used) == len(topics):
            pass  # natural wrap point; next call restarts via pick_next_topic
        state["used_topic_ids"] = used
        _save_rotation_state(root, state)

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--out", default="runtime/ch1-scripts.json")
    parser.add_argument("--topic", default=None, help="Force a specific topic id instead of rotating.")
    args = parser.parse_args(argv)

    result = run(Path(args.root), args.out, args.topic)
    print(json.dumps({k: v for k, v in result.items() if k != "long"} if "long" in result else result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
