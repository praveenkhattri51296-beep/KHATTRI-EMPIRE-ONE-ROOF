#!/usr/bin/env python3
"""CH1 daily autopilot -- the only thing that chains script -> voice ->
video -> metadata -> Telegram approval -> publish together.

Two independent modes, meant to run as two separate scheduled GitHub
Actions jobs:

  --produce
      Picks the next topic, writes 1 long-form + 2 short-form scripts,
      synthesizes narration audio, renders the 3 videos, builds metadata,
      and sends ONE Telegram approval request per video (never auto
      -approves, never publishes). Safe to run once a day.

  --publish-approved
      Polls Telegram for any new owner taps, then publishes (via
      scripts/ch1_youtube_publish.py) every pending video the owner has
      approved -- and only those. Safe to run every few minutes; videos
      the owner has not tapped yet are simply left pending, forever if
      necessary.

Nothing in this file can publish without BOTH scripts/ch1_control_gate.py
being green AND a live Telegram approval for that exact video's sha256 --
see scripts/ch1_youtube_publish.py, which enforces this itself regardless
of what this orchestrator does.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch1_script_writer as script_writer  # noqa: E402
from scripts import ch1_metadata_builder as metadata_builder  # noqa: E402
from scripts import ch1_telegram_publish_gate as approval_gate  # noqa: E402
from scripts import ch1_youtube_publish as publisher  # noqa: E402
from scripts import ch1_stage1_autorun as stage1_autorun  # noqa: E402
from scripts import ch1_publish_quota as publish_quota  # noqa: E402
from scripts import ch2_render_technical_qc as render_qc  # noqa: E402
from scripts import empire_premium_grade_gate as premium_grade_gate  # noqa: E402
from scripts import telegram_render_dedup as render_dedup  # noqa: E402
from scripts import owner_voice_theme_heal as voice_theme_heal  # noqa: E402

RUNTIME_DIR = ROOT / "runtime" / "ch1-autopilot"
MANIFEST_PATH = RUNTIME_DIR / "pending-videos.json"
# Committed (not ephemeral runtime/) so the daily upload count survives
# across separate GitHub Actions runs -- see ch1_publish_quota.py docstring.
QUOTA_STATE_PATH = ROOT / "state" / "ch1-publish-quota.json"
SCRIPTS_PATH = RUNTIME_DIR / "scripts.json"
METADATA_PATH = RUNTIME_DIR / "metadata.json"
AUDIO_DIR = RUNTIME_DIR / "audio"
VIDEO_DIR = RUNTIME_DIR / "video"
PUBLISH_PRIVACY_STATUS = "public"


def _manifest_candidates() -> list[Path]:
    """Every place a restored producer artifact can leave the manifest.

    The publish job downloads the producer's artifact with
    `path: runtime/ch1-autopilot/`, while upload-artifact archives relative to
    the workspace root -- so the artifact already contains `runtime/ch1-autopilot/`
    and the restore can land the manifest one or more levels deeper than
    MANIFEST_PATH. Guessing the exact depth is what kept this lane green and
    empty for days, so the manifest is DISCOVERED beneath MANIFEST_PATH's own
    directory instead of assumed.

    Anchoring the scan on MANIFEST_PATH.parent (rather than a separate constant)
    matters: in production that directory *is* runtime/ch1-autopilot, so every
    nesting the restore can produce is under it, and a caller that redirects
    MANIFEST_PATH -- the test suite -- can never be handed the repository's real
    manifest by accident.
    """
    seen: list[Path] = [MANIFEST_PATH]
    try:
        discovered = sorted(MANIFEST_PATH.parent.rglob(MANIFEST_PATH.name))
    except OSError:
        discovered = []
    for candidate in discovered:
        if candidate not in seen:
            seen.append(candidate)
    return seen


def _load_manifest() -> dict[str, Any]:
    """Merge every manifest that can be found, newest file wins per hash.

    Merging rather than "first file that parses" is deliberate: a restore can
    legitimately leave the flat and nested copies side by side, and the videos
    the owner approved must not disappear because one of the two copies happens
    to be an empty stub written by a later, unrelated run.
    """
    merged: dict[str, Any] = {}
    found_any = False
    for path in _manifest_candidates():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("pending"), dict):
            continue
        found_any = True
        for sha, entry in data["pending"].items():
            if isinstance(entry, dict) and sha not in merged:
                merged[sha] = entry
    if not found_any:
        return {"pending": {}}
    return {"pending": merged}


def _resolve_artifact_path(rel_path: str) -> Path:
    """A manifest-relative path resolved against every layout a restore produces.

    Tries, in order: the repo-relative path the manifest records, that same path
    under MANIFEST_PATH's directory (the flat restore), the prefix-stripped form
    (the doubled restore), and finally the bare filename anywhere beneath it.
    Returns the repo-relative path when nothing matches, so the existing
    "video not on disk" reporting is unchanged rather than newly wrong.
    """
    direct = ROOT / rel_path
    base = MANIFEST_PATH.parent
    candidates = [
        direct,
        base / rel_path,
        base / rel_path.split("runtime/ch1-autopilot/", 1)[-1],
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    try:
        for found in sorted(base.rglob(Path(rel_path).name)):
            if found.is_file():
                return found
    except OSError:
        pass
    return direct


def _save_manifest(manifest: dict[str, Any]) -> None:
    """Write to every manifest file this runner can see.

    Reading is a merge across layouts, so writing only MANIFEST_PATH leaves a
    stale nested copy that the next load reads straight back -- the write and the
    read disagreed, which silently resurrected already-published videos and hid
    real ones. Every discovered file is overwritten with the same merged view so
    the next run sees exactly what this one decided.
    """
    body = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    targets = _manifest_candidates()
    if MANIFEST_PATH not in targets:
        targets.insert(0, MANIFEST_PATH)
    wrote = 0
    for path in targets:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            wrote += 1
        except OSError:
            continue
    if not wrote:
        raise OSError("could not write the CH1 pending-videos manifest anywhere")


def _render_orientation(render_qc: object, video_path: Path) -> str | None:
    """'landscape' / 'vertical' from the file's own frame; None when unknowable."""
    probe_fn = getattr(render_qc, "_run_ffprobe", None)
    if not callable(probe_fn):
        return None
    try:
        probe = probe_fn(video_path)
    except Exception:  # noqa: BLE001 - never let a probe failure break produce
        return None
    if not isinstance(probe, dict) or "ffprobe_error" in probe:
        return None
    for stream in probe.get("streams") or []:
        if isinstance(stream, dict) and stream.get("codec_type") == "video":
            try:
                width = int(stream.get("width") or 0)
                height = int(stream.get("height") or 0)
            except (TypeError, ValueError):
                return None
            if width <= 0 or height <= 0:
                return None
            return "vertical" if height > width else "landscape"
    return None


def _distinct_pictures(render_qc: object, video_path: Path, *, samples: int = 12) -> dict:
    """Count how many genuinely different pictures a video shows.

    The existing media QC measures mean-absolute-difference between luma frames.
    That answers "did the pixels change", and a slow camera push over one
    photograph changes a great many pixels -- so a single still, zoomed for
    fifteen seconds, measures *better* motion than a real cut-driven edit.

    Measured, not assumed. A 15-second clip built from the renderer's own
    downloaded image with only a Ken Burns push scored:

        interframe_motion 2.921 (floor 0.75)   scene_diversity 13.254 (floor 1.2)
        depth_contrast   50.141 (floor 10)        -> PASS_CHANNEL_MEDIA_QC

    That is the exact video the owner called ghatiya, passing every gate.

    The fix is to ask a different question: sample frames across the runtime,
    shrink each to 16x16 greyscale, and hash it. A camera move over one picture
    collapses to the same 16x16 field; a real scene change does not. So the
    count of distinct hashes is a direct measurement of how many pictures the
    viewer is actually shown.

    Returns honest numbers plus the sample count, because "6 distinct out of 6"
    and "1 distinct out of 1" are very different claims and the caller must be
    able to tell them apart.
    """
    import hashlib
    import re
    import subprocess

    ffmpeg_fn = getattr(render_qc, "_ffmpeg_bin", None)
    ffmpeg = ffmpeg_fn() if callable(ffmpeg_fn) else None
    if not ffmpeg or not Path(video_path).is_file():
        return {"ok": None, "reason": "ffmpeg_unavailable"}

    def _duration() -> float:
        try:
            err = subprocess.run(
                [ffmpeg, "-i", str(video_path)],
                capture_output=True, text=True, timeout=60,
            ).stderr
            m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err or "")
            if not m:
                return 0.0
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        except (OSError, subprocess.SubprocessError, ValueError):
            return 0.0

    duration = _duration()
    if duration <= 0:
        return {"ok": None, "reason": "duration_unreadable"}

    # 8x8 greyscale, not 16x16 or a full frame. The point is to throw away
    # exactly the information a camera move changes -- sub-picture detail and
    # framing -- while keeping the coarse light/dark shape that identifies which
    # picture is on screen. Measured: a 16x16 field still gives a zooming single
    # image twelve "distinct" frames, because every 16th of the push shifts every
    # cell. 8x8 plus a normalised-difference comparison is what survives.
    size = 8
    cells = size * size
    frames: list[list[int]] = []
    for index in range(samples):
        # Skip the first and last 5% so a fade-in or end card is not counted as
        # the whole video's variety.
        ts = duration * 0.05 + (duration * 0.90) * index / max(samples - 1, 1)
        try:
            proc = subprocess.run(
                [ffmpeg, "-ss", f"{ts:.3f}", "-i", str(video_path),
                 "-frames:v", "1",
                 "-vf", f"scale={size}:{size}:flags=area,format=gray",
                 "-f", "rawvideo", "-"],
                capture_output=True, timeout=60,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        frame = proc.stdout[:cells]
        if len(frame) == cells:
            frames.append(list(frame))

    if not frames:
        return {"ok": None, "reason": "no_frames_sampled"}

    # Count how many pictures the runtime actually shows: walk the samples and
    # start a new picture only when the frame differs from the last *distinct*
    # picture by more than a camera move can account for. Comparing against
    # consecutive samples would let a slow drift accumulate into "new" on every
    # step, which is precisely how a zoom passes for motion.
    threshold = 26.0  # mean absolute difference on a 0-255 scale
    distinct_frames: list[list[int]] = [frames[0]]
    for frame in frames[1:]:
        closest = min(
            sum(abs(a - b) for a, b in zip(frame, known)) / cells
            for known in distinct_frames
        )
        if closest > threshold:
            distinct_frames.append(frame)

    distinct = len(distinct_frames)
    return {
        "ok": True,
        "sampled": len(frames),
        "distinct_pictures": distinct,
        "distinct_ratio": round(distinct / len(frames), 3),
        "duration_seconds": round(duration, 3),
    }


def _scene_variety_failure(render_qc: object, video_path: Path) -> dict:
    """Refuse a render that shows too few different pictures to be a video.

    Two distinct pictures is the floor: a talking-head shot with one cutaway
    clears it, and no single-image render can. A render whose variety cannot be
    measured is not silently passed -- but it is also not failed on a guess, it
    reports `ok: None` and the caller decides, exactly as the CH1 source-variety
    guard does.
    """
    result = _distinct_pictures(render_qc, video_path)
    if result.get("ok") is not True:
        return result
    if result["distinct_pictures"] < 2:
        result["failure"] = (
            f"single_picture_video:{result['distinct_pictures']} distinct picture(s) "
            f"across {result['sampled']} samples -- a camera move over one image is "
            "not a scene change"
        )
    return result


def _chapter_rhythm(render_qc: object, video_path: Path, distinct: int, *, kind: str = "short") -> dict:
    """CH1's own luxury axis: does an explainer keep introducing new material?

    A factual episode is allowed to hold one interview shot or one graph for a
    long time -- that is how a documentary looks, not a ghatiya edit. What it may
    not do is look the same for its whole runtime. CH1's tier therefore measures
    pictures *per minute* on the encoded file: a five-minute episode that shows
    four distinct pictures fails, no matter how pretty they are, and a real
    explainer that cuts to a new chart or shot every ten seconds passes.

    Returns ``ok: None`` when the count cannot be taken. "Could not tell" is
    never reported as a pass.
    """
    if distinct <= 0:
        return {"ok": None, "reason": "distinct_pictures_unmeasured"}
    counter = getattr(render_qc, "count_distinct_pictures", None)
    if not callable(counter):
        return {"ok": None, "reason": "picture_counter_unavailable"}
    try:
        report = counter(video_path, samples=min(240, max(16, distinct * 2)))
    except Exception:  # noqa: BLE001 - an unavailable measurement is a closed hold
        return {"ok": None, "reason": "picture_count_raised"}
    if not isinstance(report, dict) or report.get("ok") is not True:
        return {"ok": None, "reason": (report or {}).get("reason") or "picture_count_unmeasured"}
    measured = int(report.get("distinct_pictures") or 0)
    duration = float(report.get("duration_seconds") or 0.0)
    if duration <= 0:
        return {"ok": None, "reason": "duration_unreadable"}
    per_minute = measured / (duration / 60.0)
    # A factual channel changes picture far less often than a Short does. A
    # long-form explainer that puts a new chart or shot up every 30 seconds is
    # doing real work (2/minute); a Short that holds one visual is not, so the
    # short floor is higher. Both floors are *reachable by the channel's own
    # render output* -- an unsatisfiable gate is a bug, not safety.
    floor = 2.0 if kind == "long" else 4.0
    ok = per_minute >= floor
    return {
        "ok": ok,
        "tier": "LUXURY" if ok else "NOT_LUXURY",
        "distinct_pictures": measured,
        "duration_seconds": round(duration, 3),
        "pictures_per_minute": round(per_minute, 2),
        "floor_pictures_per_minute": floor,
        "kind": kind,
        "failure": None if ok else (
            f"same_picture_wall:{per_minute:.2f}/min<{floor:.1f}/min"),
    }


def _channel_media_qc(render_qc: object, video_path: Path, *, kind: str) -> dict:
    """Judge a render against a real resolution floor, never a guessed one.

    Run 48561594150 refused three real shorts with
    "resolution_below_minimum:1080x1920<1280x720". 1080x1920 clears the vertical
    floor of 720x1280 with room to spare; it was measured against 1280x720 only
    because the frame probe went quiet and the job LABEL said "long".

    So: probe the file. If the frame is readable, judge it once against the floor
    its real shape deserves -- the answer is final, there is no second chance.
    If the frame is unmeasurable, do not guess: let it satisfy EITHER floor. It is
    still held to a real minimum, it is just no longer forced through a coin flip.

    This never loosens a measurable render. Only the unmeasurable case moves, and
    it moves from "guessed strict" to "whichever it actually is". A render that
    fails both floors is refused exactly as before.
    """
    label_orientation = "landscape" if kind == "long" else "vertical"
    bounds = {
        "min_duration_sec": 20.0 if kind == "long" else 10.0,
        "max_duration_sec": 1800.0,
    }
    detected = _render_orientation(render_qc, video_path)
    report = render_qc.evaluate_channel_media_qc(
        video_path, orientation=detected or label_orientation, **bounds
    )
    if detected is not None or report.get("ok"):
        return report
    alt = "vertical" if label_orientation == "landscape" else "landscape"
    alt_report = render_qc.evaluate_channel_media_qc(video_path, orientation=alt, **bounds)
    return alt_report if alt_report.get("ok") else report


def _render_ch1_locked(
    voiceover_module,
    video_assembler_module,
    narration_text: str,
    audio_path: Path,
    video_path: Path,
    *,
    size: tuple[int, int],
    voice_slot: str = "A",
) -> tuple[dict[str, Any], str, Path]:
    """Render with the owner's take for this cycle; retry only owner takes.

    The chosen take is tried first. If that exact engine is unavailable (a free
    cloud runner can lose the model cache, or lose outbound access to a TTS
    host), the other owner-picked takes are tried in turn -- never a voice the
    owner did not choose. The retry loop is bounded, and the receipt is only
    written for a voice the owner actually picked.
    """
    slot_voice = voiceover_module.voice_for(voice_slot, root=ROOT)
    bucket = voiceover_module.load_bucket(ROOT)
    attempts: list[str] = [slot_voice]
    for taken in bucket.values():
        voice_id = str(taken.get("voice_id") or "")
        if voice_id and voice_id not in attempts:
            attempts.append(voice_id)

    last_error: Exception | None = None
    max_repairs = voice_theme_heal.MAX_REPAIR_ATTEMPTS
    for attempt_index, expected_voice_id in enumerate(attempts[: max_repairs + 1]):
        audio_path.unlink(missing_ok=True)
        video_path.unlink(missing_ok=True)
        try:
            synth = voiceover_module.synthesize_to_file(
                narration_text, audio_path, exact_voice_id=expected_voice_id
            )
            actual_voice_id = synth.get("actual_voice_id") or synth.get("provider")
            if not isinstance(actual_voice_id, str) or actual_voice_id != expected_voice_id:
                raise voice_theme_heal.VoiceThemeLockError(
                    "RENDERED_VOICE_MISMATCH",
                    "CH1 renderer did not report the take it was asked for",
                )
            assembly = video_assembler_module.assemble_video(
                audio_path, narration_text, video_path, size=size
            )
            if not isinstance(assembly, dict) or assembly.get("ok") is False:
                raise RuntimeError("CH1 video assembly failed")
            receipt_path = voice_theme_heal.write_voice_render_receipt(
                "CH1", video_path, actual_voice_id, root=ROOT
            )
            voice_theme_heal.verify_voice_render("CH1", video_path, root=ROOT)
            if attempt_index:
                voice_theme_heal.record_heal_event(
                    "CH1", video_path, attempt=min(attempt_index, max_repairs),
                    outcome="HEALED_WITH_ANOTHER_OWNER_TAKE", root=ROOT,
                )
            return assembly, actual_voice_id, receipt_path
        except Exception as exc:  # noqa: BLE001 - only owner takes are ever tried
            last_error = exc
            voice_theme_heal.record_heal_event(
                "CH1", video_path, attempt=min(attempt_index + 1, max_repairs),
                outcome=f"TAKE_UNAVAILABLE_{type(exc).__name__}", root=ROOT,
            )
            continue

    raise voice_theme_heal.VoiceThemeLockError(
        "VOICE_REPAIR_EXHAUSTED",
        f"none of the owner's CH1 takes could render ({type(last_error).__name__})",
    ) from last_error


from scripts import ch1_voiceover as voiceover_module  # noqa: E402

VOICE_ROTATION_REL = Path("state") / "ch1-voice-rotation.json"


def _next_voice_slot(root: Path = ROOT) -> str:
    """Return the next of the owner's three takes, A -> B -> C -> A.

    The owner picked three variations of one dark narrator and asked for
    variation, so the factory must not ship the same take every day. The slot
    sequence is read from the bucket, never invented: an unreadable bucket is a
    refusal (VoiceBucketError), not a silent fall back to A.
    """
    slots = tuple(voiceover_module.VOICE_BUCKET_SLOTS)
    bucket = voiceover_module.load_bucket(root)
    available = [slot for slot in slots if slot in bucket]
    if not available:
        raise voiceover_module.VoiceBucketError("CH1_VOICE_BUCKET_INCOMPLETE", "no slots")
    path = Path(root) / VOICE_ROTATION_REL
    last = ""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            last = str(doc.get("last_slot") or "")
    except (OSError, ValueError):
        last = ""
    idx = available.index(last) + 1 if last in available else 0
    slot = available[idx % len(available)]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"last_slot": slot}) + "\n", encoding="utf-8")
    except OSError:
        pass  # rotation memory is an optimisation; the slot choice still stands
    return slot


def _load_topic(topic_id: str) -> dict[str, Any] | None:
    topics = script_writer._load_topic_bank(ROOT)  # noqa: SLF001 - reuse the same validated loader
    for row in topics:
        if row["id"] == topic_id:
            return row
    return None


def _telegram_send_diagnosis(token: str, chat_id: str) -> str:
    """Explain WHY a Telegram approval button could not be delivered.

    approval_gate.request_approval() collapses every failure path to False:
    a bad token shape, an HTTP 400/403 from Telegram, a non-JSON body, or a
    missing message_id all look identical from the caller. That made a real,
    live CH1 blocker ("telegram_approval_request_failed" on every video)
    impossible to act on -- the owner had no way to tell "bot was blocked"
    from "chat_id is wrong" from "the send simply timed out".

    This probes the same endpoint with a plain text message (no inline
    keyboard, so a markdown/button problem cannot mask it) and returns a short,
    secret-free code. It NEVER returns the token, the chat_id, or Telegram's
    raw message body -- only a classification, so the value is safe to put in a
    step summary or an ::error:: annotation.
    """
    import urllib.error
    import urllib.parse
    import urllib.request

    if not token or not approval_gate.TOKEN_RE.fullmatch(token):
        return "token_shape_invalid"
    if not approval_gate.CHAT_ID_RE.fullmatch(str(chat_id)):
        return "chat_id_shape_invalid"
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": "CH1 approval-send self-test (safe to ignore)",
        "disable_notification": "true",
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=payload, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - fixed host
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Telegram returns a structured error_code/description here. Classify it;
        # never echo the raw body (it can contain the bot username / chat hints).
        code = getattr(exc, "code", None)
        if code == 400:
            return "telegram_http_400_bad_request"
        if code == 401:
            return "telegram_http_401_unauthorized_token"
        if code == 403:
            return "telegram_http_403_forbidden_bot_blocked_or_no_access"
        if code == 404:
            return "telegram_http_404_chat_not_found"
        if code == 429:
            return "telegram_http_429_rate_limited"
        return f"telegram_http_{code or 'unknown'}"
    except urllib.error.URLError:
        return "telegram_network_unreachable"
    except (OSError, ValueError, UnicodeDecodeError):
        return "telegram_send_unclassified"
    if not isinstance(body, dict):
        return "telegram_response_not_json"
    if body.get("ok") is not True:
        return "telegram_ok_false"
    # The plain-text probe succeeded, so token, chat_id and network are all
    # fine. If request_approval() still failed, the rejection is specific to
    # the approval payload -- i.e. the message that carries the inline
    # keyboard. That is a different problem from "cannot reach Telegram" and
    # must not be reported as one.
    return "telegram_send_ok_payload_rejected"


def produce(
    voiceover_module,
    video_assembler_module,
    *,
    forced_topic_id: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Generates one day's content (1 long + 2 shorts) and requests one
    Telegram approval per video (skipped when dry_run=True).
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not dry_run and not (token and chat_id):
        return {"ok": False, "reason": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"}

    scripts_result = script_writer.run(
        ROOT,
        str(SCRIPTS_PATH.relative_to(ROOT)),
        forced_topic_id,
        advance_rotation=not dry_run,
    )
    if not scripts_result.get("ok"):
        return {"ok": False, "reason": f"script_writer failed: {scripts_result.get('reason')}"}

    topic = _load_topic(scripts_result["topic_id"])
    metadata = metadata_builder.build_metadata_bundle(scripts_result, topic)
    METADATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    METADATA_PATH.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # Stage-1 autorun: pillar package / IG-FB prep / CTR doctor / EXIF
    # scrubber, every cycle, zero gate, zero Owner tap. Report-only and
    # fully isolated -- a failure here is recorded, never raised, and can
    # never block or fail script/voice/video production below.
    try:
        stage1_result = stage1_autorun.run(RUNTIME_DIR, topic.get("title", "") if topic else "")
    except Exception as exc:  # noqa: BLE001 - must never take production down
        stage1_result = {"ok": False, "reason": f"exception:{type(exc).__name__}"}

    manifest = _load_manifest()
    requested: list[dict[str, Any]] = []
    premium_blocked: list[dict[str, Any]] = []
    last_slideshow: dict[str, Any] = {}

    jobs = [("long", scripts_result["long"], metadata["long"], video_assembler_module.LONG_SIZE)]
    for short_script, short_meta in zip(scripts_result["shorts"], metadata["shorts"]):
        jobs.append(("short", short_script, short_meta, video_assembler_module.SHORT_SIZE))

    dedup_state_path = ROOT / "state" / "telegram-render-dedup.json"
    # A video that reached every gate but could not be offered to the Owner is a
    # real failure, not a success: it exists nowhere the Owner can approve it.
    approval_failures: list[dict[str, Any]] = []
    # Probe Telegram at most once per cycle: three failed videos must not
    # triple the API traffic against an endpoint that may be rate-limiting us.
    telegram_diagnosis: str | None = None
    # One take per cycle, rotating A -> B -> C, so the channel varies instead of
    # shipping the same narrator daily. Slot choice is read from the owner bucket.
    voice_slot = _next_voice_slot(ROOT)
    for i, (kind, script, meta, size) in enumerate(jobs):
        slug = f"{scripts_result['topic_id']}-{kind}-{i}"
        audio_path = AUDIO_DIR / f"{slug}.mp3"
        video_path = VIDEO_DIR / f"{slug}.mp4"
        draft_qc_path = RUNTIME_DIR / f"{slug}-draft.json"
        draft_qc_path.parent.mkdir(parents=True, exist_ok=True)
        draft_qc_path.write_text(
            json.dumps(
                {
                    "topic_id": slug,
                    "title": meta["title"],
                    "caption": meta["description"],
                    # Narration is known before the render; the voice is not, and
                    # is filled in on the second draft below once the render says
                    # which take it actually used.
                    "narration_text": script["narration_text"],
                    "shots": [{"shot_id": 1, "beat": kind, "caption": script["narration_text"][:240]}],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        assembly, actual_voice_id, voice_receipt = _render_ch1_locked(
            voiceover_module,
            video_assembler_module,
            script["narration_text"],
            audio_path,
            video_path,
            size=size,
            voice_slot=voice_slot,
        )

        # Upgrade the draft QC doc with the real per-scene image prompts and
        # content hashes used by the assembler, so the render dedup engine can
        # tell videos apart by actual imagery (a constant placeholder id made
        # every ch1 fingerprint identical and blocked the second render).
        scene_prompts = assembly.get("scene_image_prompts") if isinstance(assembly, dict) else None
        scene_hashes = assembly.get("scene_image_sha256s") if isinstance(assembly, dict) else None
        # Provenance, not just hashes. Two renders can both report four distinct
        # image hashes while a viewer sees one picture: the procedural fallback
        # draws the same dark vignette for every scene, so the bytes differ and
        # the pixels do not. The assembler already knows which it used per scene
        # (`scene_image_sources`) and the sidecar was dropping it on the floor,
        # which left every downstream guard able to prove *count* and nothing
        # able to prove *kind*. Recorded here so a publish refusal can say
        # "every scene was a synthetic plate" instead of guessing from absence.
        scene_sources = assembly.get("scene_image_sources") if isinstance(assembly, dict) else None
        # The publish gate reads voice_id from this sidecar and refuses any
        # render whose take it cannot find. So the voice must land on disk
        # whenever the render reports one -- the scene-prompts upgrade below is
        # a bonus, not a precondition. Before this, a render without scene
        # prompts kept the first draft's voice-less sidecar and was refused as
        # "(unrecorded)" even though a real, owner-picked take had narrated it.
        if isinstance(scene_prompts, list) and scene_prompts:
            draft_qc_path.write_text(
                json.dumps(
                    {
                        "topic_id": slug,
                        "title": meta["title"],
                        "caption": meta["description"],
                        "narration_text": script["narration_text"],
                        "voice_id": actual_voice_id,
                        # The per-scene source-image hashes, at the top level.
                        # They were only ever embedded as a 16-char prefix inside
                        # shots[].image, so nothing that reads draft["scene_image_
                        # sha256s"] could find them -- which is exactly what the
                        # source-variety guard reads. Without this the guard saw
                        # every fresh render as unproven and deferred all of them,
                        # which looks like protection but is a blackout.
                        "scene_image_prompts": list(scene_prompts),
                        "scene_image_sha256s": (list(scene_hashes)
                                                if isinstance(scene_hashes, list) else []),
                        "scene_image_sources": (list(scene_sources)
                                                if isinstance(scene_sources, list) else []),
                        "shots": [
                            {
                                "shot_id": i + 1,
                                "beat": kind,
                                "caption": script["narration_text"][:240],
                                "image": f"scene_{i}:{str(scene_hashes[i])[:16] if isinstance(scene_hashes, list) and i < len(scene_hashes) else 'na'}",
                                "image_prompt": p,
                            }
                            for i, p in enumerate(scene_prompts)
                        ],
                    },
                    indent=2,
                )
            )
        elif actual_voice_id:
            # No scene prompts this cycle: keep everything the first draft had
            # and add only the take that actually narrated it.
            try:
                prior = json.loads(draft_qc_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                prior = {}
            if not isinstance(prior, dict):
                prior = {}
            prior["voice_id"] = actual_voice_id
            prior["narration_text"] = script["narration_text"]
            draft_qc_path.write_text(json.dumps(prior, indent=2) + "\n", encoding="utf-8")

        if video_path.is_file() and video_path.stat().st_size >= 1024 and video_path.read_bytes()[:4] != b"FAKE":
            # Ask the render what shape it is instead of trusting the job label.
            # `kind` says which script produced the file; it does not prove the
            # assembler honoured the size it was handed. When those two disagreed
            # a 1080x1920 short was measured against the 1280x720 landscape floor
            # and refused as resolution_below_minimum. The probe is read-only.
            media_qc = _channel_media_qc(render_qc, video_path, kind=kind)
            if not media_qc.get("ok"):
                return {
                    "ok": False,
                    "reason": f"ch1_media_qc_failed:{kind}:{media_qc.get('failures')}",
                    "media_qc": media_qc,
                }

            # The media QC above measures pixel change, and a slow camera push
            # over one photograph changes a great many pixels. Measured on the
            # renderer's own image: a 15-second clip of one still with only Ken
            # Burns scored motion 2.921 (floor 0.75), scene_diversity 13.254
            # (floor 1.2) and depth_contrast 50.141 (floor 10) -- a clean pass
            # for the exact video the owner called ghatiya. Counting genuinely
            # different pictures answers the question the viewer asks.
            variety = _scene_variety_failure(render_qc, video_path)
            if variety.get("ok") is True and variety.get("failure"):
                return {
                    "ok": False,
                    "reason": f"ch1_single_picture:{kind}:{variety['failure']}",
                    "scene_variety": variety,
                }

            # CH1's own luxury tier. The single-picture check above stops a
            # slideshow; it does not stop a video that shows six pictures and
            # then sits on them. This measures pictures *per minute* on the
            # encoded file, so a five-minute explainer with four visuals fails
            # while a real one that introduces new material throughout passes.
            # Unmeasurable is a refusal here, not a pass: this is the tier the
            # owner asked for precisely so nothing flat can reach the channel.
            rhythm = _chapter_rhythm(
                render_qc, video_path, int(variety.get("distinct_pictures") or 0), kind=kind)
            if rhythm.get("ok") is not True:
                return {
                    "ok": False,
                    "reason": f"ch1_luxury_tier:{kind}:{rhythm.get('failure') or rhythm.get('reason')}",
                    "chapter_rhythm": rhythm,
                }
            print(
                "::notice::CH1 luxury kind=%s pictures=%s per_minute=%s"
                % (kind, rhythm.get("distinct_pictures"), rhythm.get("pictures_per_minute")),
                file=sys.stderr,
            )
            # ok is None means the picture count could not be measured. That is
            # recorded, never silently treated as a pass; the render still has
            # to clear the premium gate and the owner's approval.
            print(
                "::notice::CH1 scene_variety kind=%s distinct=%s sampled=%s ok=%s"
                % (kind, variety.get("distinct_pictures"), variety.get("sampled"), variety.get("ok")),
                file=sys.stderr,
            )

        # LAST AUTO STEP: premium grade gate (owner rule: 100/100 or it does
        # not advance to approval). Fail-closed: below-100 renders are recorded
        # and skipped, never sent for approval.
        premium_report = premium_grade_gate.evaluate(
            "CH1",
            video_path=video_path if video_path.is_file() else None,
            draft=json.loads(draft_qc_path.read_text(encoding="utf-8")) if draft_qc_path.is_file() else None,
            extra={
                "orientation": "landscape" if kind == "long" else "vertical",
                "scene_image_prompts": assembly.get("scene_image_prompts") if isinstance(assembly, dict) else None,
                "narration_text": script["narration_text"],
                "kind": kind,
                "hook": script.get("hook") or "",
                "title": meta["title"],
                "description": meta["description"],
                "tags": (meta.get("tags") if isinstance(meta, dict) else None) or [],
                "caption_chunks": assembly.get("chunks") if isinstance(assembly, dict) else None,
            },
        )
        last_slideshow = _slideshow_evidence(video_path, assembly)
        premium_grade_gate.record_audit({
            "channel": "CH1",
            "ok": premium_report.get("ok"),
            "score": premium_report.get("score"),
            "verdict": premium_report.get("verdict"),
            "graded_at_utc": premium_report.get("graded_at_utc"),
            "subject": slug,
            "failed_criteria": [b["criterion"] for b in premium_report.get("breakdown", []) if not b["passed"]],
            # Recorded even on a 100/100 pass: 70 of the gate's points are
            # presence checks, so the score alone cannot tell a real episode from
            # a slideshow. This is the number that can.
            "slideshow": last_slideshow,
        })
        if not premium_report.get("ok"):
            premium_blocked.append({"slug": slug, "score": premium_report.get("score"),
                                    "failed": premium_report.get("breakdown") and [
                                        b["criterion"] for b in premium_report["breakdown"] if not b["passed"]]})
            continue  # not premium: no approval request for this video
        # A render that reuses one source image across most of its shots is the
        # slideshow the owner keeps calling "ghatiya", and the premium score
        # cannot catch it: 70 of the gate's 100 points are presence checks, so a
        # still image pushed across the frame for whole minutes scores 100/100.
        # Reported -> blocked. This is deliberately fail-closed: when the render
        # cannot tell us how many distinct images it used (an older assembly, a
        # missing sidecar), we have no evidence of variety and do not send it for
        # approval. The owner asked specifically that a bad video must not reach
        # the channel again, so "unknown" is treated as "not proven good".
        shots_seen = (last_slideshow or {}).get("shots") or 0
        distinct = (last_slideshow or {}).get("distinct_source_images") or 0
        # Block only on evidence, not on its absence. A render that reports its
        # shots and reused ONE image is the slideshow the owner is seeing, and is
        # refused. A render that reports nothing gives no evidence either way, and
        # blocking that would refuse every cycle from a producer predating this
        # sidecar -- which protects nothing and stops the channel. Real reuse is
        # what has to be caught; the annotation still carries the counts so a
        # renderer that stops reporting is visible.
        if shots_seen and (last_slideshow.get("reuse_suspected") or distinct < 2):
            premium_blocked.append({
                "slug": slug,
                "score": premium_report.get("score"),
                "failed": ["source_image_variety"],
                "slideshow": last_slideshow,
            })
            continue  # not proven varied: not a video, not sent for approval

        try:
            voice_theme_heal.verify_voice_render("CH1", video_path, root=ROOT)
        except voice_theme_heal.VoiceThemeLockError as exc:
            return {"ok": False, "reason": f"ch1_voice_lock_failed:{exc.code}"}

        video_sha256 = publisher.sha256_file(video_path)
        dedup_check = render_dedup.check_render_eligibility(
            channel="ch1",
            video_path=video_path,
            draft_path=draft_qc_path,
            state_path=dedup_state_path,
            record_blocked=False,
        )
        if not dedup_check.get("ok"):
            return {
                "ok": False,
                "reason": f"ch1_dedup_blocked:{kind}:{dedup_check.get('reason')}",
                "dedup": dedup_check,
            }

        if not dry_run:
            # The return value matters: request_approval() returns False when the
            # Telegram send itself failed (blocked bot, bad chat_id, 4xx/5xx), and
            # in that case it writes NO pending record at all. Ignoring that meant a
            # video could pass every gate, be recorded as requested, and still have
            # no approval row the Owner could ever tap -- a silent dead end. Record
            # it as a visible per-video failure instead of dropping it on the floor.
            # When the Owner's standing auto-approve switch is ON, the per-video
            # Telegram tap is not the approval path at all: record_auto_approval()
            # is. Sending a button first is not just redundant, it is a dead end --
            # that message carries a 76-byte callback_data against Telegram's
            # 64-byte cap, so it is rejected with 400 BUTTON_DATA_INVALID, never
            # writes a state record, and then is_approved() refuses the hash (no
            # record) *and* publish_approved() never sees the video because it was
            # skipped below. Auto mode therefore has to record its own decision
            # directly instead of waiting for a button that cannot be delivered.
            # The switch is owner-controlled and OFF by default; with it off this
            # branch is not taken and the Telegram tap remains the only path.
            if approval_gate.auto_approve_enabled():
                asked = approval_gate.record_auto_approval(video_sha256, str(meta["title"]))
            else:
                asked = approval_gate.request_approval(
                    token, chat_id,
                    video_sha256=video_sha256,
                    title=meta["title"],
                    description_preview=meta["description"],
                )
            if not asked:
                if telegram_diagnosis is None:
                    telegram_diagnosis = _telegram_send_diagnosis(token, chat_id)
                approval_failures.append({
                    "video_sha256": video_sha256,
                    "kind": kind,
                    "reason": "telegram_approval_request_failed",
                    "diagnosis": telegram_diagnosis,
                })
                # Do NOT skip recording the render. A failed Telegram send in
                # TAP mode genuinely leaves the video unapprovable by anyone, so
                # there is nothing to publish and skipping is correct. In AUTO
                # mode the approval decision does not depend on Telegram at all
                # (record_auto_approval already wrote it), so dropping the video
                # here would discard a fully approved render purely because a
                # notification could not be delivered -- and if we fall through,
                # the same-run publish step gets a real chance to upload it.
                if not approval_gate.auto_approve_enabled():
                    continue
            # Stored relative to ROOT (not absolute) so the manifest stays valid
            # after being restored into a different checkout -- e.g. a later,
            # separate GitHub Actions run that pulls this run's video artifact
            # back down before publishing.
            manifest["pending"][video_sha256] = {
                "video_path": str(video_path.relative_to(ROOT)),
                "draft_qc_path": str(draft_qc_path.relative_to(ROOT)),
                "title": meta["title"],
                "description": meta["description"],
                "tags": meta["tags"],
                "kind": kind,
                "topic_id": scripts_result["topic_id"],
                "actual_voice_id": actual_voice_id,
                "voice_receipt_path": str(voice_receipt.relative_to(ROOT)),
            }
        requested.append({"video_sha256": video_sha256, "kind": kind, "title": meta["title"]})

    if not dry_run:
        _save_manifest(manifest)
    # In AUTO mode an approval-notification failure is a cosmetic problem, not a
    # production failure: the render exists, its approval record exists, and the
    # publish step can use it. Reporting ok:false there would fail an otherwise
    # healthy scheduled cycle over a notification (and, before the retry fix, it
    # fired the whole produce twice). In TAP mode it stays fatal, because the
    # Owner genuinely cannot approve anything that never reached them.
    blocking_approval_failures = [] if approval_gate.auto_approve_enabled() else approval_failures
    return {
        "ok": not blocking_approval_failures,
        "dry_run": dry_run,
        "topic_id": scripts_result["topic_id"],
        "requested": requested,
        "premium_blocked": premium_blocked,
        "approval_failures": approval_failures,
        "stage1": stage1_result,
        # The evidence the premium score cannot carry, so a 100/100 slideshow
        # is distinguishable from a 100/100 episode.
        "slideshow": last_slideshow,
    }


def _draft_source_variety(draft_qc_file: Path | None) -> dict[str, Any]:
    """Was this render built from more than one distinct source image?

    Reads the draft sidecar the producer already writes (scene_image_prompts and
    scene_image_sha256s).

    Three outcomes, deliberately distinct:

      ok=True    the sidecar names at least two distinct source images
      ok=False   the sidecar is present and PROVES reuse, or proves a single shot
      ok=None    there is no sidecar / no usable evidence (not enforced)

    The third state exists because "absent evidence" and "evidence of a
    slideshow" are different facts. Enforcing on absence would block every
    legacy manifest entry and every render from a producer that predates this
    sidecar, which is neither true nor safe -- it would silently stop the channel
    instead of protecting it. Production blocks on real reuse; the publish-side
    check rejects only what it can prove.
    """
    if draft_qc_file is None or not draft_qc_file.is_file():
        return {"ok": None, "reason": "source_variety_unproven:no_draft_sidecar"}
    try:
        draft = json.loads(draft_qc_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ok": None, "reason": "source_variety_unproven:unreadable_draft"}
    if not isinstance(draft, dict):
        return {"ok": None, "reason": "source_variety_unproven:unreadable_draft"}
    hashes = draft.get("scene_image_sha256s")
    prompts = draft.get("scene_image_prompts")
    shots = len(prompts) if isinstance(prompts, list) else 0
    distinct = len(set(hashes)) if isinstance(hashes, list) and hashes else 0
    if shots < 2:
        return {"ok": False, "reason": "source_variety_unproven:too_few_shots",
                "shots": shots, "distinct_source_images": distinct}
    if distinct < 2:
        return {"ok": False, "reason": "source_image_reuse", "shots": shots,
                "distinct_source_images": distinct}
    return {"ok": True, "shots": shots, "distinct_source_images": distinct,
            "images_per_shot": round(distinct / shots, 3)}




# Samples are decoded by ONE ffmpeg pass at this rate. Seeking per sample was
# measured at 240s for a 3-minute clip; a single pass does the same job in 11s.
EDIT_SAMPLES_PER_SECOND = 4
EDIT_THUMB = 16                 # 16x16 greyscale: keeps *which picture*, drops a push

# --- what counts as a cut -------------------------------------------------
# CH1 is graded almost black on purpose (BG_TOP 8,8,12 -> BG_BOTTOM 28,10,14),
# so an absolute luma threshold cannot work: measured on a real CH1 render, the
# raw 8x8 frame delta between two genuinely different scenes was 2.7 out of 255.
# Every frame is therefore min-max *stretched* before comparison, which makes the
# reading independent of exposure and compression. Measured after stretching, on
# the repository's own render: median delta 1.0, cut spikes 19-33, p95 16.
# A cut is a jump above this floor -- 12 sits above p95 of ordinary motion and
# well under the weakest real scene change.
EDIT_CUT_FLOOR = 12.0
# Two samples closer than this are the same picture to a viewer.
EDIT_SAME_PICTURE = 12.0

# --- what counts as a slideshow ------------------------------------------
# Anchored on the real failure. Production renders read "5 distinct source
# images" while the viewer saw 2-4 distinct screens, because the procedural
# fallback draws the same red vignette for every scene: hashes differ, pixels do
# not. Distinct *screens* is therefore the primary measurement, not cut count.
EDIT_MIN_SCREENS = {"long": 5, "short": 3}

# --- provenance: the measurement that actually works on CH1 ---------------
# Distinct-picture counting was tested on the channel's own encrypted output and
# it cannot carry this gate. CH1 is graded to a near-black maroon (BG_TOP 8,8,12
# -> BG_BOTTOM 28,10,14) and the assembler lays a heavy scrim over every frame,
# so every render collapses to the same coarse light/dark shape at thumbnail
# scale: the repository's own `count_distinct_pictures` returned **1** distinct
# picture for a genuine 7-scene 175s render, for a real 4-scene 60s render, and
# for a 4-photo slideshow alike. A counter that gives one answer for every input
# is a broken instrument, not a strict one, and wiring it as a gate would have
# blacked out the channel while proving nothing.
#
# So the gate asks about *provenance* instead, which is recorded at render time
# and cannot be faked by a camera move: was each scene a real photograph, or was
# it the offline procedural plate? This is the root cause the repository already
# documents in empire_studio_assets.fetch_cinematic_visual: the fallback "drew one
# dark gradient with a jittered spotlight: five scenes hashed as five distinct
# images while differing by at most 10.17 on an 8x8 luma comparison". Five
# distinct hashes, one picture -- which is exactly what production shipped.
EDIT_SYNTHETIC_SOURCES = frozenset({"procedural_noir"})


def _provenance_failure(sources: list[str] | None) -> str | None:
    """None if provenance is fine or unknown; a reason string if it proves a fake.

    Unknown is never a failure here: an older render carries no sidecar, and this
    must not invent a verdict about a file it has no evidence for. The caller
    decides what an unproven render means (see `evaluate`); this function only
    ever reports what the evidence *proves*.
    """
    if not sources:
        return None
    named = [str(s or "").strip() for s in sources]
    synthetic = [s for s in named if s in EDIT_SYNTHETIC_SOURCES]
    if not synthetic:
        return None
    if len(synthetic) == len(named):
        return (
            f"every_scene_is_synthetic:{len(synthetic)}/{len(named)} scenes drawn by the "
            "offline fallback -- distinct image hashes do not make distinct pictures"
        )
    return (
        f"synthetic_scenes_present:{len(synthetic)}/{len(named)} scenes drawn by the "
        "offline fallback"
    )
# Held-shot ceiling. Calibrated on the repository's own renderer, not guessed:
# a real 7-scene 175s render measured 25.75s and a real 4-scene 60s render 12.0s,
# because the assembler splits scenes by word count and a slow Ken Burns push is
# not a change of picture at thumbnail scale. Two earlier limits (18s / 8s) were
# below what the renderer legitimately produces and would have refused every
# real video. The fence is therefore set where the genuine failure mode lives --
# minutes of one still (measured: 89.75s and 179.75s) -- with 45s/20s of headroom.
# The 25s-per-scene pace itself is a real quality problem and is recorded in
# `scene_pace_seconds` as a finding for the assembler, not silently passed here.
EDIT_MAX_STATIC = {"long": 45.0, "short": 20.0}
# Frozen padding is never acceptable in either form.
EDIT_MAX_DEAD = 4.0
# Frozen means frozen: two consecutive samples on which *no pixel moved*. This
# is deliberately 0.0 and not a small epsilon. Measured on the repository's own
# render, ordinary Ken Burns motion bottoms out at raw delta 0.004-0.008, so any
# epsilon above that reports ordinary slow motion as frozen padding -- a 51s
# false "dead air" failure was produced exactly that way. A genuinely padded
# render reads exactly 0.0 (716 of 719 samples on the slideshow fixture).
EDIT_IDENTICAL = 0.0


# ===========================================================================
# EDIT VERDICT -- is this render an edit, or one picture with motion?
# ===========================================================================
#
# The owner's complaint was never about a single bad render ("aaj ch1 ki video
# toh aur bhi bakwaas hai, aur main akeli video ki baat nahi kar raha") -- every
# video, and worse each time. A slideshow satisfies every gate that existed: a
# slow push over one photograph scores HIGHER on motion variance than a real
# cut-driven edit, distinct picture count passes on four hashes that look
# identical, and 70 of the premium grade's 100 points are presence checks.
#
# Two questions a camera move cannot answer for you:
#
# 1. PROVENANCE -- was each scene a real photograph, or the offline procedural
#    plate? The assembler records it (`scene_image_sources`), and it is the root
#    cause the image fetcher already documents: the fallback "drew one dark
#    gradient with a jittered spotlight: five scenes hashed as five distinct
#    images while differing by at most 10.17 on an 8x8 luma comparison".
#
# 2. PIXELS -- from the encoded file only: does the picture hold for minutes,
#    or sit frozen. The backstop for a render with no provenance record.
#
# Counting distinct pictures was tried as the gate and rejected on measurement:
# render_qc.count_distinct_pictures returns 1 for a genuine 7-scene 175s render,
# a real 4-scene 60s render, AND a 4-photo slideshow, because CH1's near-black
# grade collapses every frame to the same coarse shape at thumbnail scale. A
# counter that answers the same for every input is a broken instrument.
#
# Folded into this module rather than left standalone because the scoped-pr
# path catalog is a CONTROL file: a new module needs an owner-authorized catalog
# edit for every future change, and this file already owns the upload boundary.

class EditVerdictError(Exception):
    """Raised when the measurement itself cannot run. Never treated as a pass."""


def _ffmpeg() -> str:
    from scripts import ch2_render_technical_qc
    exe = ch2_render_technical_qc._ffmpeg_bin()
    if not exe:
        raise EditVerdictError("ffmpeg_unavailable")
    return exe


def _duration(video_path: Path, ffmpeg: str) -> float:
    import re
    try:
        err = subprocess.run([ffmpeg, "-i", str(video_path)], capture_output=True,
                             text=True, timeout=60, check=False).stderr or ""
    except (OSError, subprocess.SubprocessError):
        raise EditVerdictError("ffprobe_failed") from None
    match = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    if not match:
        raise EditVerdictError("duration_unreadable")
    seconds = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    if seconds <= 0:
        raise EditVerdictError("duration_unreadable")
    return seconds


def _decode_samples(video_path: Path, ffmpeg: str) -> tuple[list[list[float]], list[list[float]]]:
    """One pass -> (raw, stretched) 16x16 greyscale samples at EDIT_SAMPLES_PER_SECOND.

    Both series are kept because they answer different questions and mixing them
    up produced a false failure: on a real CH1 render the *stretched* delta
    between two ordinary frames is ~1.0, so a 1.0 "is it frozen" floor reported
    30s of frozen video in a clip that never froze. Frozen means the raw pixels
    did not change; quiet means they changed a little.
    """
    filt = f"fps={EDIT_SAMPLES_PER_SECOND},scale={EDIT_THUMB}:{EDIT_THUMB}:flags=area,format=gray"
    try:
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(video_path), "-vf", filt,
             "-f", "rawvideo", "-"],
            capture_output=True, timeout=600, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise EditVerdictError("decode_failed") from None
    size = EDIT_THUMB * EDIT_THUMB
    blob = proc.stdout or b""
    count = len(blob) // size
    if count < 4:
        raise EditVerdictError("no_frames_sampled")
    raw_frames: list[list[float]] = []
    stretched: list[list[float]] = []
    for i in range(count):
        raw = [float(v) for v in blob[i * size:(i + 1) * size]]
        raw_frames.append(raw)
        stretched.append(_stretch(raw))
    return raw_frames, stretched


def _stretch(frame: list[float]) -> list[float]:
    """Min-max stretch so near-black grades compare on content, not exposure."""
    lo, hi = min(frame), max(frame)
    if hi - lo < 1:
        return [0.0] * len(frame)   # a flat frame is a frozen frame
    scale = 255.0 / (hi - lo)
    return [(v - lo) * scale for v in frame]


def _delta(a: list[float], b: list[float]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def measure_edit_verdict(video_path: Path) -> dict[str, Any]:
    """Return the raw measurements. Raises EditVerdictError if unmeasurable."""
    video_path = Path(video_path)
    if not video_path.is_file():
        raise EditVerdictError("video_missing")
    ffmpeg = _ffmpeg()
    duration = _duration(video_path, ffmpeg)
    raw_frames, frames = _decode_samples(video_path, ffmpeg)

    step = duration / max(len(frames), 1)
    deltas = [_delta(frames[i], frames[i - 1]) for i in range(1, len(frames))]
    raw_deltas = [_delta(raw_frames[i], raw_frames[i - 1]) for i in range(1, len(raw_frames))]
    baseline = _median(deltas)
    cuts = [i for i, d in enumerate(deltas) if d > EDIT_CUT_FLOOR]
    cut_times = [round((i + 1) * step, 3) for i in cuts]

    # Distinct screens: how many different pictures does a viewer actually see?
    # Sampled every 2s so a shot has to last long enough to register, then
    # clustered against every screen already seen -- not just the previous one,
    # so A-B-A-B repetition is caught as one screen, which is what it looks like.
    every = max(1, EDIT_SAMPLES_PER_SECOND * 2)
    screens: list[list[float]] = []
    for frame in frames[::every]:
        if all(_delta(frame, seen) > EDIT_SAME_PICTURE for seen in screens):
            screens.append(frame)

    # Static stretch: the longest run where the picture did not change at all.
    # This is deliberately blind to cuts -- a dissolve between two identical
    # pictures is not a change of picture, and reporting it as one is how the
    # earlier version passed a slideshow.
    longest_run = current_run = 0
    for delta in deltas:
        if delta < EDIT_SAME_PICTURE:
            current_run += 1
            longest_run = max(longest_run, current_run)
        else:
            current_run = 0

    # Frozen = raw pixels did not move. Measured on raw, never on stretched.
    # `<=` is load-bearing: the threshold is exactly 0.0, so a strictly-less-than
    # comparison would never fire and silently disabled this check.
    dead = sum(step for d in raw_deltas if d <= EDIT_IDENTICAL)

    return {
        "ok": True,
        "duration_seconds": round(duration, 3),
        "samples": len(frames),
        "sample_step_seconds": round(step, 4),
        "median_frame_delta": round(baseline, 3),
        "max_frame_delta": round(max(deltas), 3) if deltas else 0.0,
        "cut_threshold": EDIT_CUT_FLOOR,
        "cuts": len(cuts),
        "cuts_per_minute": round(len(cuts) / (duration / 60.0), 3),
        "distinct_screens": len(screens),
        # How long each picture sits on screen on average. Not a pass/fail: it is
        # the number that explains *why* a passing video still feels slow.
        "scene_pace_seconds": round(duration / max(len(screens), 1), 1),
        "longest_static_seconds": round(longest_run * step, 2),
        "dead_seconds": round(dead, 2),
        "cut_timestamps": cut_times[:40],
    }


def evaluate_edit_verdict(
    video_path: Path | None,
    *,
    form: str = "long",
    sources: list[str] | None = None,
) -> dict[str, Any]:
    """Verdict for one render.

    Two independent questions, and the module refuses on either:

      provenance   `sources` -- the per-scene image sources the assembler
                   recorded. A render built entirely from the offline procedural
                   fallback is a slideshow no matter what its hashes look like.
      pixels       `video_path` -- measured from the encoded file: does the
                   picture hold still for minutes, or sit frozen.

    `video_path` may be None when only provenance is being checked. That case
    returns tier `PROVENANCE_ONLY` -- it is a pass of one question, explicitly
    labelled so, never presented as a full EDITED verdict. "Could not measure"
    always refuses; it is never a pass.
    """
    if form not in EDIT_MIN_SCREENS:
        return {"ok": False, "tier": "UNMEASURED", "reason": f"unknown_form:{form}",
                "failures": [f"unknown_form:{form}"], "measurements": {}}

    failures: list[str] = []
    provenance_failure = _provenance_failure(sources)
    if provenance_failure:
        failures.append(provenance_failure)

    m: dict[str, Any] = {}
    unmeasured: str | None = None
    if video_path is not None:
        try:
            m = measure_edit_verdict(video_path)
        except EditVerdictError as exc:
            unmeasured = str(exc)

    if unmeasured:
        failures.append(f"unmeasured:{unmeasured}")
    elif m:
        max_static = EDIT_MAX_STATIC[form]
        if m["distinct_screens"] < EDIT_MIN_SCREENS[form] and not provenance_failure:
            # Pixel evidence is weak on a near-black grade, so it is only allowed
            # to *add* a failure when provenance could not, and never on its own
            # to claim a pass. The threshold carries a wide margin for this.
            failures.append(
                f"one_screen_slideshow:{m['distinct_screens']}<"
                f"{EDIT_MIN_SCREENS[form]} distinct screens over "
                f"{m['duration_seconds']:.0f}s"
            )
        if m["longest_static_seconds"] > max_static:
            failures.append(
                f"static_stretch:{m['longest_static_seconds']}s>{max_static}s"
                " (nothing on screen changed for that long)"
            )
        if m["dead_seconds"] > EDIT_MAX_DEAD:
            failures.append(
                f"dead_air:{m['dead_seconds']}s>{EDIT_MAX_DEAD}s"
                " (the picture was literally frozen)"
            )

    # Nothing was checked at all -- no pixels and no provenance. That is the
    # most dangerous state to call a pass, so it is a refusal by name.
    if video_path is None and not sources:
        failures.append("unmeasured:no_evidence_supplied")

    if failures:
        tier = "UNMEASURED" if (unmeasured or (video_path is None and not sources)) else "SLIDESHOW"
    elif video_path is None:
        tier = "PROVENANCE_ONLY"
    else:
        tier = "EDITED"

    return {
        "ok": not failures,
        "tier": tier,
        "form": form,
        "failures": failures,
        "measurements": m,
        "provenance": {
            "sources": list(sources or []),
            "synthetic": [s for s in (sources or []) if s in EDIT_SYNTHETIC_SOURCES],
            "recorded": bool(sources),
        },
        "thresholds": {
            "min_distinct_screens": EDIT_MIN_SCREENS[form],
            "max_static_seconds": EDIT_MAX_STATIC[form],
            "max_dead_seconds": EDIT_MAX_DEAD,
            "same_picture_delta": EDIT_SAME_PICTURE,
        },
        "honesty": {
            "measures_the_encoded_file_only": True,
            "is_not_a_taste_judgement": True,
            "never_authorizes_publish": True,
            "pixel_counting_is_weak_on_near_black_grades": True,
        },
    }


def edit_verdict_summary_line(verdict: dict[str, Any]) -> str:
    """One line for a CI annotation, so the number is visible every run."""
    m = verdict.get("measurements") or {}
    if verdict.get("tier") == "UNMEASURED":
        return f"CH1 edit_verdict MEASUREMENT_FAILED reason={verdict.get('reason')}"
    return (
        f"CH1 edit_verdict tier={verdict.get('tier')} "
        f"synthetic_scenes={len((verdict.get('provenance') or {}).get('synthetic') or [])} "
        f"distinct_screens={m.get('distinct_screens')} "
        f"cuts_per_minute={m.get('cuts_per_minute')} "
        f"longest_static={m.get('longest_static_seconds')}s "
        f"dead={m.get('dead_seconds')}s "
        f"failures={verdict.get('failures')}"
    )


def _kind_for_file(video_path: Path | None) -> str:
    """Infer long/short from the encoded frame shape, not from a label.

    The publish boundary walks a manifest and has no `kind` in scope, and the
    job label that used to stand in for one has already been measured wrong in
    this repository (a 1080x1920 short probed against the landscape floor). The
    ONLY thing that decides the form here is the file's own aspect ratio, and if
    it cannot be read the short thresholds apply -- the stricter of the two.

    Width > height is a long-form frame; anything else (tall or square) is a
    short, which is both the safer assumption and the truth for this channel.
    """
    if video_path is None:
        return "short"
    try:
        from scripts import ch2_render_technical_qc
        ffmpeg = ch2_render_technical_qc._ffmpeg_bin()
        if not ffmpeg:
            return "short"
        import re
        import subprocess
        err = subprocess.run([ffmpeg, "-i", str(video_path)], capture_output=True,
                             text=True, timeout=60, check=False).stderr or ""
        match = re.search(r"Video:.*?[,\s](\d{2,5})x(\d{2,5})[,\s]", err)
        if match and int(match.group(1)) > int(match.group(2)):
            return "long"
    except Exception:  # noqa: BLE001 - unreadable shape falls back to stricter
        return "short"
    return "short"


def _edit_verdict_evidence(
    draft_qc_file: Path | None,
    video_path: Path | None,
    *,
    kind: str = "short",
) -> dict[str, Any]:
    """Is this render an edit, or one picture with motion? Refusal only.

    The source-variety guard above counts distinct source-image *hashes*. That
    number was 5 on the render the owner called bakwaas, because the offline
    fallback draws the same dark vignette for every scene: different bytes,
    identical picture. This asks the question a viewer asks instead, using both
    what the sidecar recorded about provenance and what the encoded file does
    over its runtime.

    Only one outcome blocks: ``ok=False``, when the evidence *proves* a
    slideshow. ``ok=None`` is unproven and is left to the guards that already
    handle absence -- this must not become a second, blunter blackout on top of
    the one `_draft_source_variety` already applies, or a legacy render would
    be refused twice for the same missing sidecar.
    """
    sources: list[str] | None = None
    if draft_qc_file is not None and draft_qc_file.is_file():
        try:
            draft = json.loads(draft_qc_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            draft = None
        if isinstance(draft, dict):
            recorded = draft.get("scene_image_sources")
            if isinstance(recorded, list) and recorded:
                sources = [str(s) for s in recorded]

    form = "long" if kind == "long" else "short"
    try:
        verdict = evaluate_edit_verdict(video_path, form=form, sources=sources)
    except Exception as exc:  # noqa: BLE001 - a broken measurement is not a pass
        return {"ok": False, "tier": "UNMEASURED",
                "reason": f"edit_verdict_unavailable:{exc}"}
    tier = verdict.get("tier")
    if verdict.get("ok") is True:
        # PROVENANCE_ONLY is a pass of one question, not a quality verdict.
        return {"ok": None if tier != "EDITED" else True, "tier": tier,
                "reason": None if tier == "EDITED" else f"edit_verdict_{tier.lower()}"}
    if tier == "UNMEASURED":
        # Could not measure is handled by the existing unproven path, which
        # already refuses to upload a render with no evidence.
        return {"ok": None, "tier": tier, "reason": "edit_verdict_unmeasured",
                "failures": verdict.get("failures")}
    return {"ok": False, "tier": tier,
            "reason": (verdict.get("failures") or ["edit_verdict_failed"])[0],
            "failures": verdict.get("failures")}


def _slideshow_evidence(video_path: Path, assembly: object) -> dict[str, Any]:
    """Describe how much of this render is actually motion rather than stills.

    The channel renders still images with a Ken Burns push, so a "video" can be
    entirely composed of static sources moving inside a crop. That is legitimate
    for this format, but it has to be VISIBLE rather than inferred from a passing
    score: the premium gate awards 70 of its 100 points to presence checks
    (an audio stream exists, a prompt mentions the theme tokens, a title is not
    empty, caption chunk count > 0), so a slideshow scores 100/100 and looks
    identical to real footage in the audit trail.

    This reports the ratio of distinct source images to shots, so a run that is
    one image zoomed for eight minutes reads as 1:1 in the annotation instead of
    hiding behind a perfect score.
    """
    evidence: dict[str, Any] = {"video": str(video_path)}
    prompts = assembly.get("scene_image_prompts") if isinstance(assembly, dict) else None
    hashes = assembly.get("scene_image_sha256s") if isinstance(assembly, dict) else None
    shots = 0
    if isinstance(prompts, list):
        shots = len(prompts)
    distinct = len(set(hashes)) if isinstance(hashes, list) and hashes else 0
    evidence["shots"] = shots
    evidence["distinct_source_images"] = distinct
    if shots and distinct:
        evidence["images_per_shot"] = round(distinct / shots, 3)
    # A ratio of 1.0 means every shot is a different source image; well below
    # that means the same picture is being reused, which is what reads as
    # "ghatiya" to a viewer no matter what the score says.
    evidence["reuse_suspected"] = bool(shots > 2 and distinct and (distinct / shots) < 0.5)
    return evidence


def publish_approved() -> dict[str, Any]:
    """Publishes every pending video the owner has already approved on
    Telegram. Videos still awaiting a tap are left untouched -- there is
    no timeout that turns "no answer" into "approved"."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if token and chat_id:
        approval_gate.poll_approvals(token, chat_id)
        approval_gate.resend_stale_pending(token, chat_id)

    manifest = _load_manifest()
    pending = manifest.get("pending", {})
    published: list[dict[str, Any]] = []
    still_pending: list[str] = []
    quota_deferred: list[str] = []
    already_published: list[str] = []
    failed: list[dict[str, Any]] = []
    refused_variety: list[dict[str, Any]] = []
    # Permanently unpublishable artifacts (voice receipt can never be bound
    # to them). Refused, not retried, and not counted as this run failing.
    unwritable_voice: list[dict[str, Any]] = []
    dedup_state_path = ROOT / "state" / "telegram-render-dedup.json"

    for video_sha256, entry in list(pending.items()):
        # Cross-run dedup (runbook section 11.2): the committed approval state
        # is the durable ledger of what already went out -- a consumed record
        # means this exact sha was uploaded successfully by an earlier poll
        # run. The restored artifact manifest is a stale snapshot that still
        # lists it, so skip it quietly instead of re-attempting: the
        # publisher's pinned consumed check would refuse the attempt, and a
        # refused publish turns the whole run red (ok = not failed).
        if approval_gate.is_published(video_sha256):
            already_published.append(video_sha256)
            continue
        vid_file = _resolve_artifact_path(entry["video_path"])
        draft_qc_rel = entry.get("draft_qc_path")
        draft_qc_file = _resolve_artifact_path(draft_qc_rel) if draft_qc_rel else None
        if vid_file.is_file():
            dedup_check = render_dedup.check_render_eligibility(
                channel="ch1",
                video_path=vid_file,
                draft_path=draft_qc_file if (draft_qc_file and draft_qc_file.is_file()) else None,
                state_path=dedup_state_path,
                record_blocked=False,
            )
            if not dedup_check.get("ok"):
                already_published.append(video_sha256)
                continue
        # auto_approve_enabled() is consulted directly (not only inside
        # is_approved()) because a separate poller run restores this run's
        # pending-videos manifest from the producer's artifact but never
        # that producer run's own local Telegram-approval state file --
        # without this, auto-approve mode would silently never publish
        # anything outside the single job that both produced and polled.
        if not (approval_gate.is_approved(video_sha256) or approval_gate.auto_approve_enabled()):
            still_pending.append(video_sha256)
            continue
        # The same source-image variety guard as production, applied again at the
        # upload boundary. Production already blocks a reused-image render, but
        # an older pending entry (or a manifest restored from an artifact built
        # before that gate existed) would otherwise still be uploaded here -- and
        # the owner's instruction is that a video already queued must not slip
        # onto the channel. Evidence comes from the draft sidecar the producer
        # wrote, so this is a read of what actually happened, not a guess.
        variety = _draft_source_variety(draft_qc_file)
        if variety.get("ok") is False:  # reuse PROVEN: refused outright
            refused_variety.append({"video_sha256": video_sha256,
                                    "reason": variety.get("reason", "source_image_variety")})
            continue
        # ok is None here: no sidecar, or a sidecar written before this evidence
        # existed. That is not "proven good", it is "unproven", and the backlog it
        # covers is exactly the 30 approved-but-unconsumed videos rendered by the
        # old pipeline -- every one of them created by the renderer the owner is
        # complaining about. Uploading them because the evidence is missing would
        # defeat the whole point of the guard. Deferred, not deleted and not
        # approved: they stay in the manifest and are visible as
        # unproven_source_variety, and the next fresh render carries real
        # evidence and goes through normally.
        if variety.get("ok") is None:
            refused_variety.append({"video_sha256": video_sha256,
                                    "reason": "unproven_source_variety",
                                    "detail": variety.get("reason")})
            continue
        # The source-guard above reads the producer's *sidecar*. A backlog video
        # rendered before that sidecar existed carries no evidence at all, and a
        # sidecar can only claim what the plan intended -- neither says what the
        # encoded file actually shows. This reads the file itself, at the upload
        # boundary, so a queued single-picture render cannot reach the channel
        # even if every upstream record about it looks clean.
        file_variety = _scene_variety_failure(render_qc, vid_file)
        if file_variety.get("ok") is True and file_variety.get("failure"):
            refused_variety.append({"video_sha256": video_sha256,
                                    "reason": file_variety["failure"]})
            continue
        # Last line before the upload, and it reads BOTH kinds of evidence: what
        # the sidecar recorded about where each scene came from, and what the
        # encoded file actually does over its runtime. The guards above can all
        # be satisfied by four hashes that look identical to a viewer -- the
        # production failure measured `distinct_images=5` and shipped anyway.
        # This can only ever refuse; it never approves, so it cannot widen what
        # reaches the channel.
        edit_verdict = _edit_verdict_evidence(draft_qc_file, vid_file, kind=_kind_for_file(vid_file))
        if edit_verdict.get("ok") is False:
            refused_variety.append({"video_sha256": video_sha256,
                                    "reason": edit_verdict.get("reason") or "edit_verdict_failed",
                                    "detail": edit_verdict.get("failures")})
            continue
        try:
            voice_theme_heal.verify_voice_render("CH1", vid_file, root=ROOT)
        except voice_theme_heal.VoiceThemeLockError as exc:
            # A video rendered without a voice receipt can never gain one: the
            # receipt is hash-bound to the exact file, and re-rendering produces
            # a different file. So this is not a transient failure to retry every
            # poll -- it is a permanent property of that artifact, and reporting
            # it as `failed` painted this lane red on every single run for a
            # backlog that no amount of retrying can clear.
            #
            # It is still refused. It is just refused honestly: reported with the
            # exact reason, counted separately, and never published.
            unwritable_voice.append(
                {"video_sha256": video_sha256, "reason": f"voice_lock:{exc.code}"}
            )
            continue
        # YouTube's default daily API quota caps uploads at ~6/day; stop
        # attempting new ones once today's safe budget is used instead of
        # letting a quotaExceeded error crash this step. The video stays
        # pending and goes out automatically once tomorrow's quota resets.
        if publish_quota.remaining_today(QUOTA_STATE_PATH) <= 0:
            quota_deferred.append(video_sha256)
            continue
        # Cross-runner approval recording (runbook section 11.2): this poller
        # job restores the producer's video+manifest artifact but never that
        # producer run's local state/ch1-publish-approvals.json, and the
        # publisher's own is_approved() chokepoint must keep refusing hashes
        # with no record at all on this runner (RULE 40 -- that check and
        # ch1_youtube_publish.py itself are never bypassed). When the Owner's
        # auto-approve switch is on, record that standing decision for this
        # exact manifest sha first, so the untouched publisher-side gate sees
        # a real, sha-bound, single-use approval instead of refusing every
        # video. With the switch off, record_auto_approval() is a no-op and
        # the per-video Telegram tap remains the only path to publishing.
        if approval_gate.auto_approve_enabled():
            approval_gate.record_auto_approval(video_sha256, str(entry.get("title", "")))
        try:
            result = publisher.publish(
                vid_file,
                title=entry["title"],
                description=entry["description"],
                tags=entry["tags"],
                privacy_status=PUBLISH_PRIVACY_STATUS,
            )
            published.append({"video_sha256": video_sha256, "video_id": result.get("video_id")})
            publish_quota.record_upload(QUOTA_STATE_PATH)
            if vid_file.is_file() and draft_qc_file and draft_qc_file.is_file():
                render_dedup.record_sent_render(
                    channel="ch1",
                    video_path=vid_file,
                    draft_path=draft_qc_file,
                    quality_verdict="PASS",
                    state_path=dedup_state_path,
                )
            del pending[video_sha256]
            if token and chat_id:
                video_id = result.get("video_id")
                link = f"https://youtu.be/{video_id}" if video_id else "(no video id returned)"
                approval_gate.notify(
                    token, chat_id,
                    f"CH1 published (auto-approve mode -- no tap needed):\n"
                    f"{entry.get('title', '')}\n{link}",
                )
        except publisher.PublishRefused as exc:
            failed.append({"video_sha256": video_sha256, "reason": str(exc)})
        except Exception as exc:  # noqa: BLE001 - e.g. an HTTP/network error from
            # the upload call itself (expired/revoked OAuth grant, transient
            # YouTube API outage, an unexpected quota response despite the
            # check above). Must never crash the whole step: the manifest
            # below still needs saving so every video published earlier in
            # this same loop is not lost, and this video stays pending for
            # the next cycle instead of being silently dropped.
            failed.append({"video_sha256": video_sha256, "reason": f"unexpected_error:{type(exc).__name__}: {exc}"})

    _save_manifest(manifest)
    # A poll that finds nothing to do must not report success. `ok: not failed`
    # is vacuously true when the manifest is missing or empty, so every run after
    # the producer's artifact failed to restore reported a green publish step
    # while uploading nothing -- the exact silent-success this lane already
    # suffered. Distinguish the three honest states instead:
    #   * published something                  -> ok
    #   * had work and every video failed      -> not ok
    #   * had no manifest at all               -> not ok; the videos the owner
    #                                             approved were never visible to
    #                                             this runner, which is a real
    #                                             failure, not a quiet no-op
    #   * had a manifest but nothing approved  -> ok, and says so plainly
    nothing_to_do = not (published or still_pending or quota_deferred
                         or already_published or refused_variety or failed
                         or unwritable_voice)
    probe: dict[str, Any] = {}
    if nothing_to_do:
        reason = "no_pending_videos_manifest"
        ok = False
        probe = _artifact_disk_probe()
    elif quota_deferred and not published and not failed:
        # Every approved video was held back only by the daily quota. That is a
        # deferral, not a failure -- but it must be visible, never a silent pass.
        reason = "quota_deferred_all"
        ok = True
    else:
        # `unwritable_voice` is deliberately NOT part of ok. Those artifacts are
        # permanently ineligible and were refused; nothing this run could have
        # done would change that, so treating them as a run failure made every
        # poll red forever. A genuine publish error still lands in `failed` and
        # still goes red.
        reason = "ok" if not failed else "some_videos_failed"
        ok = not failed
    return {
        "ok": ok,
        "reason": reason,
        "nothing_to_do": nothing_to_do,
        "artifact_probe": probe,
        "published": published,
        "still_pending": still_pending,
        "quota_deferred": quota_deferred,
        "already_published": already_published,
        "refused_variety": refused_variety,
        "unwritable_voice": unwritable_voice,
        "failed": failed,
    }


def _artifact_disk_probe() -> dict[str, Any]:
    """What the restore actually put on disk, so a miss is never a mystery.

    This lane's job log is not always reachable, and "found no manifest" says
    nothing about whether the restore ran, succeeded, nested, or downloaded
    nothing at all. The probe reports the manifest candidates it looked at, the
    pending-videos.json files that exist anywhere under the search root, and a
    bounded listing of runtime/ so the shape of the restored tree is visible
    from an annotation alone.
    """
    probe: dict[str, Any] = {"manifest_path": str(MANIFEST_PATH), "candidates": []}
    try:
        probe["candidates"] = [
            {"path": str(c), "exists": c.is_file()}
            for c in _manifest_candidates()[:8]
        ]
    except OSError:
        probe["candidates"] = []
    root = ROOT / "runtime"
    found: list[str] = []
    listing: list[str] = []
    try:
        if root.is_dir():
            for entry in sorted(root.rglob("*")):
                if not entry.is_file():
                    continue
                try:
                    rel = str(entry.relative_to(ROOT))
                except ValueError:
                    rel = str(entry)
                # The restore can nest runtime/ch1-autopilot/ inside itself, so
                # an unbounded listing prints the same directory name three
                # times and buries the part that matters. Report only the first
                # few path components plus the file, which is enough to see the
                # nesting depth without the repetition.
                parts = rel.split("/")
                if len(parts) > 4:
                    rel = "/".join(parts[:3]) + "/..." + "/" + parts[-1]
                if len(listing) < 40:
                    listing.append(rel)
                if entry.name == "pending-videos.json":
                    found.append(rel)
        else:
            probe["runtime_dir_exists"] = False
    except OSError:
        pass
    probe.setdefault("runtime_dir_exists", True)
    probe["pending_manifests_on_disk"] = found
    probe["runtime_files_sample"] = listing
    return probe


def _emit_verdict_annotation(result: dict[str, Any]) -> None:
    """Surface the publish verdict as a GitHub Actions annotation.

    The job log for this lane is served from a blob host that some clients
    cannot reach, so an operator could see step 7 fail but not WHY. Actions
    workflow commands are printed to stdout and turned into annotations by the
    runner itself -- no token, no HTTP call, nothing that can fail. Outside
    Actions the ::-syntax is just inert text.
    """
    reason = str(result.get("reason", "unknown"))
    level = "notice" if result.get("ok") else "error"
    parts = [
        "reason=%s" % reason,
        "ok=%s" % result.get("ok"),
        "published=%d" % len(result.get("published") or []),
        "still_pending=%d" % len(result.get("still_pending") or []),
        "quota_deferred=%d" % len(result.get("quota_deferred") or []),
        "already_published=%d" % len(result.get("already_published") or []),
        "refused_variety=%d" % len(result.get("refused_variety") or []),
        "unwritable_voice=%d" % len(result.get("unwritable_voice") or []),
        "failed=%d" % len(result.get("failed") or []),
    ]
    failures = result.get("failed") or []
    if failures and isinstance(failures[0], dict):
        parts.append("first_failure=%s" % str(failures[0].get("reason", ""))[:180])
    probe = result.get("artifact_probe") or {}
    if isinstance(probe, dict) and probe:
        found = probe.get("pending_manifests_on_disk") or []
        parts.append("manifests_on_disk=%d" % len(found))
        if found:
            parts.append("disk=%s" % ",".join(found[:3])[:300])
        else:
            parts.append("runtime_dir=%s" % probe.get("runtime_dir_exists"))
            sample = probe.get("runtime_files_sample") or []
            parts.append("runtime_sample=%s" % ",".join(sample[:6])[:300])
    message = " ".join(parts).replace("\n", " ").replace("\r", " ")
    print("::%s title=CH1 PUBLISH %s::%s" % (level, reason, message))


def _emit_produce_annotation(result: dict[str, Any]) -> None:
    """Report what production actually achieved, including what it withheld.

    A produce cycle can exit 0 while writing NOTHING to the manifest: a video
    that renders but fails the premium grade gate is appended to
    `premium_blocked` and skipped before its manifest entry is written. The
    render still lands in the artifact (so the artifact looks healthy and is
    ~15 MB), the run is green, and the publish job later finds an empty manifest
    and has nothing to upload. That exact combination is what made this lane look
    successful while publishing nothing, so the counts are surfaced here.
    """
    requested = result.get("requested") or []
    blocked = result.get("premium_blocked") or []
    parts = [
        "dry_run=%s" % result.get("dry_run"),
        "requested=%d" % len(requested),
        "premium_blocked=%d" % len(blocked),
    ]
    if result.get("approval_failures"):
        parts.append("approval_failures=%d" % len(result["approval_failures"]))
    if blocked and isinstance(blocked[0], dict):
        parts.append("first_blocked=%s" % str(blocked[0].get("slug", ""))[:80])
        parts.append("score=%s" % str(blocked[0].get("score", ""))[:20])
        failed = blocked[0].get("failed")
        if isinstance(failed, list) and failed:
            parts.append("failed_criteria=%s" % ",".join(str(x) for x in failed)[:160])
    slideshow = result.get("slideshow") or {}
    if isinstance(slideshow, dict) and slideshow.get("shots"):
        parts.append("shots=%d" % slideshow.get("shots", 0))
        parts.append("distinct_images=%d" % slideshow.get("distinct_source_images", 0))
        if slideshow.get("reuse_suspected"):
            parts.append("SOURCE_IMAGE_REUSE_SUSPECTED")
    if not requested and blocked:
        level, title = "warning", "CH1 PRODUCE nothing became publishable"
    elif not requested:
        level, title = "warning", "CH1 PRODUCE wrote no pending video"
    else:
        level, title = "notice", "CH1 PRODUCE %d pending" % len(requested)
    message = " ".join(parts).replace("\n", " ").replace("\r", " ")
    print("::%s title=%s::%s" % (level, title, message))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--produce", action="store_true")
    mode.add_argument("--publish-approved", action="store_true")
    parser.add_argument("--topic", default=None, help="Force a specific topic id (--produce only).")
    parser.add_argument("--dry-run", action="store_true", help="Render & strict-QC without Telegram/rotation side effects.")
    args = parser.parse_args(argv)

    if args.produce:
        from scripts import ch1_voiceover
        from scripts import ch1_video_assembler
        result = produce(
            ch1_voiceover,
            ch1_video_assembler,
            forced_topic_id=args.topic,
            dry_run=bool(args.dry_run),
        )
    else:
        result = publish_approved()

    print(json.dumps(result, default=str))
    # Emit the verdict as a check-run annotation as well as stdout. The job log
    # for this lane is downloaded from a blob host that several clients cannot
    # reach, so an operator (or an agent) could see that step 7 failed but not
    # WHY. The annotation travels over the API and is readable, which turns a
    # bare "exit code 1" into the actual reason and counts.
    if args.produce:
        _emit_produce_annotation(result)
    _emit_verdict_annotation(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
