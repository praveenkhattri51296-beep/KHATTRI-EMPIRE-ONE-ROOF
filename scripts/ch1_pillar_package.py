#!/usr/bin/env python3
"""3-Word Idea -> 10x Pillar Package generator — Stage 1 prep, report-only.

Ported from kit-source-v11.23/app/scripts/pillar_package.py (standby laptop
kit) into the GitHub-Actions CH1 pipeline so the daily autopilot runs it
automatically every cycle (see ch1_stage1_autorun.py). Logic is unchanged.

Takes one 3-word idea (e.g. "midnight chai mystery") and expands it into a
complete content package for every pillar (CH1, CH2, Instagram, Facebook).
Each pillar package carries 10 elements — title, hook, description, hashtags,
CTA, format, thumbnail text, pinned comment, posting window and cross-promo
note — so one idea becomes 40+ ready-to-review assets ("10x").

Truth rules this module will not break:

* Prep only. It writes ONE local JSON package. Nothing is published, nothing
  is uploaded, no network is touched.
* Zero-Mix (RULE 15): every pillar gets its OWN package. No title, hook,
  hashtag set or asset is shared across pillars. CH1 (YouTube long/short),
  CH2 (ToonBaaZi), Instagram and Facebook never borrow from each other.
* RULE 11: the CH1 package is English-only. A non-English idea is refused for
  CH1 (reported, never silently translated into a fake CH1 asset).
* The idea must be exactly 3 words. Anything else is refused, not guessed.

Usage:
    python -I -B app/scripts/pillar_package.py --idea "midnight chai mystery"
    python -I -B app/scripts/pillar_package.py --idea "midnight chai mystery" --runtime runtime

Exit codes: 0 package written, 1 refused (bad idea), 2 write failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_PILLAR_PACKAGE_V1"

PILLARS = ("CH1", "CH2", "INSTAGRAM", "FACEBOOK")

_NON_ENGLISH = re.compile(r"[^\x00-\x7F]")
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


def _title_case(words: list[str]) -> str:
    return " ".join(w.capitalize() for w in words)


def _hashtags(words: list[str], extra: list[str]) -> list[str]:
    tags: list[str] = []
    for raw in list(words) + extra:
        tag = re.sub(r"[^A-Za-z0-9_]", "", raw)
        if tag and _HASHTAG_OK.match(tag) and tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
    return [f"#{t}" for t in tags[:8]]


def _package_for(pillar: str, words: list[str]) -> dict:
    idea = " ".join(words)
    title_words = _title_case(words)
    if pillar == "CH1":
        return {
            "pillar": pillar,
            "language": "en-US",
            "rule11_english_only": True,
            "title": f"{title_words}: The Untold Story",
            "hook": f"In the next 3 seconds, {idea} changes everything you thought you knew.",
            "description": (f"{title_words} — a pure-English CH1 story. "
                            f"No dubbing, no mixing. Watch till the end for the twist."),
            "hashtags": _hashtags(words, ["UnfortunatelyHuman", "StoryTime"]),
            "cta": "Subscribe for a new story every day.",
            "format": "long 16:9 + 2 Shorts cutdowns, 1280x720 thumbnail",
            "thumbnail_text": title_words.upper()[:24],
            "pinned_comment": "Which part surprised you most? Tell me below.",
            "posting_window": "20:30 IST (CH1 slot)",
            "cross_promo": "Pin a comment linking the matching Short.",
        }
    if pillar == "CH2":
        return {
            "pillar": pillar,
            "language": "hi",
            "rule11_english_only": False,
            "title": f"{title_words} | ToonBaaZi Kahani",
            "hook": f"Ek raat, {idea} — aur phir jo hua, kisi ne nahi dekha.",
            "description": (f"{title_words} — ToonBaaZi ki ek aur dhamakedar kahani. "
                            f"CH1 se bilkul alag, sirf CH2 ke liye."),
            "hashtags": _hashtags(words, ["ToonBaaZi", "Kahani"]),
            "cta": "Subscribe karo, roz ek nayi kahani.",
            "format": "long 16:9, 1280x720 thumbnail, Hindi voice",
            "thumbnail_text": title_words.upper()[:24],
            "pinned_comment": "Agli kahani kis topic par chahiye? Comment karo.",
            "posting_window": "CH2 slot (separate from CH1)",
            "cross_promo": "CH2 community post only; never cross-post CH1 assets.",
        }
    if pillar == "INSTAGRAM":
        return {
            "pillar": pillar,
            "language": "en",
            "rule11_english_only": False,
            "title": f"{title_words} in 30 seconds",
            "hook": f"POV: {idea} just happened to you.",
            "description": f"{title_words} — the 30-second version. Full story on YouTube.",
            "hashtags": _hashtags(words, ["Reels", "Story", "Viral"]),
            "cta": "Follow for daily stories.",
            "format": "1080x1920 vertical Reel, 3-second hook, captions burned in",
            "thumbnail_text": title_words.upper()[:24],
            "pinned_comment": "Save this for later.",
            "posting_window": "peak scroll hours (IG analytics)",
            "cross_promo": "Link in bio to the CH1 long-form (separate asset).",
        }
    return {
        "pillar": pillar,
        "language": "en",
        "rule11_english_only": False,
        "title": f"{title_words} — you will not believe the ending",
        "hook": f"Nobody expected {idea}.",
        "description": f"{title_words} — a Facebook-native cut. Dual format below.",
        "hashtags": _hashtags(words, ["FacebookWatch", "Story"]),
        "cta": "Share with someone who loves stories.",
        "format": "dual-format: 1080x1920 vertical + 1200x628 landscape",
        "thumbnail_text": title_words.upper()[:24],
        "pinned_comment": "Tag a friend who needs to see this.",
        "posting_window": "FB feed peak (separate from IG)",
        "cross_promo": "FB Page story highlight; no CH1 asset reuse.",
    }


def build_package(idea: str) -> tuple[dict | None, str]:
    """Return (package, reason). package is None when the idea is refused."""
    if not isinstance(idea, str):
        return None, "input_not_text"
    if len(idea) > 200:
        return None, "input_too_long"
    words = idea.strip().split()
    if len(words) != 3:
        return None, f"idea_must_be_exactly_3_words got={len(words)}"
    if any(_NON_ENGLISH.search(w) for w in words):
        return None, "idea_not_english_only"
    packages = [_package_for(pillar, words) for pillar in PILLARS]
    elements = sum(len(p) - 3 for p in packages)  # minus pillar/language/flag keys
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "idea": " ".join(words),
        "idea_words": words,
        "pillars": list(PILLARS),
        "packages": packages,
        "assets_generated": elements,
        "multiplier": "10x",
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
        "ch1_english_only": True,
    }, "ok"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="3-word idea -> 10x pillar package (report-only).")
    ap.add_argument("--idea", required=True, help='Exactly 3 words, e.g. "midnight chai mystery"')
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/pillar-package.json)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    for label, raw in (("idea", args.idea), ("runtime", args.runtime), ("out", args.out)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"PILLAR_PACKAGE_REFUSED reason={problem} arg={label}", flush=True)
                return 1

    package, reason = build_package(args.idea)
    if package is None:
        print(f"PILLAR_PACKAGE_REFUSED reason={reason}", flush=True)
        return 1

    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    out = Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / "pillar-package.json"
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(package, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"PILLAR_PACKAGE_WRITE_FAILED err={type(exc).__name__} path={_diag_path(out)}", flush=True)
        return 2

    print(f"PILLAR_PACKAGE_OK path={_diag_path(out)} idea={package['idea']!r} "
          f"pillars={len(package['packages'])} assets={package['assets_generated']} "
          f"zero_mix=True ch1_english_only=True network_calls=0", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
