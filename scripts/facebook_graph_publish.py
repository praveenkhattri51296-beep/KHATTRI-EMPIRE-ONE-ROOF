#!/usr/bin/env python3
"""Fail-closed Meta Facebook Page Graph API Video/Reels publisher.

Strictly isolated to Facebook Page credentials (`FB_PAGE_ACCESS_TOKEN`,
`FB_PAGE_ID`) and separately released CH2 sources. A live post uses exactly one
hash-verified Facebook-native variant. The Facebook SEO title may populate the
video title, while the Graph description remains the exact CH2 release-bound
`page_post_text`; a recommended caption is never silently substituted.
Refuses unless ALL hold:
  1. `facebook_crosspost_engine` verifies an eligible CH2 source and
     `facebook_posting_automation` verifies the selected native variant, its
     exact source-copy binding, and the channel-bound SEO recommendation.
  2. `FB_PUBLISH_AUTHORIZED == "true"` AND `FB_PAGE_ACCESS_TOKEN` + `FB_PAGE_ID` exist.
  3. The rendered MP4 still matches its manifest hash and `one_roof_publish_outbox`
     permits a new `(FACEBOOK, fb-page, sha256)` intent.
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
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import owner_publish_lock  # noqa: E402
from scripts import ch2_render_technical_qc  # noqa: E402
from scripts import facebook_crosspost_engine  # noqa: E402
from scripts import facebook_posting_automation  # noqa: E402
from scripts import facebook_readiness_gate  # noqa: E402
from scripts import one_roof_publish_outbox as outbox  # noqa: E402
from scripts import telegram_render_dedup  # noqa: E402
from scripts.viral_caption_seo_framework import build_caption_seo, validate_caption_seo_package  # noqa: E402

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


def _owner_page_binding_approved(root: Path) -> bool:
    """Read the explicit local owner-binding gate without following links."""
    relative = PurePosixPath("channel-kits", "facebook", "kit.json")
    try:
        resolved_root = root.resolve(strict=True)
        cursor = resolved_root
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return False
        path = cursor.resolve(strict=True)
        if not path.is_relative_to(resolved_root) or not path.is_file():
            return False
        kit = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError, ValueError):
        return False
    publishing = kit.get("publishing") if isinstance(kit, dict) else None
    return (
        isinstance(kit, dict)
        and kit.get("schema") == "CHANNEL_PRODUCTION_KIT_V1"
        and kit.get("channel_id") == "Facebook"
        and isinstance(publishing, dict)
        and publishing.get("publisher") == "scripts/facebook_graph_publish.py"
        and publishing.get("default_enabled") is False
        and publishing.get("owner_approved_page_binding") is True
    )


def _normalise_variant_path(
    value: str | Path | None,
    *,
    root: Path,
    suffix: str,
) -> tuple[str, Path] | None:
    """Accept a real, repo-local Facebook variant path without symlinks."""
    if value is None:
        return None
    raw_text = str(value)
    if not raw_text or chr(92) in raw_text or "\x00" in raw_text:
        return None
    raw = Path(raw_text)
    if ".." in raw.parts:
        return None
    try:
        resolved_root = root.resolve(strict=True)
        candidate = raw if raw.is_absolute() else resolved_root / raw
        candidate = Path(os.path.abspath(candidate))
        relative = candidate.relative_to(resolved_root)
        pure = PurePosixPath(*relative.parts)
        if (
            pure.parent != PurePosixPath("facebook", "production", "variants")
            or pure.suffix.casefold() != suffix.casefold()
        ):
            return None
        cursor = resolved_root
        for part in pure.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved = cursor.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            return None
        return pure.as_posix(), resolved
    except (OSError, RuntimeError, ValueError):
        return None


def _select_publish_variant(
    *,
    root: Path,
    video_path: Path | None,
    manifest_path: Path | None,
) -> tuple[dict[str, Any], Path, str]:
    requested_video = _normalise_variant_path(video_path, root=root, suffix=".mp4")
    if video_path is not None and requested_video is None:
        raise FacebookPublishRefused("requested video must be a safe repository-local Facebook variant MP4")
    requested_manifest = _normalise_variant_path(manifest_path, root=root, suffix=".json")
    if manifest_path is not None and requested_manifest is None:
        raise FacebookPublishRefused("requested manifest must be a safe repository-local Facebook variant JSON")

    try:
        candidates = facebook_posting_automation.eligible_variants(root)
    except Exception as exc:  # noqa: BLE001 - publisher holds on verifier failure
        raise FacebookPublishRefused(f"Facebook variant verifier failed: {type(exc).__name__}") from exc

    matches: list[tuple[dict[str, Any], Path, str]] = []
    for row in candidates:
        if not isinstance(row, dict) or not isinstance(row.get("variant"), dict):
            continue
        variant = row["variant"]
        candidate_manifest = _normalise_variant_path(
            row.get("manifest_path"), root=root, suffix=".json"
        )
        candidate_video = _normalise_variant_path(
            variant.get("rendered_video_path"), root=root, suffix=".mp4"
        )
        if candidate_manifest is None or candidate_video is None:
            continue
        if requested_manifest is not None and candidate_manifest[0] != requested_manifest[0]:
            continue
        if requested_video is not None and candidate_video[0] != requested_video[0]:
            continue
        matches.append((row, candidate_video[1], candidate_manifest[0]))

    if not matches:
        raise FacebookPublishRefused(
            "no eligible Facebook-native variant matches the requested video/manifest"
        )
    if len(matches) != 1:
        raise FacebookPublishRefused(
            "multiple eligible Facebook variants match; provide an exact --video and/or --manifest"
        )
    return matches[0]


def _upload_metadata(variant: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Apply only the SEO title; keep the CH2 release-bound post copy exact."""
    if variant.get("caption_seo_state") != "SEO_RECOMMENDATION_ONLY_RELEASE_COPY_PRESERVED":
        raise FacebookPublishRefused("Facebook variant does not declare the release-copy preservation contract")
    page_post_text = variant.get("page_post_text")
    if not isinstance(page_post_text, str) or not page_post_text.strip():
        raise FacebookPublishRefused("Facebook variant is missing its exact CH2 page_post_text")
    if len(page_post_text) > 2000:
        raise FacebookPublishRefused("CH2 page_post_text exceeds the Graph description limit; refusing to truncate release copy")

    package = variant.get("caption_seo")
    report = validate_caption_seo_package(package, expected_channel="Facebook")
    if not report.get("ok"):
        raise FacebookPublishRefused(
            "Facebook caption/SEO package failed validation: " + "; ".join(report.get("failures") or [])
        )
    try:
        expected_package = build_caption_seo(
            "Facebook",
            title=page_post_text,
            hook=page_post_text,
            body=page_post_text,
            caption=page_post_text,
            source_channel="CH2",
        )
    except Exception as exc:  # noqa: BLE001 - unavailable policy/profile is a hold
        raise FacebookPublishRefused(
            f"Facebook caption/SEO package cannot be recomputed: {type(exc).__name__}"
        ) from exc
    if package != expected_package:
        raise FacebookPublishRefused(
            "Facebook caption/SEO recommendation is not bound to the exact CH2 page_post_text"
        )
    title = package.get("seo_title")
    if not isinstance(title, str) or not title.strip() or len(title) > 255:
        raise FacebookPublishRefused("Facebook SEO title is missing or exceeds the Graph title limit")
    # caption_seo.caption is a recommendation and can add CTA/hashtags. It is
    # not substituted for CH2's released copy without a separate copy review.
    return title, page_post_text, package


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
    video_path: Path | None = None,
    *,
    manifest_path: Path | None = None,
    title: str | None = None,
    description: str | None = None,
    dry_run: bool = False,
    root: Path = ROOT,
    require_strict_qc: bool = True,
    require_luxury: bool = True,
) -> dict[str, Any]:
    # Owner lock first: no lane publishes while config/owner-publish-lock.json
    # says LOCKED. Checked before credentials, before the file, before any call.
    lock = owner_publish_lock.evaluate("facebook")
    if lock.get("authorized") is not True:
        raise FacebookPublishRefused(
            "owner publish lock refuses Facebook: "
            + str(lock.get("state")) + " (" + str(lock.get("reason")) + ")"
        )
    root = Path(root).resolve()
    readiness = facebook_readiness_gate.evaluate(root)
    crosspost = facebook_crosspost_engine.build_manifest(root)
    if dry_run:
        binding_approved = _owner_page_binding_approved(root)
        preview: dict[str, Any] = {
            "state": "NO_ELIGIBLE_VARIANT",
            "owner_approved_page_binding": binding_approved,
        }
        selected_video: Path | None = None
        try:
            row, selected_video, selected_manifest = _select_publish_variant(
                root=root,
                video_path=video_path,
                manifest_path=manifest_path,
            )
            seo_title, exact_copy, package = _upload_metadata(row["variant"])
            auth_and_credentials_present = (
                os.environ.get("FB_PUBLISH_AUTHORIZED", "").strip().lower() == "true"
                and bool(os.environ.get("FB_PAGE_ACCESS_TOKEN", "").strip())
                and bool(os.environ.get("FB_PAGE_ID", "").strip())
            )
            if not binding_approved:
                live_publish_state = "BLOCKED_OWNER_PAGE_BINDING"
            elif not auth_and_credentials_present:
                live_publish_state = "BLOCKED_AUTHORIZATION_OR_CREDENTIALS"
            else:
                live_publish_state = "PUBLISHER_PREFLIGHT_READY"
            preview = {
                "state": "READY_FOR_REVIEW",
                "owner_approved_page_binding": binding_approved,
                "live_publish_state": live_publish_state,
                "video_path": selected_video.relative_to(root).as_posix(),
                "manifest_path": selected_manifest,
                "seo_title": seo_title,
                "recommended_caption": package["caption"],
                "page_post_text_preserved": True,
                "recommended_caption_applied": False,
                "search_terms": package["search_terms"],
                "hashtags": package["hashtags"],
                "page_post_text_sha256": hashlib.sha256(exact_copy.encode("utf-8")).hexdigest(),
            }
        except FacebookPublishRefused as exc:
            preview = {
                "state": "BLOCKED",
                "reason": str(exc),
                "owner_approved_page_binding": binding_approved,
            }
        return {
            "schema": "FACEBOOK_GRAPH_PUBLISH_RESULT_V1",
            "ok": True,
            "dry_run": True,
            "published": False,
            "readiness": f"{readiness.get('earned')}/{readiness.get('possible')}",
            "eligible_crosspost_count": crosspost.get("eligible_count", 0),
            "authorized_env": os.environ.get("FB_PUBLISH_AUTHORIZED", "").strip().lower() == "true",
            "creds_present": bool(os.environ.get("FB_PAGE_ACCESS_TOKEN") and os.environ.get("FB_PAGE_ID")),
            "video_exists": selected_video.is_file() if selected_video is not None else bool(video_path and video_path.is_file()),
            "variant_preview": preview,
        }

    if crosspost.get("eligible_count", 0) < 1:
        raise FacebookPublishRefused("facebook_crosspost_engine reports 0 eligible verified CH2 sources")
    if os.environ.get("FB_PUBLISH_AUTHORIZED", "").strip().lower() != "true":
        raise FacebookPublishRefused("FB_PUBLISH_AUTHORIZED is not 'true' (fail-closed)")
    if not _owner_page_binding_approved(root):
        raise FacebookPublishRefused(
            "owner-approved Facebook Page binding is not explicitly enabled in channel-kits/facebook/kit.json"
        )

    selected_row, video_path, selected_manifest = _select_publish_variant(
        root=root,
        video_path=video_path,
        manifest_path=manifest_path,
    )
    upload_title, upload_description, caption_seo = _upload_metadata(selected_row["variant"])
    if title is not None and title != upload_title:
        raise FacebookPublishRefused("title override does not match the verified Facebook SEO recommendation")
    if description is not None and description != upload_description:
        raise FacebookPublishRefused("description override would change the exact CH2 release-bound page_post_text")
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise FacebookPublishRefused(f"rendered video missing or empty: {video_path}")

    digest = sha256_file(video_path)
    if digest != selected_row["variant"].get("rendered_video_sha256"):
        raise FacebookPublishRefused("rendered variant hash changed after manifest verification")
    dedup_state_path = root / "state" / "telegram-render-dedup.json"
    dedup_state = telegram_render_dedup.load_state(dedup_state_path)
    if digest in set(dedup_state.get("rejected_video_sha256s") or []):
        raise FacebookPublishRefused("persistent_dedup_blocked:rejected_video_sha256_blocked")
    if any(isinstance(r, dict) and r.get("video_sha256") == digest for r in (dedup_state.get("sent_renders") or [])):
        raise FacebookPublishRefused("persistent_dedup_blocked:duplicate_video_sha256")

    # Last line of defence: measure the exact bytes about to be uploaded. The
    # renderer already does this, but the renderer is not the only way a file can
    # reach this function (--video is accepted from the CLI and a manifest can be
    # pre-existing), and a graded manifest is not a graded video. An
    # unmeasurable file is refused, never waved through.
    media_qc: dict[str, Any] = {}
    if require_strict_qc:
        media_qc = ch2_render_technical_qc.evaluate_channel_media_qc(
            video_path,
            orientation="vertical",
            min_duration_sec=10.0,
            max_duration_sec=180.0,
            min_distinct_pictures=6 if require_luxury else 2,
            require_luxury=require_luxury,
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
    fields = {"access_token": token, "title": upload_title, "description": upload_description}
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
            "video_sha256": digest,
            "manifest_path": selected_manifest,
            "seo_title": upload_title,
            "seo_profile_id": caption_seo["profile_id"],
            "seo_source_sha256": caption_seo["source_sha256"],
            "seo_search_terms": caption_seo["search_terms"],
            "seo_hashtags": caption_seo["hashtags"],
            "page_post_text_preserved": True,
            "page_post_text_sha256": hashlib.sha256(upload_description.encode("utf-8")).hexdigest(),
            "recommended_caption_applied": False,
            "media_qc": {
                "measured_encoded_file": True,
                "verdict": media_qc.get("verdict"),
                "luxury_tier": (media_qc.get("luxury") or {}).get("tier"),
                "audio_stats": media_qc.get("audio_stats"),
                "picture_variety": media_qc.get("picture_variety"),
            },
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
    parser.add_argument("--video", help="exact eligible Facebook-native variant MP4; inferred when omitted")
    parser.add_argument("--manifest", help="exact eligible Facebook-native variant manifest JSON")
    parser.add_argument("--title", help="accepted only when it exactly matches the verified SEO title")
    parser.add_argument("--description", help="accepted only when it exactly matches the CH2 release-bound page copy")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify-creds", action="store_true")
    parser.add_argument(
        "--no-require-luxury", action="store_true",
        help="diagnostics only: grade motion/audio without the measured luxury tier",
    )
    args = parser.parse_args(argv)

    try:
        res = publish_video(
            Path(args.video) if args.video else None,
            manifest_path=Path(args.manifest) if args.manifest else None,
            title=args.title,
            description=args.description,
            dry_run=args.dry_run,
            require_luxury=not args.no_require_luxury,
        )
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
