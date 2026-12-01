#!/usr/bin/env python3
"""3-Hour CTR Auto-Rescue Doctor for CH1 (YouTube) — Stage 1 prep, report-only.

Ported from kit-source-v11.23/app/scripts/ctr_doctor.py (standby laptop kit)
into the GitHub-Actions CH1 pipeline so the daily autopilot runs it
automatically every cycle (see ch1_stage1_autorun.py). Logic is unchanged.
Real rescues need real YouTube Analytics data; the current CH1 OAuth token
only has the `youtube.upload` scope (RULE: never broadened), so until the
Owner either grants a read-only analytics scope or drops a CSV at
runtime/ch1-autopilot/analytics.json, this always reports `unknown` --
never a fabricated `ok` or `healthy`.

Watches locally-imported YouTube Analytics (the CSV the Owner drops in, parsed
by scripts/analytics_import.py into a private JSON) and, for every CH1 video
that is at least 3 hours old with a click-through rate below the rescue
threshold, writes a rescue plan the Owner can act on in YouTube Studio:

  * Thumbnail A/B  — a variant-B spec (different focal text, palette, layout)
                     to test against the live thumbnail A.
  * Title B        — an alternate English title (RULE 11: CH1 is English-only).
  * Velocity boosters — promotion checkpoints at the 60-minute and 24-hour
                     marks (community post / Shorts cross-promotion prompts).

Truth rules this module will not break:

* It never publishes, never edits a video, never calls the network. It writes
  ONE local JSON plan. Changing a live title/thumbnail is an Owner action in
  YouTube Studio; this module only prepares the rescue assets.
* No analytics file -> every video reports `unknown`, never `ok`. A missing
  input is never invented green.
* Zero-Mix: CH1 (YouTube) only. CH2 / IG / FB are out of scope here.
* RULE 11: every generated title is English-only; a non-English candidate is
  rejected, never emitted.

Usage:
    python -I -B app/scripts/ctr_doctor.py --runtime runtime
    python -I -B app/scripts/ctr_doctor.py --analytics runtime/analytics.json --once

Exit codes: 0 plan written, 1 refused/config error, 2 no analytics yet.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_CTR_DOCTOR_V1"

RESCUE_AFTER_HOURS = 3
CTR_RESCUE_THRESHOLD = 4.0  # percent; below this a 3h+ video is rescued
VELOCITY_MARKS = (60, 1440)  # minutes: 60-min and 24h boosters

# Title-B generation: swap the leading hook word for a curiosity variant while
# keeping the title English-only and within YouTube's display length.
_HOOK_SWAPS = (
    (r"^Why\b", "Why Nobody Tells You"),
    (r"^How\b", "How Nobody Explains"),
    (r"^The\b", "The Hidden"),
    (r"^I\b", "I Finally"),
    (r"^This\b", "This One"),
)
_NON_ENGLISH = re.compile(r"[^\x00-\x7F]")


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


def _read_json(path: Path) -> tuple[object | None, str]:
    if not path.is_file():
        return None, "missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError) as exc:
        return None, f"unreadable:{type(exc).__name__}"


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    if re.search(r"-00(?::?00){0,2}(?:[.,]0+)?$", text):
        return None  # Negative zero is an unknown offset, not UTC evidence.
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        return None  # Unknown timezone is not evidence of UTC publication.
    return stamp


def _as_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    # CTR is a percentage; impossible/non-finite values are not observations.
    # Keep numeric strings supported for existing imported analytics.
    return number if math.isfinite(number) and 0 <= number <= 100 else None


def make_title_b(title: str) -> str | None:
    """English-only alternate title, or None when no safe variant exists."""
    candidate = title.strip()
    if not candidate or _NON_ENGLISH.search(candidate):
        return None
    for pattern, replacement in _HOOK_SWAPS:
        if re.search(pattern, candidate):
            candidate = re.sub(pattern, replacement, candidate, count=1)
            break
    else:
        candidate = f"{candidate} (Explained)"
    candidate = candidate[:100].strip()
    if not candidate or _NON_ENGLISH.search(candidate):
        return None
    return candidate


def make_thumbnail_b(title: str) -> dict:
    """Variant-B thumbnail spec: same 1280x720 canvas, different recipe."""
    words = [w for w in re.findall(r"[A-Za-z]{3,}", title) if w.lower() not in {
        "the", "and", "for", "with", "this", "that", "from", "why", "how"}]
    focal = " ".join(words[:3]).upper() if words else "UNSEEN TRUTH"
    return {
        "canvas": "1280x720",
        "variant": "B",
        "focal_text": focal[:24],
        "palette": "high-contrast dark bg, single warm accent (differs from A)",
        "layout": "focal text left-third, face/object right-third, 3-word max",
        "rule11_english_only": True,
        "action": "upload as A/B test variant in YouTube Studio; keep A live until B wins",
    }


def rescue_plan_for(video: dict, now: datetime) -> dict:
    video_id = str(video.get("video_id") or video.get("slug") or "unknown")
    title = str(video.get("title") or "")
    published = _parse_time(video.get("published_at"))
    ctr = _as_float(video.get("ctr"))
    age_hours = None
    if published is not None:
        age_hours = (now - published).total_seconds() / 3600.0
        if age_hours < 0:
            return {"video_id": video_id, "title": title, "state": "unknown",
                    "reason": "publish_time_in_future"}

    if ctr is None or age_hours is None:
        return {"video_id": video_id, "title": title, "state": "unknown",
                "reason": "missing_ctr_or_publish_time"}
    if age_hours < RESCUE_AFTER_HOURS:
        return {"video_id": video_id, "title": title, "state": "watching",
                "age_hours": round(age_hours, 2), "ctr": ctr,
                "rescue_at_hours": RESCUE_AFTER_HOURS}
    if ctr >= CTR_RESCUE_THRESHOLD:
        return {"video_id": video_id, "title": title, "state": "healthy",
                "age_hours": round(age_hours, 2), "ctr": ctr}

    title_b = make_title_b(title)
    return {
        "video_id": video_id,
        "title": title,
        "state": "rescue",
        "age_hours": round(age_hours, 2),
        "ctr": ctr,
        "threshold": CTR_RESCUE_THRESHOLD,
        "thumbnail_ab": make_thumbnail_b(title),
        "title_b": title_b,
        "title_b_english_only": title_b is not None,
        "velocity_boosters": [
            {"at_minutes": mark,
             "action": ("community post + Shorts cross-promo" if mark == 60
                        else "re-share to community + playlist refresh")}
            for mark in VELOCITY_MARKS
        ],
        "action": "Owner applies Title B / Thumbnail B in YouTube Studio; this kit changes nothing live",
    }


def build_plan(analytics_path: Path, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    doc, state = _read_json(analytics_path)
    videos: list[dict] = []
    if isinstance(doc, list):
        videos = [v for v in doc if isinstance(v, dict)]
    elif isinstance(doc, dict):
        raw = doc.get("videos") or doc.get("rows") or []
        if isinstance(raw, list):
            videos = [v for v in raw if isinstance(v, dict)]
    plans = [rescue_plan_for(v, now) for v in videos]
    rescues = [p for p in plans if p["state"] == "rescue"]
    return {
        "schema": SCHEMA,
        "generated_utc": now.replace(microsecond=0).isoformat(),
        "pillar": "CH1",
        "analytics_state": state,
        "analytics_path": str(analytics_path),
        "videos_evaluated": len(plans),
        "rescues_needed": len(rescues),
        "threshold_ctr_percent": CTR_RESCUE_THRESHOLD,
        "rescue_after_hours": RESCUE_AFTER_HOURS,
        "plans": plans,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
        "ch1_english_only": True,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CH1 3-hour CTR auto-rescue doctor (report-only).")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--analytics", default=None,
                    help="Analytics JSON (default <runtime>/analytics.json)")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/ctr-rescue-plan.json)")
    ap.add_argument("--once", action="store_true", help="Write one plan and exit")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    for label, raw in (("runtime", args.runtime), ("analytics", args.analytics),
                       ("out", args.out)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"CTR_DOCTOR_REFUSED reason={problem} arg={label}", flush=True)
                return 1

    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    analytics = (Path(clean_path_arg(args.analytics)).expanduser()
                 if args.analytics else runtime / "analytics.json")
    out = Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / "ctr-rescue-plan.json"

    plan = build_plan(analytics)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"CTR_DOCTOR_WRITE_FAILED err={type(exc).__name__} path={_diag_path(out)}", flush=True)
        return 1

    print(f"CTR_DOCTOR_OK path={_diag_path(out)} analytics={plan['analytics_state']} "
          f"evaluated={plan['videos_evaluated']} rescues={plan['rescues_needed']} "
          f"network_calls=0 publish_authorized=False", flush=True)
    return 0 if plan["analytics_state"] == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
