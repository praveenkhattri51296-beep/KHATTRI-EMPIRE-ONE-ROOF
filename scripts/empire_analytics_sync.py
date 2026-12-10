#!/usr/bin/env python3
"""Read-only Multi-Channel Performance Collector & Self-Improvement Bridge.

Collects real public/own-channel video performance stats from configured YouTube
lanes (CH1, CH2, CH3) and Instagram Graph (`@veloce_desk`) using read-only GET
endpoints only, feeds `runtime/analytics/video-metrics.json` for
`video_performance_self_improver.py` & `autonomous_unlist_quorum.py`, and writes
a secret-free aggregate summary to `state/empire-analytics-summary.json`.

Safety invariants:
  - Strictly read-only (`read_only: true`, zero mutations, zero live unlists).
  - Never imports protected `scripts/ch1_*` modules.
  - Never prints, logs, or persists secrets, tokens, or credentials.
  - Fails open cleanly offline or when credentials are unconfigured.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import (  # noqa: E402
    autonomous_unlist_quorum,
    empire_token_lifecycle,
    video_performance_self_improver,
)

YT_API_BASE = "https://www.googleapis.com/youtube/v3"
YT_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
META_GRAPH_BASE = "https://graph.facebook.com/v21.0"
DEFAULT_METRICS_PATH = ROOT / "runtime" / "analytics" / "video-metrics.json"
DEFAULT_SUMMARY_PATH = ROOT / "state" / "empire-analytics-summary.json"

YT_LANES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("CH1", ("YT_CREDENTIALS", "CH1_YT_CREDENTIALS"), ("YT_TOKENS_MAIN", "CH1_YT_TOKENS_MAIN")),
    ("CH2", ("CH2_YT_CREDENTIALS",), ("CH2_YT_TOKENS_MAIN",)),
    ("CH3", ("CH3_YT_CREDENTIALS",), ("CH3_YT_TOKENS_MAIN",)),
)


def _refresh_access_token(cid: str, csec: str, rtok: str, *, timeout: float = 15.0) -> str | None:
    """Token-only view of the detailed refresher, for existing callers/tests."""
    return _refresh_access_token_detailed(cid, csec, rtok, timeout=timeout)[0]


def _refresh_access_token_detailed(
    cid: str, csec: str, rtok: str, *, timeout: float = 15.0
) -> tuple[str | None, dict[str, Any]]:
    """Refresh the access token and keep the provider's reason on failure.

    Returns (token, diagnostic). The diagnostic never contains a secret: the
    provider body is redacted against the three credential parts before it is
    stored, so a failure can be diagnosed from the committed summary alone.
    """
    secrets = [cid, csec, rtok]
    form = {"client_id": cid, "refresh_token": rtok, "grant_type": "refresh_token"}
    if csec:
        form["client_secret"] = csec
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        YT_TOKEN_ENDPOINT,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return None, {"mode": f"TOKEN_REFRESH_HTTP_{exc.code}", "detail": _redact(raw, secrets)}
    except Exception as exc:  # noqa: BLE001
        return None, {"mode": "TOKEN_REFRESH_NETWORK_ERROR", "detail": _redact(str(exc), secrets)}
    tok = payload.get("access_token")
    if not tok:
        return None, {"mode": "TOKEN_REFRESH_NO_ACCESS_TOKEN",
                      "detail": _redact(json.dumps(payload), secrets)}
    return str(tok), {"mode": "OK"}


def _redact(text: str, secrets: list[str]) -> str:
    """Strip any credential fragment out of provider text before it is stored."""
    out = str(text or "")
    for secret in secrets:
        if secret and len(secret) >= 8:
            out = out.replace(secret, "[REDACTED]")
    return out[:800]


def _yt_get_json(endpoint: str, params: dict[str, Any], access_token: str, *, timeout: float = 15.0) -> tuple[int, dict[str, Any] | None]:
    qs = urllib.parse.urlencode(params)
    url = f"{YT_API_BASE}/{endpoint}?{qs}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return resp.status, (data if isinstance(data, dict) else None)
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:  # noqa: BLE001
        return 0, None


def _age_hours_from_iso(iso_ts: str, now_dt: datetime) -> float:
    if not iso_ts:
        return 0.0
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return round(max(0.0, (now_dt - dt).total_seconds() / 3600.0), 1)
    except Exception:  # noqa: BLE001
        return 0.0


def _first_env(names: tuple[str, ...] | str) -> str:
    if isinstance(names, str):
        return os.environ.get(names, "")
    for name in names:
        val = os.environ.get(name, "")
        if val.strip():
            return val
    return ""


def fetch_youtube_lane_metrics(
    lane: str,
    creds_env: tuple[str, ...] | str,
    tok_env: tuple[str, ...] | str,
    *,
    max_videos: int = 15,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    creds_raw = _first_env(creds_env)
    tok_raw = _first_env(tok_env)
    if not creds_raw.strip() or not tok_raw.strip():
        return {"lane": lane, "status": "NOT_CONFIGURED", "videos": [], "channel_views": 0, "subscribers": 0}

    parsed, diag = empire_token_lifecycle._parse_yt_creds(creds_raw, tok_raw)
    if not parsed:
        return {"lane": lane, "status": f"PARSE_ERROR:{diag}", "videos": [], "channel_views": 0, "subscribers": 0}

    cid, csec, rtok = parsed
    # Call through the module-level name so existing callers/tests that patch
    # _refresh_access_token keep working; the detailed refresher is what fills
    # the diagnostic when the plain call returns nothing.
    access_tok = _refresh_access_token(cid, csec, rtok)
    refresh_diag: dict[str, Any] = {"mode": "TOKEN_REFRESH_FAILED"}
    if not access_tok:
        _, refresh_diag = _refresh_access_token_detailed(cid, csec, rtok)
    if not access_tok:
        # The status now carries *why* the refresh failed (HTTP code and a
        # secret-redacted provider message). Before this, a revoked token, a
        # wrong client, and a dead network all collapsed into one opaque
        # TOKEN_REFRESH_FAILED string, so the only way to find out was to sit
        # next to the runner and guess.
        out = {"lane": lane, "status": refresh_diag.get("mode") or "TOKEN_REFRESH_FAILED",
               "videos": [], "channel_views": 0, "subscribers": 0}
        detail = refresh_diag.get("detail")
        if detail:
            out["detail"] = str(detail)[:400]
        return out

    ch_code, ch_doc = _yt_get_json("channels", {"part": "contentDetails,statistics", "mine": "true"}, access_tok)
    if ch_code != 200 or not ch_doc:
        out: dict[str, Any] = {
            "lane": lane,
            "status": f"YT_API_HTTP_{ch_code}" if ch_code else "YT_API_NETWORK_ERROR",
            "videos": [],
            "channel_views": 0,
            "subscribers": 0,
        }
        if ch_code == 403:
            out["scope_note"] = "token_refreshed_upload_scope_only"
        return out
    items = ch_doc.get("items") or []
    if not items:
        return {"lane": lane, "status": "NO_CHANNEL_FOUND", "videos": [], "channel_views": 0, "subscribers": 0}

    ch = items[0]
    stats = ch.get("statistics") or {}
    ch_views = int(stats.get("viewCount") or 0)
    subs = int(stats.get("subscriberCount") or 0)
    uploads_pid = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    if not uploads_pid:
        return {"lane": lane, "status": "OK_NO_UPLOADS_PLAYLIST", "videos": [], "channel_views": ch_views, "subscribers": subs}

    pl_code, pl_doc = _yt_get_json(
        "playlistItems",
        {"part": "contentDetails,snippet", "playlistId": uploads_pid, "maxResults": max(1, min(50, max_videos))},
        access_tok,
    )
    pl_items = (pl_doc or {}).get("items") or []
    vids = [str((it.get("contentDetails") or {}).get("videoId") or "") for it in pl_items]
    vids = [v for v in vids if v]
    if not vids:
        return {"lane": lane, "status": "OK" if pl_code == 200 else f"PL_HTTP_{pl_code}", "videos": [], "channel_views": ch_views, "subscribers": subs}

    _, v_doc = _yt_get_json(
        "videos",
        {"part": "statistics,snippet,status", "id": ",".join(vids[:50])},
        access_tok,
    )
    now_ref = now_dt or datetime.now(timezone.utc)
    collected: list[dict[str, Any]] = []
    for item in (v_doc or {}).get("items") or []:
        vid = str(item.get("id") or "")
        snip = item.get("snippet") or {}
        vstats = item.get("statistics") or {}
        vstatus = item.get("status") or {}
        views = int(vstats.get("viewCount") or 0)
        likes = int(vstats.get("likeCount") or 0)
        comments = int(vstats.get("commentCount") or 0)
        pub_at = str(snip.get("publishedAt") or "")
        # Engagement proxy when Analytics API CTR/retention export isn't attached
        eng_rate = round(100.0 * (likes + comments) / max(1, views), 2) if views > 0 else 0.0
        collected.append(
            {
                "channel": lane,
                "platform": "youtube",
                "video_id": vid,
                "title": str(snip.get("title") or "")[:100],
                "published_at": pub_at,
                "privacy_status": str(vstatus.get("privacyStatus") or "unknown"),
                "age_hours": _age_hours_from_iso(pub_at, now_ref),
                "views": views,
                "likes": likes,
                "comments": comments,
                "engagement_rate_pct": eng_rate,
                # Data API v3 omits CTR/retention; keep explicit 0.0 unless CSV-imported
                "ctr_pct": 0.0,
                "avg_retention_pct": 0.0,
            }
        )

    return {
        "lane": lane,
        "status": "OK",
        "videos": collected,
        "channel_views": ch_views,
        "subscribers": subs,
    }


def fetch_instagram_metrics(*, max_items: int = 10, timeout: float = 15.0) -> dict[str, Any]:
    tok = os.environ.get("IG_GRAPH_ACCESS_TOKEN", "").strip()
    uid = os.environ.get("IG_BUSINESS_ACCOUNT_ID", "").strip()
    if not tok or not uid:
        return {"lane": "Instagram", "status": "NOT_CONFIGURED", "videos": [], "channel_views": 0}

    qs = urllib.parse.urlencode(
        {
            "fields": "id,caption,timestamp,like_count,comments_count,media_type",
            "limit": max(1, min(25, max_items)),
            "access_token": tok,
        }
    )
    req = urllib.request.Request(f"{META_GRAPH_BASE}/{uid}/media?{qs}", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return {"lane": "Instagram", "status": "FETCH_ERROR", "videos": [], "channel_views": 0}

    now_ref = datetime.now(timezone.utc)
    items: list[dict[str, Any]] = []
    for row in doc.get("data") or []:
        cap = str(row.get("caption") or "").splitlines()[0][:90] if row.get("caption") else str(row.get("id") or "")
        likes = int(row.get("like_count") or 0)
        comments = int(row.get("comments_count") or 0)
        pub_at = str(row.get("timestamp") or "")
        items.append(
            {
                "channel": "Instagram",
                "platform": "instagram",
                "video_id": str(row.get("id") or ""),
                "title": cap,
                "published_at": pub_at,
                "privacy_status": "public",
                "age_hours": _age_hours_from_iso(pub_at, now_ref),
                "views": 0,
                "likes": likes,
                "comments": comments,
                "engagement_rate_pct": 0.0,
                "ctr_pct": 0.0,
                "avg_retention_pct": 0.0,
            }
        )
    return {"lane": "Instagram", "status": "OK", "videos": items, "channel_views": 0}


def sync_analytics(
    root: Path = ROOT,
    *,
    skip_network: bool = False,
    write_runtime: bool = True,
    write_summary: bool = True,
) -> dict[str, Any]:
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    metrics_path = root / "runtime" / "analytics" / "video-metrics.json"
    summary_path = root / "state" / "empire-analytics-summary.json"

    all_videos: list[dict[str, Any]] = []
    channels_summary: dict[str, Any] = {}

    if skip_network:
        if metrics_path.is_file():
            try:
                existing = json.loads(metrics_path.read_text(encoding="utf-8"))
                if isinstance(existing, list):
                    all_videos = existing
            except Exception:  # noqa: BLE001
                all_videos = []
        mode = "OFFLINE_CACHED"
    else:
        for lane, c_env, t_env in YT_LANES:
            res = fetch_youtube_lane_metrics(lane, c_env, t_env, now_dt=now_dt)
            vids = res.get("videos") or []
            all_videos.extend(vids)
            top_vid = max(vids, key=lambda v: int(v.get("views") or 0)) if vids else None
            lane_entry: dict[str, Any] = {
                "status": res["status"],
                "tracked_videos": len(vids),
                "channel_views": int(res.get("channel_views") or 0),
                "subscribers": int(res.get("subscribers") or 0),
                "top_video_title": top_vid.get("title") if top_vid else None,
                "top_video_views": int(top_vid.get("views") or 0) if top_vid else 0,
            }
            if res.get("scope_note"):
                lane_entry["scope_note"] = str(res["scope_note"])
            channels_summary[lane] = lane_entry
        ig_res = fetch_instagram_metrics()
        ig_vids = ig_res.get("videos") or []
        all_videos.extend(ig_vids)
        channels_summary["Instagram"] = {
            "status": ig_res["status"],
            "tracked_videos": len(ig_vids),
            "channel_views": 0,
            "subscribers": 0,
            "top_video_title": ig_vids[0]["title"] if ig_vids else None,
            "top_video_views": 0,
        }
        mode = "LIVE_READONLY_SYNC"

    # Run self-improvement & 200-team quorum evaluation (only evaluates rows with real CTR/retention)
    perf_eval = video_performance_self_improver.evaluate_batch(all_videos)
    # Only pass rows that actually carry CTR & retention measurements into unlist quorum
    measured_rows = [v for v in all_videos if float(v.get("ctr_pct") or 0) > 0 and float(v.get("avg_retention_pct") or 0) > 0]
    quorum_eval = autonomous_unlist_quorum.run_quorum_batch(
        measured_rows,
        learnings_path=root / "runtime" / "self-improve" / "learnings.json",
    )

    if write_runtime and not skip_network and all_videos:
        metrics_path.parent.mkdir(parents=True, exist_ok=True)
        metrics_path.write_text(json.dumps(all_videos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    total_video_views = sum(int(v.get("views") or 0) for v in all_videos)
    total_likes = sum(int(v.get("likes") or 0) for v in all_videos)

    summary = {
        "schema": "EMPIRE_ANALYTICS_SUMMARY_V1",
        "updated_at_utc": now_dt.isoformat(),
        "ok": True,
        "mode": mode,
        "tracked_videos": len(all_videos),
        "total_video_views": total_video_views,
        "total_likes": total_likes,
        "channels": channels_summary,
        "self_improve": {
            "evaluated_count": perf_eval["evaluated_count"],
            "masterpieces": perf_eval["masterpieces"],
            "underperformer_unlist_candidates": perf_eval["underperformer_unlist_candidates"],
            "measured_for_quorum": len(measured_rows),
            "quorum_unlist_candidates": quorum_eval["would_unlist_count"],
            "would_unlist_in_dry_run": quorum_eval["would_unlist_count"],
            "auto_unlisted_by_200_team": quorum_eval["auto_unlisted_count"],
            "quorum_mode": quorum_eval["mode"],
        },
        "honesty_boundaries": {
            "read_only": True,
            "exposes_secrets": False,
            "auto_unlist_live_youtube": False,
            "authorizes_publish": False,
        },
    }

    if write_summary:
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Multi-Channel Analytics Sync")
    parser.add_argument("--offline", action="store_true", help="Skip network calls and summarize cached metrics")
    parser.add_argument("--no-write", action="store_true", help="Do not write state/runtime files")
    args = parser.parse_args(argv)

    res = sync_analytics(
        ROOT,
        skip_network=args.offline,
        write_runtime=not args.no_write,
        write_summary=not args.no_write,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
