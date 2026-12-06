#!/usr/bin/env python3
"""Instagram content pipeline — turns the already-decided persona strategy
into either a planning scaffold (`build_draft`, preserved for backward-compatible
tests) or a real rotated daily production draft (`build_daily_production_draft`)
drawn from `config/instagram-topic-bank.json` and `state/instagram-topic-rotation.json`.

Every generated draft is self-audited by `scripts/instagram_quality_gate.py`
before being written to disk. Zero cross-channel mixing (RULE 15).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PERSONA_STRATEGY_REL = Path("config/instagram-persona-strategy.json")
TOPIC_BANK_REL = Path("config/instagram-topic-bank.json")
PLAYBOOK_REL = Path("config/ig-reel-playbook.json")
ROTATION_STATE_REL = Path("state/instagram-topic-rotation.json")
DRAFTS_DIR_REL = Path("instagram/production/drafts")
DAILY_DIR_REL = Path("instagram/production/daily")
DEFAULT_SLOT_ID = "IG-DRAFT-001"
DEFAULT_DAILY_SLOT_ID = "IG-DAILY-LATEST"

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.instagram_quality_gate import evaluate_asset
    from scripts.viral_caption_seo_framework import build_caption_seo
except ModuleNotFoundError:
    from instagram_quality_gate import evaluate_asset
    from viral_caption_seo_framework import build_caption_seo


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def build_draft(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> dict[str, Any] | None:
    persona = _load_json(root / PERSONA_STRATEGY_REL)
    if persona is None:
        # No persona strategy decided yet: this engine refuses to invent one
        # on the spot, it only executes an existing autonomous decision.
        return None

    disclosed = bool(persona.get("disclosed_as_ai") is True)
    caption = (
        "Inside Veloce Desk \u2014 an original AI-animated visual story "
        "crafted independently using disclosed AI tools."
        if disclosed else
        "New original visual story from Veloce Desk."
    )
    caption_seo = build_caption_seo(
        "Instagram",
        title="Veloce Desk visual story",
        hook=caption,
        body=caption,
        caption=caption,
    )
    asset = {
        "slot_id": slot_id,
        "generated_by": "instagram_content_pipeline_v1",
        "draft_placeholder": True,
        "caption": caption_seo["caption"],
        "caption_seo": caption_seo,
        "disclosed_as_ai": disclosed,
    }
    qc = evaluate_asset(asset)
    return {"asset": asset, "qc": qc}


def _sent_instagram_topic_ids(root: Path) -> set[str]:
    doc = _load_json(root / "state" / "telegram-render-dedup.json")
    if not doc:
        return set()
    out: set[str] = set()
    for row in doc.get("sent_renders") or []:
        if isinstance(row, dict) and str(row.get("channel") or "").lower() == "instagram":
            sid = str(row.get("script_id") or "")
            if ":" in sid:
                out.add(sid.split(":", 1)[0])
    return out


def _select_next_topic(
    topics: list[dict[str, Any]],
    rotation_state: dict[str, Any],
    *,
    requested_topic_id: str | None = None,
    sent_topic_ids: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    valid_ids = [str(t["id"]) for t in topics if isinstance(t, dict) and t.get("id")]
    used = [str(x) for x in rotation_state.get("used_topic_ids", []) if str(x) in valid_ids]

    if requested_topic_id:
        for row in topics:
            if str(row.get("id")) == requested_topic_id:
                next_used = [x for x in used if x != requested_topic_id] + [requested_topic_id]
                return row, next_used

    blocked = set(used) | (sent_topic_ids or set())
    remaining = [row for row in topics if str(row.get("id")) not in blocked]
    if not remaining:
        remaining = [row for row in topics if str(row.get("id")) not in used]
    if not remaining:
        # Cycle cleanly once all topics in the bank have been produced.
        used = []
        remaining = list(topics)
    chosen = remaining[0]
    chosen_id = str(chosen["id"])
    return chosen, used + [chosen_id]


def build_daily_production_draft(
    root: Path = ROOT,
    *,
    topic_id: str | None = None,
    slot_id: str = DEFAULT_DAILY_SLOT_ID,
    advance_rotation: bool = False,
) -> dict[str, Any] | None:
    persona = _load_json(root / PERSONA_STRATEGY_REL)
    if persona is None or persona.get("disclosed_as_ai") is not True:
        return None

    bank = _load_json(root / TOPIC_BANK_REL)
    topics = bank.get("topics") if isinstance(bank, dict) else None
    if not isinstance(topics, list) or not topics:
        return None

    rotation = _load_json(root / ROTATION_STATE_REL) or {"used_topic_ids": []}
    edition_index = max(1, int(rotation.get("edition_index") or len(rotation.get("used_topic_ids") or [])) + 1)
    topic, next_used = _select_next_topic(
        topics,
        rotation,
        requested_topic_id=topic_id,
        sent_topic_ids=_sent_instagram_topic_ids(root),
    )

    shots = topic.get("shots")
    if not isinstance(shots, list) or not shots:
        return None

    playbook = _load_json(root / PLAYBOOK_REL) or {}
    cta_by_goal = playbook.get("cta_by_goal") if isinstance(playbook.get("cta_by_goal"), dict) else {}
    reel_goal = str(topic.get("goal") or playbook.get("default_goal") or "saves")
    cta_directive = str(cta_by_goal.get(reel_goal) or cta_by_goal.get("saves") or "")
    render_profile_key = str(topic.get("render_profile") or "").strip()
    render_profiles = playbook.get("render_profiles") if isinstance(playbook.get("render_profiles"), dict) else {}
    render_profile = render_profiles.get(render_profile_key) if render_profile_key else None
    if render_profile_key and not isinstance(render_profile, dict):
        return None

    title = str(topic.get("title") or topic["id"])
    hook = str(topic.get("hook") or "")
    source_caption = str(topic.get("caption") or "")
    story_text = " ".join(
        str(shot.get("narration") or shot.get("caption") or "").strip()
        for shot in shots
        if isinstance(shot, dict) and (shot.get("narration") or shot.get("caption"))
    )
    seo_keywords = topic.get("seo_keywords")
    if seo_keywords is not None and (
        not isinstance(seo_keywords, list) or any(not isinstance(term, str) for term in seo_keywords)
    ):
        return None
    seo_context = " | ".join(seo_keywords) if isinstance(seo_keywords, list) else ""
    caption_seo = build_caption_seo(
        "Instagram",
        title=title,
        hook=hook,
        body=story_text,
        caption=source_caption,
        cta=cta_directive,
        search_context=seo_context,
        preferred_search_terms=seo_keywords,
    )
    if isinstance(render_profile, dict):
        try:
            min_search_terms = int(render_profile.get("min_search_terms") or 1)
            max_search_terms = min(25, int(render_profile.get("max_search_terms") or 25))
        except (TypeError, ValueError):
            return None
        search_terms = caption_seo.get("search_terms")
        if (
            min_search_terms < 1
            or max_search_terms < min_search_terms
            or not isinstance(search_terms, list)
            or not min_search_terms <= len(search_terms) <= max_search_terms
        ):
            return None
    asset = {
        "slot_id": slot_id,
        "topic_id": str(topic["id"]),
        "edition_index": edition_index,
        "studio_brand": "VELOCE DESK",
        "title": title,
        "visual_theme": str(topic.get("visual_theme") or "cyber_gold"),
        "hook": hook,
        "generated_by": "instagram_content_pipeline_v2_daily",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "draft_placeholder": False,
        "caption": caption_seo["caption"],
        "caption_seo": caption_seo,
        "shots": shots,
        # Declared render format: the IG cinema pipeline always renders
        # 1080x1920 vertical (verified again by the render step's media QC).
        "size": [1080, 1920],
        # Owner-shared viral-reel playbook: every reel declares ONE goal and
        # carries the matching single-CTA directive (config/ig-reel-playbook.json).
        "reel_goal": reel_goal,
        "cta_directive": cta_directive,
        "disclosed_as_ai": True,
    }
    if isinstance(render_profile, dict):
        try:
            seconds_per_shot = float(render_profile.get("seconds_per_shot") or 4.2)
        except (TypeError, ValueError):
            return None
        if not 1.0 <= seconds_per_shot <= 12.0:
            return None
        asset.update(
            {
                "render_profile": render_profile_key,
                "render_pacing": str(render_profile.get("pacing") or "standard"),
                "seconds_per_shot": seconds_per_shot,
                "music_style": str(render_profile.get("music_style") or "ambient_pad"),
                "voiceover_mode": str(render_profile.get("voiceover_mode") or "narration"),
                "show_captions": bool(render_profile.get("show_captions", True)),
                "title_card_only": bool(render_profile.get("title_card_only", False)),
                "music_source": str(render_profile.get("music_source") or "existing_ambient_pad"),
                "rights_clearance": str(render_profile.get("rights_clearance") or "not_assessed"),
                "creative_guardrail": str(render_profile.get("creative_guardrail") or ""),
            }
        )
        title_card = str(topic.get("title_card") or "").strip()
        if title_card:
            asset["title_card"] = title_card
    qc = evaluate_asset(asset)

    if advance_rotation and qc.get("ok"):
        rot_path = root / ROTATION_STATE_REL
        rot_path.parent.mkdir(parents=True, exist_ok=True)
        rot_doc = {
            "schema": "INSTAGRAM_TOPIC_ROTATION_V1",
            "edition_index": edition_index,
            "last_topic_id": str(topic["id"]),
            "used_topic_ids": next_used,
            "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
        rot_path.write_text(json.dumps(rot_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {"asset": asset, "qc": qc, "topic_id": str(topic["id"])}


def run(root: Path = ROOT, slot_id: str = DEFAULT_SLOT_ID) -> int:
    decision = build_draft(root, slot_id)
    if decision is None:
        print(json.dumps({"ok": False, "failures": ["no Instagram persona strategy decided yet"]}))
        return 1
    out_dir = root / DRAFTS_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slot_id}.json"
    out_path.write_text(json.dumps(decision["asset"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"draft_path": str(out_path.relative_to(root)), "qc": decision["qc"]}, indent=2, ensure_ascii=False))
    return 0 if decision["qc"]["ok"] else 1


def run_daily(
    root: Path = ROOT,
    *,
    topic_id: str | None = None,
    slot_id: str = DEFAULT_DAILY_SLOT_ID,
    out_path: Path | None = None,
    advance_rotation: bool = True,
) -> int:
    decision = build_daily_production_draft(
        root,
        topic_id=topic_id,
        slot_id=slot_id,
        advance_rotation=advance_rotation,
    )
    if decision is None:
        print(json.dumps({"ok": False, "failures": ["missing Instagram persona strategy or topic bank"]}))
        return 1
    target = out_path or (root / DAILY_DIR_REL / f"{slot_id}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(decision["asset"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    rel = str(target.relative_to(root)) if target.is_relative_to(root) else str(target)
    print(
        json.dumps(
            {
                "ok": bool(decision["qc"]["ok"]),
                "draft_path": rel,
                "topic_id": decision["topic_id"],
                "qc": decision["qc"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0 if decision["qc"]["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Instagram content pipeline")
    parser.add_argument("slot_id", nargs="?", default=DEFAULT_SLOT_ID)
    parser.add_argument("--daily", action="store_true", help="Generate a non-placeholder daily production Reel draft")
    parser.add_argument("--topic", default=None, help="Optional topic_id from config/instagram-topic-bank.json")
    parser.add_argument("--out", default=None, help="Output draft JSON path (for --daily)")
    parser.add_argument("--no-rotate", action="store_true", help="Do not persist rotation state")
    args = parser.parse_args(argv)

    if args.daily:
        out = Path(args.out) if args.out else None
        slot = DEFAULT_DAILY_SLOT_ID if args.slot_id == DEFAULT_SLOT_ID else args.slot_id
        return run_daily(
            ROOT,
            topic_id=args.topic,
            slot_id=slot,
            out_path=out,
            advance_rotation=not args.no_rotate,
        )
    return run(ROOT, args.slot_id)


if __name__ == "__main__":
    sys.exit(main())
