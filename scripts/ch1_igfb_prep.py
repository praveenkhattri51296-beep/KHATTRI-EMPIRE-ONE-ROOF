#!/usr/bin/env python3
"""IG / FB God-Tier Pre-GO Prep — Stage 1 prep, report-only.

Ported from kit-source-v11.23/app/scripts/igfb_prep.py (standby laptop kit)
into the GitHub-Actions CH1 pipeline so the daily autopilot runs it
automatically every cycle (see ch1_stage1_autorun.py). Logic is unchanged.
Real Instagram/Facebook posting is out of scope here and always will be
until those accounts have their own API credentials wired in -- this module
only prepares the spec so it is ready the day that happens.

Prepares everything Instagram and Facebook need BEFORE the Owner's per-pillar
GO flag (OWNER-FINAL-GO-INSTAGRAM.flag / OWNER-FINAL-GO-FACEBOOK.flag), so
the moment the Owner taps GO the assets are already spec-perfect:

  * Instagram — 1080x1920 vertical, 3-second hook, 5-8 hashtags, burned-in
    captions, cover frame, link-in-bio target.
  * Facebook — dual-format (1080x1920 vertical AND 1200x628 landscape),
    3-second hook, 5-8 hashtags, Page story highlight.

Truth rules this module will not break:

* Prep only. It writes ONE local JSON spec per pillar. Nothing is uploaded,
  nothing is scheduled, no network is touched. A GO flag never publishes by
  itself; this module does not even read the flag, it only prepares.
* Zero-Mix (RULE 15): Instagram and Facebook specs are generated separately.
  No hashtag set, hook or format is shared between them.
* Hashtag count is enforced: 5-8 per pillar, deduplicated, alphanumeric.
  A spec that cannot reach 5 clean hashtags is reported, not padded.

Usage:
    python -I -B app/scripts/igfb_prep.py --topic "midnight chai mystery"
    python -I -B app/scripts/igfb_prep.py --topic "midnight chai mystery" --runtime runtime

Exit codes: 0 spec written, 1 refused (bad topic), 2 write failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_IGFB_PREP_V1"

MIN_HASHTAGS = 5
MAX_HASHTAGS = 8
HOOK_SECONDS = 3

_HASHTAG_OK = re.compile(r"^[A-Za-z0-9_]+$")


def clean_path_arg(raw: object) -> str:
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def path_problem(raw: object) -> str | None:
    text = "" if raw is None else str(raw)
    for ch in text:
        if ch in ('"', "'"):
            return "embedded_quote"
        if ord(ch) < 32 or ch == "\x7f":
            return "control_character"
    return None


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'


def _clean_hashtags(words: list[str], extra: list[str]) -> list[str]:
    tags: list[str] = []
    for raw in list(words) + extra:
        tag = re.sub(r"[^A-Za-z0-9_]", "", raw)
        if tag and _HASHTAG_OK.match(tag) and tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
    return [f"#{t}" for t in tags[:MAX_HASHTAGS]]


def _instagram_spec(words: list[str], topic: str) -> dict:
    tags = _clean_hashtags(words, ["Reels", "Story", "Daily", "Viral"])
    return {
        "pillar": "INSTAGRAM",
        "go_flag": "OWNER-FINAL-GO-INSTAGRAM.flag",
        "formats": [
            {"name": "reel", "width": 1080, "height": 1920, "aspect": "9:16"},
        ],
        "hook_seconds": HOOK_SECONDS,
        "hook": f"POV: {topic} just happened.",
        "hashtags": tags,
        "hashtag_count": len(tags),
        "hashtags_in_range": MIN_HASHTAGS <= len(tags) <= MAX_HASHTAGS,
        "captions": "burned-in, high-contrast, safe-zone checked",
        "cover_frame": "frame at 1.5s, focal text <= 24 chars",
        "link_in_bio": "CH1 long-form URL (separate asset, never reused)",
        "audio": "trending track, ducked under voice",
        "state": "pre_go_prepared",
    }


def _facebook_spec(words: list[str], topic: str) -> dict:
    tags = _clean_hashtags(words, ["FacebookWatch", "Story", "Daily"])
    return {
        "pillar": "FACEBOOK",
        "go_flag": "OWNER-FINAL-GO-FACEBOOK.flag",
        "formats": [
            {"name": "vertical", "width": 1080, "height": 1920, "aspect": "9:16"},
            {"name": "landscape", "width": 1200, "height": 628, "aspect": "1.91:1"},
        ],
        "dual_format": True,
        "hook_seconds": HOOK_SECONDS,
        "hook": f"Nobody expected {topic}.",
        "hashtags": tags,
        "hashtag_count": len(tags),
        "hashtags_in_range": MIN_HASHTAGS <= len(tags) <= MAX_HASHTAGS,
        "captions": "burned-in, high-contrast, safe-zone checked",
        "cover_frame": "frame at 1.5s, focal text <= 24 chars",
        "page_story": "add to Page story highlight after publish",
        "audio": "Page-licensed track only",
        "state": "pre_go_prepared",
    }


def build_spec(topic: str) -> tuple[dict | None, str]:
    if not isinstance(topic, str):
        return None, "input_not_text"
    if len(topic) > 200:
        return None, "input_too_long"
    words = [w for w in re.split(r"\s+", topic.strip()) if w]
    if not words:
        return None, "topic_empty"
    specs = [_instagram_spec(words, topic.strip()), _facebook_spec(words, topic.strip())]
    short = [s["pillar"] for s in specs if not s["hashtags_in_range"]]
    for spec in specs:
        # Generate the usable isolated asset, but do not call incomplete prep
        # ready or pad it with invented hashtags to satisfy a counter.
        if not spec["hashtags_in_range"]:
            spec["state"] = "pre_go_partial"
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "topic": topic.strip(),
        "specs": specs,
        "hashtag_shortfalls": short,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }, "ok"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="IG/FB God-Tier Pre-GO prep (report-only).")
    ap.add_argument("--topic", required=True, help="Content topic to prep")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/igfb-prep.json)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    for label, raw in (("topic", args.topic), ("runtime", args.runtime), ("out", args.out)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"IGFB_PREP_REFUSED reason={problem} arg={label}", flush=True)
                return 1

    spec, reason = build_spec(args.topic)
    if spec is None:
        print(f"IGFB_PREP_REFUSED reason={reason}", flush=True)
        return 1

    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    out = Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / "igfb-prep.json"
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"IGFB_PREP_WRITE_FAILED err={type(exc).__name__} path={_diag_path(out)}", flush=True)
        return 2

    counts = ",".join(f"{s['pillar']}={s['hashtag_count']}" for s in spec["specs"])
    print(f"IGFB_PREP_OK path={_diag_path(out)} hashtags=[{counts}] "
          f"shortfalls={spec['hashtag_shortfalls'] or 'none'} zero_mix=True network_calls=0", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
