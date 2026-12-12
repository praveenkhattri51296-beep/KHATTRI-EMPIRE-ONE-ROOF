#!/usr/bin/env python3
"""Fail-closed YouTube Shorts publisher for CH3 (Research Desk).

Isolated from CH1 and CH2 (`CH3_YT_*` credentials only, never shared).
Refuses unless ALL hold:
  1. `scripts/ch3_readiness_gate.py` reports 100/100 readiness.
  2. `scripts/ch3_fact_check_gate.py` and `scripts/ch3_quality_gate.py` pass on `draft_path`.
  3. `CH3_PUBLISH_AUTHORIZED == "true"` AND `config/owner-khattri-priority-loyalty-charter.json` exists.
  4. Rendered MP4 exists on disk and `one_roof_publish_outbox` allows a new intent for `(CH3, ch3-youtube, sha256)`.
  5. Isolated CH3 OAuth credentials (`CH3_YT_CREDENTIALS` + `CH3_YT_TOKENS_MAIN`) are valid.

Supports `--dry-run` for safe workflow preflight without calling YouTube.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import owner_publish_lock  # noqa: E402
from scripts import ch2_render_technical_qc  # noqa: E402
from scripts import ch3_fact_check_gate  # noqa: E402
from scripts import ch3_quality_gate  # noqa: E402
from scripts import ch3_readiness_gate  # noqa: E402
from scripts import empire_token_lifecycle as token_lifecycle  # noqa: E402
from scripts import one_roof_publish_outbox as outbox  # noqa: E402
from scripts import owner_voice_theme_heal as voice_theme_heal  # noqa: E402
from scripts import telegram_render_dedup  # noqa: E402
from scripts.viral_caption_seo_framework import validate_caption_seo_package  # noqa: E402

TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
UPLOAD_ENDPOINT = "https://www.googleapis.com/upload/youtube/v3/videos"


def _outbox_root() -> Path:
    custom = os.environ.get("ONE_ROOF_OUTBOX_DIR", "").strip()
    return Path(custom) if custom else (Path(tempfile.gettempdir()) / "one-roof-publish-outbox")


class Ch3PublishRefused(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_oauth_env() -> tuple[str, str, str]:
    creds_raw = os.environ.get("CH3_YT_CREDENTIALS", "").strip()
    tok_raw = os.environ.get("CH3_YT_TOKENS_MAIN", "").strip()
    if not creds_raw or not tok_raw:
        raise Ch3PublishRefused("missing CH3_YT_CREDENTIALS or CH3_YT_TOKENS_MAIN")
    parsed, diag = token_lifecycle._parse_yt_creds(creds_raw, tok_raw)
    if parsed:
        cid, csec, rtok = parsed
        if not csec:
            raise Ch3PublishRefused("CH3_YT_CREDENTIALS missing client_id/client_secret")
        return cid, csec, rtok
    raise Ch3PublishRefused(f"CH3_YT_CREDENTIALS invalid ({diag})")


def _refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_ENDPOINT,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    tok = payload.get("access_token")
    if not tok:
        raise Ch3PublishRefused("token refresh returned no access_token")
    return str(tok)


def _send_telegram_fyi(text: str, *, lane: str = "CH3", event: str = "100% L5 GOD TIER • Upload") -> None:
    try:
        from scripts import empire_event_notifier

        empire_event_notifier.notify_event(lane=lane, event=event, summary=text, status="OK")
        return
    except Exception:  # noqa: BLE001
        pass
    bot = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not bot or not chat:
        return
    try:
        body = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{bot}/sendMessage",
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:  # noqa: BLE001
        pass


def check_preflight(draft_path: Path, video_path: Path, *, root: Path = ROOT) -> dict[str, Any]:
    try:
        voice_theme_heal.verify_voice_render("CH3", video_path, root=root)
    except voice_theme_heal.VoiceThemeLockError as exc:
        raise Ch3PublishRefused(f"CH3 exact voice-lock verification failed: {exc.code}") from exc
    readiness = ch3_readiness_gate.evaluate(root)
    if not readiness.get("ok"):
        raise Ch3PublishRefused(f"ch3_readiness_gate failed: {readiness.get('earned')}/{readiness.get('possible')}")

    if not draft_path.is_file():
        raise Ch3PublishRefused(f"missing draft JSON: {draft_path}")
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    fc = ch3_fact_check_gate.evaluate_asset(draft)
    if not fc.get("ok"):
        raise Ch3PublishRefused(f"ch3_fact_check_gate failed: {fc.get('failures')}")
    voice_identity = None
    vi_path = root / "config" / "ch3-voice-identity.json"
    if vi_path.is_file():
        try:
            voice_identity = json.loads(vi_path.read_text(encoding="utf-8"))
        except Exception:
            voice_identity = None
    qg = (
        ch3_quality_gate.evaluate_asset(draft, voice_identity=voice_identity, root=root)
        if hasattr(ch3_quality_gate, "evaluate_asset")
        else {"ok": True}
    )
    if not qg.get("ok"):
        raise Ch3PublishRefused(f"ch3_quality_gate failed: {qg.get('failures')}")
    seo_report = validate_caption_seo_package(
        draft.get("caption_seo"),
        expected_channel="CH3",
        expected_caption=draft.get("caption") if isinstance(draft.get("caption"), str) else None,
    )
    if not seo_report.get("ok"):
        raise Ch3PublishRefused(f"CH3 caption/SEO package failed: {seo_report.get('failures')}")
    if draft.get("title") and draft.get("title") != draft["caption_seo"].get("seo_title"):
        raise Ch3PublishRefused("CH3 title does not match the source-bound SEO title")

    if not (root / "config" / "owner-khattri-priority-loyalty-charter.json").is_file():
        raise Ch3PublishRefused("owner loyalty charter missing")
    if os.environ.get("CH3_PUBLISH_AUTHORIZED", "").strip().lower() != "true":
        raise Ch3PublishRefused("CH3_PUBLISH_AUTHORIZED is not 'true' (fail-closed)")
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise Ch3PublishRefused(f"rendered video missing or empty: {video_path}")

    dedup_state = root / "state" / "telegram-render-dedup.json"
    dedup = telegram_render_dedup.check_render_eligibility(
        channel="ch3",
        video_path=video_path,
        draft_path=draft_path,
        state_path=dedup_state,
        record_blocked=False,
    )
    if not dedup.get("ok"):
        raise Ch3PublishRefused(f"persistent_dedup_blocked:{dedup.get('reason')}")

    return {
        "draft": draft,
        "video_sha256": sha256_file(video_path),
        "readiness_score": f"{readiness.get('earned')}/{readiness.get('possible')}",
        "dedup": dedup,
    }


def _publish_video_core(
    draft_path: Path,
    video_path: Path,
    *,
    dry_run: bool = False,
    privacy: str = "unlisted",
    root: Path = ROOT,
    require_strict_qc: bool = True,
) -> dict[str, Any]:
    if dry_run:
        readiness = ch3_readiness_gate.evaluate(root)
        return {
            "schema": "CH3_YOUTUBE_PUBLISH_RESULT_V1",
            "ok": True,
            "dry_run": True,
            "published": False,
            "readiness": f"{readiness.get('earned')}/{readiness.get('possible')}",
            "authorized_env": os.environ.get("CH3_PUBLISH_AUTHORIZED", "").strip().lower() == "true",
            "creds_present": bool(os.environ.get("CH3_YT_CREDENTIALS") and os.environ.get("CH3_YT_TOKENS_MAIN")),
            "video_exists": video_path.is_file(),
        }

    # Defense in depth: publish_video() already refused while the owner lock is
    # set. This core is the function that reaches the upload endpoint, so it
    # checks the same lock itself rather than trusting its only current caller.
    _lock = owner_publish_lock.evaluate("ch3")
    if _lock.get("authorized") is not True:
        raise Ch3PublishRefused(
            f"owner publish lock refuses CH3: {_lock.get('state')} ({_lock.get('reason')})"
        )

    pre = check_preflight(draft_path, video_path, root=root)
    if require_strict_qc:
        # The luxury tier is enforced here as well as at render time (#593).
        # The renderer is not the only way a file can arrive at this function,
        # and a flat render must never be able to skip the measurement that
        # exists to stop it.
        media_qc = ch2_render_technical_qc.evaluate_channel_media_qc(
            video_path, orientation="vertical", min_duration_sec=10.0,
            max_duration_sec=180.0, min_distinct_pictures=6, require_luxury=True,
        )
        if not media_qc.get("ok"):
            raise Ch3PublishRefused(f"strict_media_qc_failed:{media_qc.get('failures')}")
    client_id, client_secret, refresh_token = _parse_oauth_env()
    draft = pre["draft"]
    digest = pre["video_sha256"]

    outbox_root = _outbox_root()
    intent = outbox.record_intent(outbox_root, "CH3", "ch3-youtube", digest)
    intent_id = intent["intent_id"]

    try:
        access_token = _refresh_access_token(client_id, client_secret, refresh_token)
        caption_seo = draft["caption_seo"]
        title = str(caption_seo.get("seo_title") or draft.get("title") or "CH3 Research Desk Short")[:100]
        description = str(caption_seo["caption"])[:5000]
        tags = [str(term) for term in caption_seo["search_terms"]]
        metadata = {
            "snippet": {"title": title, "description": description, "tags": tags, "categoryId": "27"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        }
        init_req = urllib.request.Request(
            f"{UPLOAD_ENDPOINT}?uploadType=resumable&part=snippet,status",
            data=json.dumps(metadata).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=utf-8",
                "X-Upload-Content-Length": str(video_path.stat().st_size),
                "X-Upload-Content-Type": "video/mp4",
            },
        )
        with urllib.request.urlopen(init_req, timeout=30) as init_resp:
            upload_url = init_resp.headers.get("Location")
        if not upload_url:
            raise Ch3PublishRefused("YouTube resumable init did not return Location header")

        put_req = urllib.request.Request(
            upload_url,
            data=video_path.read_bytes(),
            method="PUT",
            headers={"Content-Type": "video/mp4"},
        )
        with urllib.request.urlopen(put_req, timeout=300) as put_resp:
            resp_json = json.loads(put_resp.read().decode("utf-8"))
        video_id = str(resp_json.get("id") or "")
        expected_ch = os.environ.get("CH3_EXPECTED_CHANNEL_ID", "").strip()
        actual_ch = str((resp_json.get("snippet") or {}).get("channelId") or "")
        if expected_ch and actual_ch and actual_ch != expected_ch:
            outbox.mark_uncertain(outbox_root, "CH3", "ch3-youtube", digest, "channel_id_mismatch")
            raise Ch3PublishRefused(f"channel mismatch: expected {expected_ch}, got {actual_ch}")

        outbox.mark_completed(outbox_root, "CH3", "ch3-youtube", digest, f"yt:{video_id}")
        _send_telegram_fyi(f"📡 CH3 Research Desk uploaded: https://youtu.be/{video_id} ({privacy})")
        return {
            "schema": "CH3_YOUTUBE_PUBLISH_RESULT_V1",
            "ok": True,
            "published": True,
            "video_id": video_id,
            "privacy": privacy,
            "intent_id": intent_id,
        }
    except urllib.error.HTTPError as exc:
        try:
            err_msg = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            err_msg = str(exc)
        outbox.mark_definitive_failure(outbox_root, "CH3", "ch3-youtube", digest, f"http_{exc.code}")
        raise Ch3PublishRefused(f"YouTube API HTTP {exc.code}: {err_msg}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        outbox.mark_uncertain(outbox_root, "CH3", "ch3-youtube", digest, f"network:{type(exc).__name__}")
        raise Ch3PublishRefused(f"network/upload uncertain: {type(exc).__name__}") from exc
    except Exception as exc:
        if not isinstance(exc, Ch3PublishRefused):
            outbox.mark_definitive_failure(outbox_root, "CH3", "ch3-youtube", digest, f"error:{type(exc).__name__}")
        else:
            try:
                outbox.mark_definitive_failure(outbox_root, "CH3", "ch3-youtube", digest, str(exc)[:200])
            except outbox.OutboxError:
                pass
        raise


def publish_video(
    draft_path: Path,
    video_path: Path,
    *,
    dry_run: bool = False,
    privacy: str = "unlisted",
    root: Path = ROOT,
    require_strict_qc: bool = True,
) -> dict[str, Any]:
    """Voice-lock wrapper around the unchanged CH3 gates and YouTube uploader."""
    # Owner lock first: no lane publishes while config/owner-publish-lock.json
    # says LOCKED. Checked before credentials, before the file, before any call.
    lock = owner_publish_lock.evaluate("ch3")
    if lock.get("authorized") is not True:
        raise Ch3PublishRefused(
            "owner publish lock refuses CH3: "
            + str(lock.get("state")) + " (" + str(lock.get("reason")) + ")"
        )
    if dry_run:
        return _publish_video_core(
            draft_path,
            video_path,
            dry_run=True,
            privacy=privacy,
            root=root,
            require_strict_qc=require_strict_qc,
        )
    repair_count = 0

    def rerender(exact_voice_id: str, old_path: Path) -> Path:
        nonlocal repair_count
        repair_count += 1
        if repair_count > voice_theme_heal.MAX_REPAIR_ATTEMPTS:
            raise Ch3PublishRefused("voice repair attempt budget exceeded")
        repair_path = old_path.with_name(f"{old_path.stem}.voice-repair-{repair_count}.mp4")
        from scripts import ch3_asset_render_engine, empire_premium_grade_gate

        render_report = ch3_asset_render_engine.produce_daily_short(
            draft_path,
            out_video=repair_path,
            root=root,
            enable_tts=True,
        )
        if not render_report.get("ok"):
            raise Ch3PublishRefused(f"CH3 exact-voice repair render failed: {render_report.get('reason')}")
        observed = (render_report.get("render") or {}).get("actual_voice_id")
        if observed != exact_voice_id:
            raise Ch3PublishRefused("CH3 repair renderer did not report the exact approved voice")
        draft = json.loads(Path(draft_path).read_text(encoding="utf-8"))
        premium = empire_premium_grade_gate.evaluate("CH3", video_path=repair_path, draft=draft)
        if not premium.get("ok"):
            raise Ch3PublishRefused(f"CH3 premium gate failed after voice repair: {premium.get('failures')}")
        empire_premium_grade_gate.record_audit({
            "channel": "CH3",
            "ok": premium.get("ok"),
            "score": premium.get("score"),
            "verdict": premium.get("verdict"),
            "graded_at_utc": premium.get("graded_at_utc"),
            "subject": str(draft.get("slot_id") or repair_path.name),
            "failed_criteria": [row["criterion"] for row in premium.get("breakdown", []) if not row.get("passed")],
        })
        return repair_path

    try:
        return voice_theme_heal.publish_after_voice_lock(
            "CH3",
            video_path,
            rerender=rerender,
            publish=lambda locked_path: {
                **_publish_video_core(
                    draft_path,
                    locked_path,
                    dry_run=dry_run,
                    privacy=privacy,
                    root=root,
                    require_strict_qc=require_strict_qc,
                ),
                "uploaded_video_path": str(locked_path),
            },
            root=root,
        )
    except voice_theme_heal.VoiceThemeLockError as exc:
        raise Ch3PublishRefused(f"CH3 voice-lock gate failed: {exc.code}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CH3 YouTube fail-closed publisher")
    parser.add_argument("--draft", default="ch3/production/drafts/CH3-DRAFT-001.json")
    parser.add_argument("--video", default="ch3/production/rendered/CH3-DRAFT-001.mp4")
    parser.add_argument("--privacy", default="unlisted", choices=["private", "unlisted", "public"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    try:
        res = publish_video(ROOT / args.draft, ROOT / args.video, dry_run=args.dry_run, privacy=args.privacy)
        if res.get("published") and os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::notice::CH3 uploaded video_id={res.get('video_id')} privacy={res.get('privacy')}", file=sys.stderr)
        elif res.get("dry_run") and os.environ.get("GITHUB_ACTIONS") == "true":
            print(
                f"::notice::CH3 dry-run ok authorized={res.get('authorized_env')} creds={res.get('creds_present')} video_exists={res.get('video_exists')}",
                file=sys.stderr,
            )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    except (Ch3PublishRefused, outbox.OutboxError) as exc:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error::{exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "published": False, "refused_reason": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
