#!/usr/bin/env python3
"""Fail-closed Meta Facebook Page Graph API Video/Reels publisher.

Strictly isolated to Facebook Page credentials (`FB_PAGE_ACCESS_TOKEN`,
`FB_PAGE_ID`) and verified CH2 crosspost outputs.
Refuses unless ALL hold:
  1. `scripts/facebook_crosspost_engine.py` finds >= 1 eligible verified source OR `--video` + `--manifest` pass `facebook_quality_gate`.
  2. `FB_PUBLISH_AUTHORIZED == "true"` AND `FB_PAGE_ACCESS_TOKEN` + `FB_PAGE_ID` exist.
  3. Rendered MP4 exists on disk and `one_roof_publish_outbox` permits a new `(FACEBOOK, fb-page, sha256)` intent.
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
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_render_technical_qc  # noqa: E402
from scripts import facebook_crosspost_engine  # noqa: E402
from scripts import facebook_readiness_gate  # noqa: E402
from scripts import one_roof_publish_outbox as outbox  # noqa: E402
from scripts import telegram_render_dedup  # noqa: E402

GRAPH_VIDEO_BASE = "https://graph-video.facebook.com/v21.0"


def _outbox_root() -> Path:
    custom = os.environ.get("ONE_ROOF_OUTBOX_DIR", "").strip()
    return Path(custom) if custom else (Path(tempfile.gettempdir()) / "one-roof-publish-outbox")


class FacebookPublishRefused(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _send_telegram_fyi(text: str, *, lane: str = "FACEBOOK", event: str = "80% L3 SOLID • Video") -> None:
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


def publish_video(
    video_path: Path,
    *,
    title: str = "Toonbaazi Official Clip",
    description: str = "Original AI-animated Hindi comedy story.",
    dry_run: bool = False,
    root: Path = ROOT,
    require_strict_qc: bool = True,
) -> dict[str, Any]:
    readiness = facebook_readiness_gate.evaluate(root)
    crosspost = facebook_crosspost_engine.build_manifest(root)
    if dry_run:
        return {
            "schema": "FACEBOOK_GRAPH_PUBLISH_RESULT_V1",
            "ok": True,
            "dry_run": True,
            "published": False,
            "readiness": f"{readiness.get('earned')}/{readiness.get('possible')}",
            "eligible_crosspost_count": crosspost.get("eligible_count", 0),
            "authorized_env": os.environ.get("FB_PUBLISH_AUTHORIZED", "").strip().lower() == "true",
            "creds_present": bool(os.environ.get("FB_PAGE_ACCESS_TOKEN") and os.environ.get("FB_PAGE_ID")),
            "video_exists": video_path.is_file(),
        }

    if crosspost.get("eligible_count", 0) < 1:
        raise FacebookPublishRefused("facebook_crosspost_engine reports 0 eligible verified CH2 sources")
    if os.environ.get("FB_PUBLISH_AUTHORIZED", "").strip().lower() != "true":
        raise FacebookPublishRefused("FB_PUBLISH_AUTHORIZED is not 'true' (fail-closed)")
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise FacebookPublishRefused(f"rendered video missing or empty: {video_path}")

    digest = sha256_file(video_path)
    dedup_state_path = root / "state" / "telegram-render-dedup.json"
    dedup_state = telegram_render_dedup.load_state(dedup_state_path)
    if digest in set(dedup_state.get("rejected_video_sha256s") or []):
        raise FacebookPublishRefused("persistent_dedup_blocked:rejected_video_sha256_blocked")
    if any(isinstance(r, dict) and r.get("video_sha256") == digest for r in (dedup_state.get("sent_renders") or [])):
        raise FacebookPublishRefused("persistent_dedup_blocked:duplicate_video_sha256")

    if require_strict_qc:
        media_qc = ch2_render_technical_qc.evaluate_channel_media_qc(
            video_path, orientation="vertical", min_duration_sec=10.0, max_duration_sec=180.0
        )
        if not media_qc.get("ok"):
            raise FacebookPublishRefused(f"strict_media_qc_failed:{media_qc.get('failures')}")

    token = os.environ.get("FB_PAGE_ACCESS_TOKEN", "").strip()
    page_id = os.environ.get("FB_PAGE_ID", "").strip()
    if not token or not page_id:
        raise FacebookPublishRefused("missing FB_PAGE_ACCESS_TOKEN or FB_PAGE_ID")

    outbox_root = _outbox_root()
    intent = outbox.record_intent(outbox_root, "FACEBOOK", "fb-page", digest)
    intent_id = intent["intent_id"]

    boundary = f"----KhattriFB{uuid.uuid4().hex}"
    fields = {"access_token": token, "title": title[:255], "description": description[:2000]}
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"source\"; filename=\"{video_path.name}\"\r\n"
            f"Content-Type: video/mp4\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(video_path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    payload = b"".join(parts)

    try:
        req = urllib.request.Request(
            f"{GRAPH_VIDEO_BASE}/{page_id}/videos",
            data=payload,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            video_id = str(json.loads(resp.read().decode("utf-8")).get("id") or "")
        if not video_id:
            outbox.mark_uncertain(outbox_root, "FACEBOOK", "fb-page", digest, "missing_video_id")
            raise FacebookPublishRefused("Facebook video upload returned no id")
        outbox.mark_completed(outbox_root, "FACEBOOK", "fb-page", digest, f"fb:{video_id}")
        telegram_render_dedup.record_sent_render(
            channel="facebook",
            video_path=video_path,
            quality_verdict="PASS",
            state_path=dedup_state_path,
        )
        _send_telegram_fyi(f"📘 Facebook Page video published: video_id={video_id}")
        return {
            "schema": "FACEBOOK_GRAPH_PUBLISH_RESULT_V1",
            "ok": True,
            "published": True,
            "video_id": video_id,
            "intent_id": intent_id,
        }
    except urllib.error.HTTPError as exc:
        try:
            err_msg = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            err_msg = str(exc)
        outbox.mark_definitive_failure(outbox_root, "FACEBOOK", "fb-page", digest, f"http_{exc.code}")
        raise FacebookPublishRefused(f"Facebook Graph HTTP {exc.code}: {err_msg}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        outbox.mark_uncertain(outbox_root, "FACEBOOK", "fb-page", digest, f"network:{type(exc).__name__}")
        raise FacebookPublishRefused(f"network/upload uncertain: {type(exc).__name__}") from exc
    except Exception as exc:
        if not isinstance(exc, FacebookPublishRefused):
            outbox.mark_definitive_failure(outbox_root, "FACEBOOK", "fb-page", digest, f"error:{type(exc).__name__}")
        else:
            try:
                outbox.mark_definitive_failure(outbox_root, "FACEBOOK", "fb-page", digest, str(exc)[:200])
            except outbox.OutboxError:
                pass
        raise


def verify_credentials() -> dict[str, Any]:
    token = os.environ.get("FB_PAGE_ACCESS_TOKEN", "").strip()
    page_id = os.environ.get("FB_PAGE_ID", "").strip()
    if not token or not page_id:
        raise FacebookPublishRefused("missing FB_PAGE_ACCESS_TOKEN or FB_PAGE_ID")
    req = urllib.request.Request(
        f"https://graph.facebook.com/v21.0/{page_id}?fields=id,name&access_token={urllib.parse.quote(token)}"
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise FacebookPublishRefused(f"FB credential check HTTP {exc.code}: {err[:300]}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise FacebookPublishRefused(f"FB credential check network error: {type(exc).__name__}") from exc
    if not payload.get("id"):
        raise FacebookPublishRefused("FB credential check returned no id")
    return {
        "schema": "FACEBOOK_CREDENTIAL_CHECK_V1",
        "ok": True,
        "page_id": str(payload.get("id")),
        "page_name": str(payload.get("name") or ""),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Facebook Page fail-closed Graph publisher")
    parser.add_argument("--video", default="facebook/production/variants/FB-NATIVE-001.mp4")
    parser.add_argument("--title", default="Toonbaazi Official Clip")
    parser.add_argument("--description", default="Original AI-animated Hindi comedy story.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify-creds", action="store_true")
    args = parser.parse_args(argv)

    try:
        res = publish_video(ROOT / args.video, title=args.title, description=args.description, dry_run=args.dry_run)
        if args.verify_creds:
            cred_check = verify_credentials()
            res["credential_check"] = cred_check
            if os.environ.get("GITHUB_ACTIONS") == "true":
                print(
                    f"::notice::FB verified page_id={cred_check['page_id']} page_name={cred_check['page_name']}",
                    file=sys.stderr,
                )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    except (FacebookPublishRefused, outbox.OutboxError) as exc:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error::{exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "published": False, "refused_reason": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
