#!/usr/bin/env python3
"""Fail-closed Meta Instagram Graph API Reels publisher (RULE 15 Air-Gapped).

Strictly isolated to Instagram's own persona, draft, and Meta Graph credentials
(`IG_GRAPH_ACCESS_TOKEN`, `IG_BUSINESS_ACCOUNT_ID`). Never reads CH1/CH2/CH3/FB.

Supports BOTH upload transports:
  - Direct Resumable Upload (`upload_type=resumable` -> `rupload.facebook.com/ig-api-upload/v21.0/<container_id>`)
    so GitHub Actions can publish rendered local MP4 Reels directly with ZERO manual URL hosting.
  - Optional public `https://` `video_url` if explicitly provided via `--video-url` or `IG_VIDEO_PUBLIC_URL`.

Refuses unless ALL hold:
  1. `scripts/instagram_readiness_gate.py` reports 100/100 readiness.
  2. `scripts/instagram_quality_gate.py` passes with `disclosed_as_ai == True`.
  3. `IG_PUBLISH_AUTHORIZED == "true"` AND `IG_GRAPH_ACCESS_TOKEN` + `IG_BUSINESS_ACCOUNT_ID` exist.
  4. `one_roof_publish_outbox` permits a new `(INSTAGRAM, ig-reels, sha256)` intent.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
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
from scripts import instagram_quality_gate  # noqa: E402
from scripts import instagram_readiness_gate  # noqa: E402
from scripts import one_roof_publish_outbox as outbox  # noqa: E402
from scripts import telegram_render_dedup  # noqa: E402
from scripts.viral_caption_seo_framework import validate_caption_seo_package  # noqa: E402

GRAPH_BASE = "https://graph.facebook.com/v21.0"
RUPLOAD_BASE = "https://rupload.facebook.com/ig-api-upload/v21.0"


def _outbox_root() -> Path:
    custom = os.environ.get("ONE_ROOF_OUTBOX_DIR", "").strip()
    return Path(custom) if custom else (Path(tempfile.gettempdir()) / "one-roof-publish-outbox")


class InstagramPublishRefused(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _send_telegram_fyi(text: str, *, lane: str = "INSTAGRAM", event: str = "100% L5 GOD TIER • Reel") -> None:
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


def _read_http_error(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read().decode("utf-8", errors="replace")[:400]
    except Exception:
        return str(exc)


def publish_reel(
    draft_path: Path,
    video_path: Path,
    *,
    video_url: str = "",
    dry_run: bool = False,
    root: Path = ROOT,
    require_strict_qc: bool = True,
) -> dict[str, Any]:
    # Owner lock first: no lane publishes while config/owner-publish-lock.json
    # says LOCKED. Checked before credentials, before the file, before any call.
    lock = owner_publish_lock.evaluate("instagram")
    if lock.get("authorized") is not True:
        raise InstagramPublishRefused(
            "owner publish lock refuses Instagram: "
            + str(lock.get("state")) + " (" + str(lock.get("reason")) + ")"
        )
    readiness = instagram_readiness_gate.evaluate(root)
    public_url = (video_url or os.environ.get("IG_VIDEO_PUBLIC_URL", "")).strip()
    if dry_run:
        return {
            "schema": "INSTAGRAM_GRAPH_PUBLISH_RESULT_V1",
            "ok": True,
            "dry_run": True,
            "published": False,
            "readiness": f"{readiness.get('earned')}/{readiness.get('possible')}",
            "authorized_env": os.environ.get("IG_PUBLISH_AUTHORIZED", "").strip().lower() == "true",
            "creds_present": bool(os.environ.get("IG_GRAPH_ACCESS_TOKEN") and os.environ.get("IG_BUSINESS_ACCOUNT_ID")),
            "upload_mode": "video_url" if public_url.startswith("https://") else "resumable_binary",
            "video_exists": video_path.is_file(),
        }

    if not readiness.get("ok"):
        raise InstagramPublishRefused(f"instagram_readiness_gate failed: {readiness.get('earned')}/{readiness.get('possible')}")
    if not draft_path.is_file():
        raise InstagramPublishRefused(f"missing draft JSON: {draft_path}")
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    qg = instagram_quality_gate.evaluate_asset(draft)
    if not qg.get("ok"):
        raise InstagramPublishRefused(f"instagram_quality_gate failed: {qg.get('failures')}")
    seo_report = validate_caption_seo_package(
        draft.get("caption_seo"),
        expected_channel="Instagram",
        expected_caption=draft.get("caption") if isinstance(draft.get("caption"), str) else None,
    )
    if not seo_report.get("ok"):
        raise InstagramPublishRefused(f"Instagram caption/SEO package failed: {seo_report.get('failures')}")
    if draft.get("disclosed_as_ai") is not True:
        raise InstagramPublishRefused("disclosed_as_ai must be true")
    if os.environ.get("IG_PUBLISH_AUTHORIZED", "").strip().lower() != "true":
        raise InstagramPublishRefused("IG_PUBLISH_AUTHORIZED is not 'true' (fail-closed)")
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise InstagramPublishRefused(f"rendered reel missing or empty: {video_path}")

    dedup = telegram_render_dedup.check_render_eligibility(
        channel="instagram",
        video_path=video_path,
        draft_path=draft_path,
        state_path=root / "state" / "telegram-render-dedup.json",
        record_blocked=False,
    )
    if not dedup.get("ok"):
        raise InstagramPublishRefused(f"persistent_dedup_blocked:{dedup.get('reason')}")

    if require_strict_qc:
        # Measured on the encoded file, including the luxury tier. The generic
        # floors alone are satisfied by one still pushed slowly, which is the
        # exact Reel the owner does not want on the account.
        media_qc = ch2_render_technical_qc.evaluate_channel_media_qc(
            video_path, orientation="vertical", min_duration_sec=10.0,
            max_duration_sec=180.0, min_distinct_pictures=6, require_luxury=True,
        )
        if not media_qc.get("ok"):
            raise InstagramPublishRefused(f"strict_media_qc_failed:{media_qc.get('failures')}")

    token = os.environ.get("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.environ.get("IG_BUSINESS_ACCOUNT_ID", "").strip()
    if not token or not ig_user_id:
        raise InstagramPublishRefused("missing IG_GRAPH_ACCESS_TOKEN or IG_BUSINESS_ACCOUNT_ID")
    if public_url and not public_url.startswith("https://"):
        raise InstagramPublishRefused("IG_VIDEO_PUBLIC_URL must start with https:// when set")

    digest = sha256_file(video_path)
    outbox_root = _outbox_root()
    intent = outbox.record_intent(outbox_root, "INSTAGRAM", "ig-reels", digest)
    intent_id = intent["intent_id"]
    caption = str(draft.get("caption") or draft.get("hook") or "AI-created visual reel.")[:2200]
    upload_mode = "video_url" if public_url else "resumable_binary"

    try:
        container_params: dict[str, str] = {
            "media_type": "REELS",
            "caption": caption,
            "access_token": token,
        }
        if public_url:
            container_params["video_url"] = public_url
        else:
            container_params["upload_type"] = "resumable"

        create_body = urllib.parse.urlencode(container_params).encode("utf-8")
        req = urllib.request.Request(f"{GRAPH_BASE}/{ig_user_id}/media", data=create_body, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            container_id = str(json.loads(resp.read().decode("utf-8")).get("id") or "")
        if not container_id:
            raise InstagramPublishRefused("Instagram media container creation returned no id")

        if not public_url:
            video_bytes = video_path.read_bytes()
            rupload_req = urllib.request.Request(
                f"{RUPLOAD_BASE}/{container_id}",
                data=video_bytes,
                method="POST",
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(len(video_bytes)),
                    "Content-Type": "application/octet-stream",
                },
            )
            with urllib.request.urlopen(rupload_req, timeout=180) as rup_resp:
                rup_payload = json.loads(rup_resp.read().decode("utf-8"))
            if not rup_payload.get("success", True):
                raise InstagramPublishRefused(f"Instagram resumable upload failed: {rup_payload}")

        final_status = ""
        for _ in range(24):
            st_req = urllib.request.Request(
                f"{GRAPH_BASE}/{container_id}?fields=status_code,status&access_token={urllib.parse.quote(token)}"
            )
            with urllib.request.urlopen(st_req, timeout=20) as st_resp:
                st_payload = json.loads(st_resp.read().decode("utf-8"))
            final_status = str(st_payload.get("status_code") or "")
            if final_status == "FINISHED":
                break
            if final_status in ("ERROR", "EXPIRED"):
                raise InstagramPublishRefused(f"Instagram container processing {final_status}: {st_payload}")
            time.sleep(5)
        if final_status != "FINISHED":
            outbox.mark_uncertain(outbox_root, "INSTAGRAM", "ig-reels", digest, f"container_timeout:{final_status}")
            raise InstagramPublishRefused(f"Instagram media container did not finish in time (status={final_status})")

        pub_body = urllib.parse.urlencode({"creation_id": container_id, "access_token": token}).encode("utf-8")
        pub_req = urllib.request.Request(f"{GRAPH_BASE}/{ig_user_id}/media_publish", data=pub_body, method="POST")
        with urllib.request.urlopen(pub_req, timeout=30) as pub_resp:
            media_id = str(json.loads(pub_resp.read().decode("utf-8")).get("id") or "")
        if not media_id:
            outbox.mark_uncertain(outbox_root, "INSTAGRAM", "ig-reels", digest, "missing_media_id")
            raise InstagramPublishRefused("media_publish returned no id")

        outbox.mark_completed(outbox_root, "INSTAGRAM", "ig-reels", digest, f"ig:{media_id}")
        _send_telegram_fyi(f"📸 Instagram Reel published: media_id={media_id} ({upload_mode})")
        return {
            "schema": "INSTAGRAM_GRAPH_PUBLISH_RESULT_V1",
            "ok": True,
            "published": True,
            "media_id": media_id,
            "intent_id": intent_id,
            "upload_mode": upload_mode,
        }
    except urllib.error.HTTPError as exc:
        err_msg = _read_http_error(exc)
        outbox.mark_definitive_failure(outbox_root, "INSTAGRAM", "ig-reels", digest, f"http_{exc.code}")
        raise InstagramPublishRefused(f"Instagram Graph HTTP {exc.code}: {err_msg}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        outbox.mark_uncertain(outbox_root, "INSTAGRAM", "ig-reels", digest, f"network:{type(exc).__name__}")
        raise InstagramPublishRefused(f"network/publish uncertain: {type(exc).__name__}") from exc
    except Exception as exc:
        if not isinstance(exc, InstagramPublishRefused):
            outbox.mark_definitive_failure(outbox_root, "INSTAGRAM", "ig-reels", digest, f"error:{type(exc).__name__}")
        else:
            try:
                outbox.mark_definitive_failure(outbox_root, "INSTAGRAM", "ig-reels", digest, str(exc)[:200])
            except outbox.OutboxError:
                pass
        raise


def verify_credentials() -> dict[str, Any]:
    token = os.environ.get("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.environ.get("IG_BUSINESS_ACCOUNT_ID", "").strip()
    if not token or not ig_user_id:
        raise InstagramPublishRefused("missing IG_GRAPH_ACCESS_TOKEN or IG_BUSINESS_ACCOUNT_ID")
    req = urllib.request.Request(
        f"{GRAPH_BASE}/{ig_user_id}?fields=id,username&access_token={urllib.parse.quote(token)}"
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise InstagramPublishRefused(f"IG credential check HTTP {exc.code}: {err[:300]}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise InstagramPublishRefused(f"IG credential check network error: {type(exc).__name__}") from exc
    if not payload.get("id"):
        raise InstagramPublishRefused("IG credential check returned no id")
    return {
        "schema": "INSTAGRAM_CREDENTIAL_CHECK_V1",
        "ok": True,
        "ig_id": str(payload.get("id")),
        "username": str(payload.get("username") or ""),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Instagram Reels fail-closed Meta Graph publisher")
    parser.add_argument("--draft", default="instagram/production/drafts/IG-DRAFT-001.json")
    parser.add_argument("--video", default="instagram/production/rendered/IG-DRAFT-001.mp4")
    parser.add_argument("--video-url", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify-creds", action="store_true")
    args = parser.parse_args(argv)

    try:
        res = publish_reel(ROOT / args.draft, ROOT / args.video, video_url=args.video_url, dry_run=args.dry_run)
        if args.verify_creds:
            cred_check = verify_credentials()
            res["credential_check"] = cred_check
            if os.environ.get("GITHUB_ACTIONS") == "true":
                print(
                    f"::notice::IG verified id={cred_check['ig_id']} username=@{cred_check['username']}",
                    file=sys.stderr,
                )
        if res.get("published") and os.environ.get("GITHUB_ACTIONS") == "true":
            print(
                f"::notice::IG Reel published media_id={res.get('media_id')} mode={res.get('upload_mode')}",
                file=sys.stderr,
            )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    except (InstagramPublishRefused, outbox.OutboxError) as exc:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error::{exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "published": False, "refused_reason": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
