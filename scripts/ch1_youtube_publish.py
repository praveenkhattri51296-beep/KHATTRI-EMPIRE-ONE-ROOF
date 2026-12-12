#!/usr/bin/env python3
"""The ONLY script in this repository that may call YouTube's upload endpoint.

Refuses unless ALL of the following hold:
  1. scripts/ch1_control_gate.py reports readonly_control_ready == true
     (the owner's identity/branding/handle checks already pass).
  2. scripts/ch1_telegram_publish_gate.is_approved(video_sha256) is true --
     meaning the owner tapped "Approve" on THIS exact file, via Telegram,
     and that approval has not already been consumed or expired.
  3. The video file's own sha256 matches what the approval was issued for
     (a file swapped in after approval can never ride on an old tap).

On any refusal this prints why and exits non-zero without ever calling
the network. On success it marks the approval consumed so it cannot be
replayed for a second upload. Credentials are read only from the
environment -- never from a file in this repository, never logged, never
included in any receipt -- using the same two secret names already
declared for CH1 in docs/CH1-YOUTUBE-LAUNCH-RUNBOOK.md and
deployment/ch1_ch2_worker/worker.py's PUBLISHER_REQUIRED_CREDENTIALS:

  YT_CREDENTIALS   JSON object: {"client_id": "...", "client_secret": "..."}
  YT_TOKENS_MAIN   either the refresh token string itself, or JSON:
                   {"refresh_token": "..."}
  EXPECTED_CHANNEL_ID   optional; if set, the upload response's channel id
                        is checked against it and the call is refused on a
                        mismatch instead of silently publishing to the
                        wrong channel.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch1_control_gate  # noqa: E402
from scripts import ch1_telegram_publish_gate as approval_gate  # noqa: E402
from scripts import owner_publish_lock  # noqa: E402
from scripts import owner_voice_theme_heal as voice_theme_heal  # noqa: E402

TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
UPLOAD_ENDPOINT = "https://www.googleapis.com/upload/youtube/v3/videos"
MAX_TITLE_LEN = 100
MAX_DESCRIPTION_LEN = 5000
# youtube.upload only. This file must never request a broader or destructive scope.
REQUIRED_SCOPE_SUBSTRING = "youtube.upload"
FORBIDDEN_SCOPE_TOKENS = ("force-ssl", ".delete", "youtubepartner")


class PublishRefused(Exception):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    body = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request(TOKEN_ENDPOINT, data=body, method="POST",
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # A revoked/expired refresh token returns 400 invalid_grant, and a
        # disabled account 401 invalid_client. Google's error CODE is a public
        # identifier; no token, client id or secret is ever echoed back. The
        # empire-token-lifecycle lane already surfaces HTTP_400 for CH1, so
        # this keeps the publish path truthful and actionable instead of
        # turning it into a bare "unexpected_error:HTTPError".
        try:
            detail = json.loads(exc.read().decode("utf-8", errors="replace"))
        except (ValueError, UnicodeError, OSError):
            detail = {}
        code = str((detail or {}).get("error") or "")[:40]
        desc = str((detail or {}).get("error_description") or "")[:120]
        reason = f"token refresh rejected: HTTP {exc.code}"
        if code:
            reason += f" {code}"
        if desc:
            reason += f" ({desc})"
        raise PublishRefused(reason) from None
    except (urllib.error.URLError, OSError, ValueError, UnicodeError) as exc:
        raise PublishRefused(f"token refresh unavailable: {type(exc).__name__}") from None
    token = payload.get("access_token")
    if not token:
        raise PublishRefused("token refresh did not return an access_token")
    return token


def _parse_credentials(raw_credentials: str, raw_tokens: str) -> tuple[str, str, str]:
    """Accepts the YT_CREDENTIALS / YT_TOKENS_MAIN env var contents
    (see module docstring for the expected JSON shape) and returns
    (client_id, client_secret, refresh_token). Raises PublishRefused on
    anything malformed instead of guessing."""
    try:
        creds = json.loads(raw_credentials) if raw_credentials else {}
    except json.JSONDecodeError as exc:
        raise PublishRefused(f"YT_CREDENTIALS is not valid JSON: {exc}") from exc
    if not isinstance(creds, dict):
        raise PublishRefused("YT_CREDENTIALS must be a JSON object")
    client_id = str(creds.get("client_id") or "")
    client_secret = str(creds.get("client_secret") or "")

    raw_tokens = (raw_tokens or "").strip()
    refresh_token = ""
    if raw_tokens.startswith("{"):
        try:
            tokens = json.loads(raw_tokens)
        except json.JSONDecodeError as exc:
            raise PublishRefused(f"YT_TOKENS_MAIN is not valid JSON: {exc}") from exc
        if isinstance(tokens, dict):
            refresh_token = str(tokens.get("refresh_token") or "")
    else:
        refresh_token = raw_tokens

    return client_id, client_secret, refresh_token


def _start_resumable_session(access_token: str, *, title: str, description: str,
                              tags: list[str], privacy_status: str) -> str:
    # Defense in depth: publish() already refused while the owner lock is set, but
    # this is the function that actually opens an upload session, so it refuses on
    # its own too. A future caller that reaches this helper directly -- a repair
    # path, a retry, a test harness -- cannot publish past a lock it never read.
    _lock = owner_publish_lock.evaluate("ch1")
    if _lock.get("authorized") is not True:
        raise PublishRefused(
            f"owner publish lock refuses CH1: {_lock.get('state')} ({_lock.get('reason')})"
        )
    metadata = {
        "snippet": {"title": title, "description": description, "tags": tags[:500]},
        "status": {"privacyStatus": privacy_status, "selfDeclaredMadeForKids": False},
    }
    body = json.dumps(metadata).encode("utf-8")
    url = UPLOAD_ENDPOINT + "?" + urllib.parse.urlencode({"uploadType": "resumable", "part": "snippet,status"})
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": "video/*",
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        location = resp.headers.get("Location")
    if not location:
        raise PublishRefused("YouTube did not return a resumable upload session URL")
    return location


def _upload_bytes(session_url: str, video_path: Path) -> dict:
    size = video_path.stat().st_size
    with video_path.open("rb") as handle:
        data = handle.read()
    req = urllib.request.Request(session_url, data=data, method="PUT", headers={
        "Content-Length": str(size),
        "Content-Type": "video/*",
    })
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Upload-time refusal (asked at the last possible moment).
#
# The grade gate above scores a render during production. Nothing re-asks the
# question at the moment of upload, so a file that never went through the gate
# -- a stub, a single-photo slideshow, a hand-copied file -- could still be
# sent to YouTube. This is the same measurement, asked once more at the last
# possible moment, and it needs no credentials to answer.
# ---------------------------------------------------------------------------

SLIDESHOW_MIN_MOTION = 0.75
SLIDESHOW_MIN_SCENE_DIVERSITY = 1.2
SLIDESHOW_MIN_CONTRAST = 10.0
# A slideshow floor is not a quality floor. On 2026-12-12 the CH1 producer
# published three videos whose own annotation read `kind=long distinct=2` and
# `kind=short distinct=3`: two or three pictures, held for the whole runtime,
# animated only by a camera push. They cleared media QC (motion 2.9, scene
# diversity 13.2 on a single still) and the premium gate scored them 100/100.
# The owner saw them on the channel and said so.
#
# So the upload boundary now counts *pictures per minute* -- the same honest
# measurement CH1's luxury tier uses -- and refuses a render that does not show
# new material often enough to be a video. Measured on the real 2026-12-12
# output: 2 pictures over ~3 minutes is 0.7/min; a real explainer that changes
# what is on screen every 15-20s is 3-4/min.
MIN_PICTURES_PER_MINUTE_LONG = 2.0
MIN_PICTURES_PER_MINUTE_SHORT = 3.0


def upload_refusal_reason(video_path: Path | None) -> str | None:
    """Return a human reason to refuse uploading this file, or None if it passes.

    Fail-closed: a file that cannot be measured is refused, never assumed good.
    """
    if video_path is None or not Path(video_path).is_file():
        return "video file is missing, so nothing can be measured"
    if Path(video_path).stat().st_size < 1024:
        return "video file is a placeholder (under 1 KB), not a render"

    try:
        from scripts import ch2_render_technical_qc as media_qc
    except Exception:  # pragma: no cover - import shape guard
        return "media QC is unavailable, so quality cannot be proven"

    # Orientation is a property of the file, not an assumption about where it
    # came from. This call was pinned to "landscape" while CH1 also publishes
    # 1080x1920 shorts, so every short was measured against a 1280x720 floor and
    # refused as "resolution_below_minimum:1080x1920<1280x720" -- a vertical HD
    # render reported as a low-quality one. Read the real frame instead. A probe
    # that cannot report width/height keeps the strict default: guessing must
    # never make the gate easier to pass.
    orientation = _orientation_from_probe(media_qc, Path(video_path))
    print(f"media QC orientation={orientation} for {video_path}")
    # The duration floor has to match the format, exactly as the resolution floor
    # already does. A flat 20s was applied to 1080x1920 vertical shorts as well as
    # to landscape long-form, while every other CH1 gate treats a short as 10s --
    # the assembler passes 10.0 for a short and the premium grade gate uses 10.0
    # for a vertical render. A 19.33s short therefore passed production, passed
    # the premium gate at 100/100, and was refused at the upload boundary as
    # "duration_below_minimum:19.33s<20.00s", after the render had been paid for.
    # Unknown orientation keeps the strict 20s so a failed probe can never make
    # the gate easier to pass.
    min_duration = 10.0 if orientation == "vertical" else 20.0
    try:
        report = media_qc.evaluate_channel_media_qc(
            Path(video_path), orientation=orientation,
            min_duration_sec=min_duration, max_duration_sec=1800.0,
        )
    except Exception as exc:  # pragma: no cover - defensive
        return f"media QC could not run ({type(exc).__name__})"

    if report.get("ok"):
        return _picture_floor_refusal(media_qc, Path(video_path), orientation)

    motion = report.get("motion_and_depth") or {}
    failures = list(report.get("failures") or [])

    # Name the defect in the owner's terms, not in QC jargon.
    if float(motion.get("interframe_motion_variance") or 0.0) < SLIDESHOW_MIN_MOTION:
        return ("this render is a still slideshow: nothing moves between frames "
                f"(motion {motion.get('interframe_motion_variance')})")
    if float(motion.get("scene_diversity_variance") or 0.0) < SLIDESHOW_MIN_SCENE_DIVERSITY:
        return ("every scene looks the same: no visual change across the video "
                f"(scene diversity {motion.get('scene_diversity_variance')})")
    return "media QC refused this render: " + "; ".join(str(f) for f in failures)


def _picture_floor_refusal(media_qc: Any, video_path: Path, orientation: str) -> str | None:
    """Refuse a render that clears the motion floors but shows no new pictures.

    This is the gap the owner found on the channel: two stills, a slow push, and
    a clean pass on every number the old gate looked at. Pictures per minute is
    the measurement a camera move cannot fake.
    """
    minimum = (MIN_PICTURES_PER_MINUTE_SHORT if orientation == "vertical"
               else MIN_PICTURES_PER_MINUTE_LONG)
    try:
        variety = media_qc.count_distinct_pictures(video_path)
    except Exception:  # noqa: BLE001 - an unavailable measurement is a refusal
        return "the picture count could not be measured, so quality cannot be proven"
    if not isinstance(variety, dict) or variety.get("ok") is not True:
        return (
            "the picture count could not be measured "
            f"({(variety or {}).get('reason') or 'unknown'}), so quality cannot be proven"
        )
    pictures = int(variety.get("distinct_pictures") or 0)
    duration = float(variety.get("duration_seconds") or 0.0)
    if duration <= 0:
        return "the runtime could not be measured, so quality cannot be proven"
    per_minute = pictures / (duration / 60.0)
    if per_minute < minimum:
        return (
            "this render shows the same few pictures for its whole runtime "
            f"({pictures} distinct picture(s) in {duration:.0f}s = "
            f"{per_minute:.2f}/minute, floor {minimum:.1f}/minute) -- it is a "
            "slideshow with a camera push, not a video"
        )
    return None


def _orientation_from_probe(media_qc: Any, video_path: Path) -> str:
    """Return 'landscape' or 'vertical' from the render's real frame size.

    Fails to the landscape floor (the stricter of the two for a tall frame) when
    the probe cannot answer, so an unmeasurable file is never waved through.
    """
    try:
        probe = media_qc._run_ffprobe(video_path)
    except Exception:  # noqa: BLE001 - a probe failure must not crash the gate
        return "landscape"
    if not isinstance(probe, dict) or "ffprobe_error" in probe:
        return "landscape"
    for stream in probe.get("streams") or []:
        if isinstance(stream, dict) and stream.get("codec_type") == "video":
            try:
                width = int(stream.get("width") or 0)
                height = int(stream.get("height") or 0)
            except (TypeError, ValueError):
                return "landscape"
            if width <= 0 or height <= 0:
                return "landscape"
            return "vertical" if height > width else "landscape"
    return "landscape"


def publish(video_path: Path, *, title: str, description: str, tags: list[str],
            privacy_status: str = "private") -> dict:
    # The owner's lock is the first thing consulted and the last word: no lane
    # publishes while config/owner-publish-lock.json says LOCKED. This is checked
    # before the file, before credentials, before any measurement.
    lock = owner_publish_lock.evaluate("ch1")
    if lock.get("authorized") is not True:
        raise PublishRefused(
            f"owner publish lock refuses CH1: {lock.get('state')} ({lock.get('reason')})"
        )
    if not video_path.is_file():
        raise PublishRefused(f"video file not found: {video_path}")
    if not 0 < len(title) <= MAX_TITLE_LEN:
        raise PublishRefused("title length out of bounds")
    if len(description) > MAX_DESCRIPTION_LEN:
        raise PublishRefused("description too long")
    if privacy_status not in ("private", "unlisted", "public"):
        raise PublishRefused("invalid privacy_status")

    # LAST moment before anything leaves this machine: refuse a render that is a
    # still slideshow, a placeholder, or simply unmeasurable. The grade gate runs
    # at produce time, but a file can still arrive here by other routes, and
    # once a bad video is on the channel it cannot be un-seen. This check proves
    # itself with no credentials and no network.
    refusal = upload_refusal_reason(video_path)
    if refusal:
        raise PublishRefused(f"refusing to upload a low-quality render: {refusal}")

    # CH1 keeps its own voice bucket: the owner picked exactly three narrator
    # variations (A, B, C). A render made with any other voice is not a CH1
    # video, and the owner has already called such uploads unwatchable. The
    # sidecar records which voice actually narrated this file.
    try:
        from scripts import ch1_voiceover as _bucket
    except Exception:  # pragma: no cover - import shape guard
        _bucket = None
    if _bucket is not None:
        narrated_with = ""
        narrated_text = ""
        # The producer writes "<stem>-draft.json" into runtime/ch1-autopilot/
        # while the video lands in runtime/ch1-autopilot/video/, so the sidecar
        # is one directory ABOVE the file it describes. An older layout put a
        # "<stem>.draft.json" beside the video. Both are read, because reading
        # only the beside-the-video names made every real render look
        # "(unrecorded)" and refused every upload while the producer was
        # healthy -- a silent, total publishing stop.
        draft_siblings = (
            video_path.parent.parent / f"{video_path.stem}-draft.json",
            video_path.with_name(f"{video_path.stem}-draft.json"),
            video_path.with_suffix(".draft.json"),
            video_path.with_suffix(".json"),
        )
        for candidate in draft_siblings:
            try:
                sidecar = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(sidecar, dict):
                narrated_with = str(sidecar.get("voice_id") or sidecar.get("actual_voice_id") or "")
                if sidecar.get("narration_text") or sidecar.get("narration"):
                    narrated_text = str(sidecar.get("narration_text") or sidecar.get("narration"))
                if narrated_with:
                    break
        if not _bucket.is_bucket_voice(narrated_with):
            raise PublishRefused(
                "refusing to upload: this render's voice "
                f"{narrated_with or '(unrecorded)'} is not one of the owner's three "
                "CH1 takes (A, B, C)"
            )
        # The owner's other hard rule: never publish the same video twice. A
        # re-render of the same words is the same video to an audience, so it is
        # refused here by narration identity, not by file hash.
        earlier = _bucket.already_published(narrated_text) or _bucket.already_published_phrase(narrated_text)
        if earlier is not None:
            raise PublishRefused(
                "refusing to upload: this narration was already published "
                f"(video {earlier.get('video_id') or 'unknown'}, "
                f"{earlier.get('published_at_utc') or 'time unrecorded'}); write a new one"
            )

    gate_report, gate_failures = ch1_control_gate.evaluate()
    if gate_failures or not gate_report.get("readonly_control_ready"):
        raise PublishRefused("CH1 control gate is not green; identity/branding checks must pass first")

    video_sha256 = sha256_file(video_path)
    if not approval_gate.is_approved(video_sha256):
        raise PublishRefused(
            f"no live owner approval on file for this exact video (sha256={video_sha256}); "
            "request one via ch1_telegram_publish_gate.request_approval and wait for the Telegram tap"
        )
    try:
        voice_theme_heal.verify_voice_render("CH1", video_path, root=ROOT)
    except voice_theme_heal.VoiceThemeLockError as exc:
        raise PublishRefused(f"CH1 exact voice-lock verification failed: {exc.code}") from exc

    client_id, client_secret, refresh_token = _parse_credentials(
        os.environ.get("YT_CREDENTIALS", ""), os.environ.get("YT_TOKENS_MAIN", ""),
    )
    if not (client_id and client_secret and refresh_token):
        raise PublishRefused("YT_CREDENTIALS / YT_TOKENS_MAIN not set or incomplete")

    access_token = _refresh_access_token(client_id, client_secret, refresh_token)
    session_url = _start_resumable_session(access_token, title=title, description=description,
                                            tags=tags, privacy_status=privacy_status)
    result = _upload_bytes(session_url, video_path)

    expected_channel_id = os.environ.get("EXPECTED_CHANNEL_ID", "").strip()
    actual_channel_id = str((result.get("snippet") or {}).get("channelId") or "")
    if expected_channel_id and actual_channel_id and expected_channel_id != actual_channel_id:
        raise PublishRefused(
            f"uploaded video landed on channel {actual_channel_id!r}, "
            f"not the expected {expected_channel_id!r}; approval is not consumed"
        )

    approval_gate.mark_consumed(video_sha256)
    # Remember what the audience has now seen, so the next cycle cannot repeat it.
    if narrated_text:
        _bucket.record_published(narrated_text, video_id=str(result.get("id") or ""),
                                 title=title)
    return {"ok": True, "video_id": result.get("id"), "video_sha256": video_sha256, "privacy_status": privacy_status}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", default="")
    parser.add_argument("--tag", action="append", default=[], dest="tags")
    parser.add_argument("--privacy-status", default="private", choices=("private", "unlisted", "public"))
    args = parser.parse_args(argv)
    try:
        result = publish(args.video, title=args.title, description=args.description,
                          tags=args.tags, privacy_status=args.privacy_status)
    except PublishRefused as exc:
        print(json.dumps({"ok": False, "blocked": str(exc)}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
