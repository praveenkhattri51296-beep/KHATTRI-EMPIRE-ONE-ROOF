#!/usr/bin/env python3
"""Fail-closed Telegram render deduplication & base-asset reuse guard.

Before ANY video can be sent to Telegram (or promoted as a fresh render),
this guard verifies across runs:
  1. `video_sha256` has never been sent or rejected previously.
  2. `(channel, script_id)` has not already been sent with the same
     `base_assets_fingerprint` and `neural_upgrade_fingerprint`.
  3. The exact same `base_assets_fingerprint` (same base keyframe images)
     is NOT silently reused without new script/art or upgraded neural assets.

Stdlib-only, atomic JSON persistence, zero secrets.
"""
from __future__ import annotations

import re

import argparse
import hashlib
import json
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_PATH = ROOT / "state" / "telegram-render-dedup.json"
CH2_CLIP_APPROVALS_PATH = ROOT / "state" / "ch2-clip-approvals.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_obj(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_state(state_path: Path = DEFAULT_STATE_PATH) -> dict[str, Any]:
    if state_path.is_file():
        try:
            doc = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                doc.setdefault("version", 1)
                doc.setdefault("sent_renders", [])
                doc.setdefault("blocked_attempts", [])
                doc.setdefault("rejected_video_sha256s", [])
                return doc
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "version": 1,
        "sent_renders": [],
        "blocked_attempts": [],
        "rejected_video_sha256s": [],
    }


def save_state(state: dict[str, Any], state_path: Path = DEFAULT_STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    # Cap history safely so state stays small
    if len(state.get("blocked_attempts") or []) > 50:
        state["blocked_attempts"] = state["blocked_attempts"][-50:]
    if len(state.get("sent_renders") or []) > 200:
        state["sent_renders"] = state["sent_renders"][-200:]
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    tmp.replace(state_path)


def _ch2_fingerprints(episode_dir: Path) -> dict[str, Any]:
    ep_id = episode_dir.name
    cues_path = episode_dir / "active-dialogue-cues.json"
    plan_path = episode_dir / "active-animatic-plan.json"
    sel_path = episode_dir / "generated-concepts" / "char-trio-v4-owner-selection.json"

    script_parts: dict[str, str] = {"episode_id": ep_id}
    if cues_path.is_file():
        script_parts["cues_sha256"] = sha256_file(cues_path)
    if plan_path.is_file():
        script_parts["plan_sha256"] = sha256_file(plan_path)
    script_sha256 = _sha256_obj(script_parts)

    base_asset_ids: list[str] = []
    base_asset_rows: list[dict[str, str]] = []
    if sel_path.is_file():
        try:
            sel = json.loads(sel_path.read_text(encoding="utf-8"))
            tc = (sel.get("selected_branding") or {}).get("ep01_title_card")
            rows = ([tc] if isinstance(tc, dict) else []) + list(sel.get("selected_keyframes") or [])
            for r in rows:
                rel = str(r.get("path") or "")
                if not rel:
                    continue
                base_asset_ids.append(rel)
                p = ROOT / rel
                fsha = sha256_file(p) if p.is_file() else str(r.get("sha256") or "missing")
                base_asset_rows.append({"path": rel, "sha256": fsha})
        except (OSError, json.JSONDecodeError):
            pass

    anim_rows: list[dict[str, str]] = []
    anim_dir = episode_dir / "animated-cues"
    if anim_dir.is_dir():
        for mp4 in sorted(anim_dir.glob("*.mp4")):
            if mp4.stat().st_size > 1024:
                anim_rows.append({"name": mp4.name, "sha256": sha256_file(mp4)})

    voice_rows: list[dict[str, str]] = []
    voice_dir = episode_dir / "voice-cues"
    if voice_dir.is_dir():
        for vf in sorted(voice_dir.iterdir()):
            if vf.is_file() and vf.suffix.lower() in {".wav", ".mp3", ".m4a"} and vf.stat().st_size > 0:
                voice_rows.append({"name": vf.name, "sha256": sha256_file(vf)})

    return {
        "script_id": f"{ep_id}:{script_sha256[:12]}",
        "script_sha256": script_sha256,
        "base_asset_ids": sorted(base_asset_ids),
        "base_assets_count": len(base_asset_rows),
        "base_assets_fingerprint": _sha256_obj(sorted(base_asset_rows, key=lambda x: x["path"])),
        "neural_cues_count": len(anim_rows),
        "voice_cues_count": len(voice_rows),
        "neural_upgrade_fingerprint": _sha256_obj({"anim": anim_rows, "voice": voice_rows}),
    }


_POSITIONAL_PLACEHOLDER_RE = re.compile(r"^shot[_\- ]?\d+$", re.IGNORECASE)


def _is_positional_placeholder(value: str) -> bool:
    """True for shot_0 / shot-1 / SHOT 2: a slot index, never an image name."""
    return bool(_POSITIONAL_PLACEHOLDER_RE.match(value.strip()))


def _draft_fingerprints(draft_path: Path, channel: str) -> dict[str, Any]:
    doc = json.loads(draft_path.read_text(encoding="utf-8")) if draft_path.is_file() else {}
    topic_id = str(doc.get("topic_id") or doc.get("id") or draft_path.stem)
    shots = doc.get("shots") or doc.get("frames") or []
    # A draft's shots usually name no image at all: the autopilot carries the beat
    # and the caption, and the still is chosen at render time. Indexing those as
    # "shot_0" made every such draft share one base assets fingerprint and one
    # neural fingerprint, so the second topic ever drafted was refused forever as
    # "same_base_image_reuse_blocked". That is not a duplicate render, it is the
    # absence of any image identity, so absence must never be treated as a match.
    asset_ids = []
    unnamed_shot_count = 0
    shot_text_rows = []
    for idx, sh in enumerate(shots):
        if isinstance(sh, dict):
            named = sh.get("image") or sh.get("image_prompt") or sh.get("asset") or sh.get("asset_id")
            # An index like "shot_0" names a position, not an image. Treating it
            # as an identity gave every unnamed draft the same fingerprint and
            # made the base-image reuse check fire on renders that shared no
            # picture at all.
            if named and not _is_positional_placeholder(str(named)):
                asset_ids.append(str(named))
            else:
                unnamed_shot_count += 1
            # The caption/beat text is content, not a placeholder, and it is what
            # actually differs between two topics.
            text = str(sh.get("caption") or sh.get("beat") or "")
            media = str(sh.get("image") or sh.get("sha256") or "")
            shot_text_rows.append({"i": idx, "text": text, "media": media})
        else:
            asset_ids.append(str(sh))
    has_asset_identity = bool(asset_ids)
    script_source = {
        "channel": channel,
        "topic_id": topic_id,
        "title": doc.get("title") or doc.get("hook") or "",
        "narration": doc.get("narration") or doc.get("script") or "",
        "caption": doc.get("caption") or "",
        "source_url": doc.get("source_url") or "",
        "shots": shot_text_rows,
    }
    script_sha = _sha256_obj(script_source)
    return {
        "script_id": f"{topic_id}:{script_sha[:12]}",
        "script_sha256": script_sha,
        "base_asset_ids": asset_ids,
        "base_assets_count": len(asset_ids),
        "base_assets_fingerprint": _sha256_obj(asset_ids),
        "neural_cues_count": 0,
        "voice_cues_count": 0,
        "neural_upgrade_fingerprint": _sha256_obj({"channel": channel, "neural": False}),
        # A draft with no named image has no image identity to compare. Callers
        # must not read that as "matches every other draft".
        # Always present. compute_fingerprints used to default this to True for
        # every fingerprint shape that did not set it, so "no image identity" was
        # read as "identity known and equal", and the untouched shot_0 placeholder
        # then matched every later draft. CH1 refused its own second topic for
        # nine days behind that default. Absence of a claim is not a claim.
        "has_asset_identity": has_asset_identity,
        "unidentified_shots": unnamed_shot_count,
    }


def compute_fingerprints(
    *,
    channel: str,
    video_path: Path | None = None,
    episode_dir: Path | None = None,
    draft_path: Path | None = None,
) -> dict[str, Any]:
    if episode_dir is not None and episode_dir.is_dir():
        fp = _ch2_fingerprints(episode_dir)
    elif draft_path is not None and draft_path.is_file():
        fp = _draft_fingerprints(draft_path, channel)
    else:
        fp = {
            "script_id": f"{channel}:unknown",
            "script_sha256": _sha256_obj({"channel": channel}),
            "base_asset_ids": [],
            "base_assets_count": 0,
            "base_assets_fingerprint": _sha256_obj([]),
            "neural_cues_count": 0,
            "voice_cues_count": 0,
            "neural_upgrade_fingerprint": _sha256_obj({}),
        }
    fp["channel"] = channel.lower()
    fp["video_sha256"] = sha256_file(video_path) if (video_path and video_path.is_file()) else ""
    return fp


def _rejected_ch2_hashes(clip_approvals_path: Path = CH2_CLIP_APPROVALS_PATH) -> set[str]:
    if not clip_approvals_path.is_file():
        return set()
    try:
        doc = json.loads(clip_approvals_path.read_text(encoding="utf-8"))
        reqs = doc.get("requests") or {}
        return {
            sha
            for sha, rec in reqs.items()
            if isinstance(rec, dict) and rec.get("status") in ("rejected", "superseded")
        }
    except (OSError, json.JSONDecodeError):
        return set()


def check_render_eligibility(
    *,
    channel: str,
    video_path: Path | None = None,
    episode_dir: Path | None = None,
    draft_path: Path | None = None,
    state_path: Path = DEFAULT_STATE_PATH,
    clip_approvals_path: Path = CH2_CLIP_APPROVALS_PATH,
    record_blocked: bool = True,
) -> dict[str, Any]:
    """Fail-closed duplicate video SHA-256, script ID, and base-image reuse check."""
    fp = compute_fingerprints(
        channel=channel,
        video_path=video_path,
        episode_dir=episode_dir,
        draft_path=draft_path,
    )
    state = load_state(state_path)
    video_sha = fp["video_sha256"]
    ch = fp["channel"]
    script_id = fp["script_id"]
    base_fp = fp["base_assets_fingerprint"]
    neural_fp = fp["neural_upgrade_fingerprint"]

    rejected_set = set(state.get("rejected_video_sha256s") or []) | _rejected_ch2_hashes(clip_approvals_path)
    # Only renders that actually passed are prior art. A REJECTED sample that was
    # never sent must not block the next attempt: the whole point of rejecting a
    # sample is to render again. Filtering here also un-blocks episodes that were
    # stuck on a rejected baseline, without deleting the audit history.
    sent_rows = [
        r for r in (state.get("sent_renders") or [])
        if isinstance(r, dict) and str(r.get("quality_verdict") or "").upper().startswith("PASS")
    ]

    # Fingerprints only describe a real image set. A draft that names no image has
    # nothing to compare, and treating its empty set (or its placeholder) as an
    # equality made every unnamed-image draft look like a re-render of every other.
    asset_identity_is_known = bool(fp.get("has_asset_identity", True))

    block_reason: str | None = None
    matched_entry: dict[str, Any] | None = None

    if video_sha and video_sha in rejected_set:
        block_reason = "rejected_video_sha256_blocked"
    elif video_sha and any(r.get("video_sha256") == video_sha for r in sent_rows):
        block_reason = "duplicate_video_sha256"
        matched_entry = next(r for r in sent_rows if r.get("video_sha256") == video_sha)
    else:
        for r in sent_rows:
            if r.get("channel") != ch:
                continue
            same_script = r.get("script_id") == script_id
            # Without a known image set there is no base reuse to prove. Compare
            # scripts only, so a genuinely repeated script still blocks.
            same_base = asset_identity_is_known and r.get("base_assets_fingerprint") == base_fp
            same_neural = asset_identity_is_known and r.get("neural_upgrade_fingerprint") == neural_fp
            if same_script and (not asset_identity_is_known or (same_base and same_neural)):
                block_reason = "duplicate_script_and_base_image_reuse"
                matched_entry = r
                break
            # The same absence rule as the branch above. This line used to run
            # without the asset_identity_is_known guard, so a draft that named no
            # image at all still matched a real prior render on an empty set.
            if asset_identity_is_known and same_base and same_neural:
                block_reason = "same_base_image_reuse_blocked"
                matched_entry = r
                break

    if block_reason:
        if record_blocked:
            state.setdefault("blocked_attempts", []).append(
                {
                    "blocked_at_utc": datetime.now(timezone.utc).isoformat(),
                    "reason": block_reason,
                    "channel": ch,
                    "script_id": script_id,
                    "video_sha256": video_sha,
                    "base_assets_fingerprint": base_fp,
                }
            )
            save_state(state, state_path)
        return {
            "schema": "TELEGRAM_RENDER_DEDUP_V1",
            "ok": False,
            "eligible": False,
            "reason": block_reason,
            "fingerprints": fp,
            "matched_prior_render": matched_entry,
        }

    return {
        "schema": "TELEGRAM_RENDER_DEDUP_V1",
        "ok": True,
        "eligible": True,
        "reason": "unique_fresh_render",
        "fingerprints": fp,
    }


def record_sent_render(
    *,
    channel: str,
    video_path: Path | None = None,
    episode_dir: Path | None = None,
    draft_path: Path | None = None,
    quality_verdict: str = "PASS",
    state_path: Path = DEFAULT_STATE_PATH,
) -> dict[str, Any]:
    fp = compute_fingerprints(
        channel=channel,
        video_path=video_path,
        episode_dir=episode_dir,
        draft_path=draft_path,
    )
    state = load_state(state_path)
    entry = {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "channel": fp["channel"],
        "script_id": fp["script_id"],
        "script_sha256": fp["script_sha256"],
        "video_sha256": fp["video_sha256"],
        "base_assets_fingerprint": fp["base_assets_fingerprint"],
        "base_assets_count": fp["base_assets_count"],
        "neural_upgrade_fingerprint": fp["neural_upgrade_fingerprint"],
        "neural_cues_count": fp["neural_cues_count"],
        "voice_cues_count": fp["voice_cues_count"],
        "quality_verdict": quality_verdict,
    }
    state.setdefault("sent_renders", []).append(entry)
    save_state(state, state_path)
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Telegram render deduplication & base-image reuse guard")
    parser.add_argument("--channel", default="ch2")
    parser.add_argument("--video", type=Path, default=None)
    parser.add_argument("--episode-dir", type=Path, default=None)
    parser.add_argument("--draft", type=Path, default=None)
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--quality-verdict", default="PASS")
    args = parser.parse_args(argv)

    if args.record:
        res = record_sent_render(
            channel=args.channel,
            video_path=args.video,
            episode_dir=args.episode_dir,
            draft_path=args.draft,
            quality_verdict=args.quality_verdict,
            state_path=args.state_file,
        )
        print(json.dumps({"ok": True, "recorded": res}, indent=2))
        return 0

    res = check_render_eligibility(
        channel=args.channel,
        video_path=args.video,
        episode_dir=args.episode_dir,
        draft_path=args.draft,
        state_path=args.state_file,
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
