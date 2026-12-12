#!/usr/bin/env python3
"""24/7 Lifetime Token Auto-Renewal & Multi-Platform Health Heartbeat.

Proactively exercises & audits ALL 5 channel lanes + comms:
  - YouTube OAuth (`CH1`, `CH2`, `CH3`): calls `oauth2.googleapis.com/token`
    (`grant_type=refresh_token`) to keep every refresh token permanently warm
    and catch revocation before any upload fails.
  - Meta Graph API (`Instagram`, `Facebook`): inspects token expiry via
    `/debug_token` (or profile probe), certifies `PERMANENT_LIFETIME` when
    `expires_at == 0`, and attempts `fb_exchange_token` / `ig_refresh_token`
    when `days_left <= 20` (with optional GitHub Secret auto-rotation when
    `GH_SECRETS_SYNC_TOKEN` + `PyNaCl` are present).
  - Telegram Bot (`getMe` only — NEVER `getUpdates`) & Gmail config check.

Security invariant: NEVER prints, logs, or persists any token, client_secret,
or credential string anywhere in stdout, stderr, or output JSON.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

YT_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
META_GRAPH_BASE = "https://graph.facebook.com/v21.0"
IG_REFRESH_URL = "https://graph.instagram.com/refresh_access_token"
TOKEN_RE = re.compile(r"^\d{6,14}:[A-Za-z0-9_-]{20,80}$")


def _redact(text: str, secrets: list[str]) -> str:
    out = text
    for sec in secrets:
        s = (sec or "").strip()
        if len(s) >= 6:
            out = out.replace(s, "[REDACTED]")
    return out[:300]


def _clean_pasted_text(raw: str) -> str:
    s = (raw or "").strip()
    for zw in ("\ufeff", "\u200b", "\u200c", "\u200d", "\u2060"):
        s = s.replace(zw, "")
    s = s.replace("\xa0", " ")
    # Normalize iOS/Notes smart quotes if pasted from iPhone
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    s = s.strip()
    if s.startswith("```"):
        lines = [ln for ln in s.splitlines() if not ln.strip().startswith("```")]
        s = "\n".join(lines).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'", "`"):
        inner = s[1:-1].strip()
        if inner.startswith("{"):
            s = inner
    return s


def _decode_json_object(raw: str) -> dict[str, Any] | None:
    import ast

    s = _clean_pasted_text(raw)
    if not s:
        return None

    candidates = [s]
    if '\\"' in s and not s.startswith('{"'):
        candidates.append(s.replace('\\"', '"'))
    # Rescue missing trailing '}' / ']' from clipped iPhone selection
    for cand in list(candidates):
        if cand.startswith("{"):
            open_sq = cand.count("[") - cand.count("]")
            open_br = cand.count("{") - cand.count("}")
            if 0 < open_br <= 3 or 0 < open_sq <= 2:
                patched = cand
                if 0 < open_sq <= 2:
                    patched += "]" * open_sq
                if 0 < open_br <= 3:
                    patched += "}" * open_br
                candidates.append(patched)

    for cand in candidates:
        try:
            doc = json.loads(cand)
            if isinstance(doc, dict):
                return doc
        except Exception:
            pass
        if cand.startswith("{"):
            try:
                doc = ast.literal_eval(cand)
                if isinstance(doc, dict):
                    return doc
            except Exception:
                pass
    # Try base64-encoded JSON
    try:
        decoded = base64.b64decode(s, validate=True).decode("utf-8").strip()
        if decoded.startswith("{"):
            doc = json.loads(decoded)
            if isinstance(doc, dict):
                return doc
    except Exception:
        pass
    return None


def _extract_field_regex(raw: str, field: str) -> str:
    cleaned = _clean_pasted_text(raw).replace('\\"', '"')
    for pat in (
        rf'"{re.escape(field)}"\s*:\s*"([^"]+)"',
        rf"'{re.escape(field)}'\s*:\s*'([^']+)'",
    ):
        m = re.search(pat, cleaned)
        if m:
            return m.group(1).strip()
    return ""


def _parse_yt_creds(creds_raw: str, tok_raw: str) -> tuple[tuple[str, str, str] | None, str]:
    c_raw = _clean_pasted_text(creds_raw)
    t_raw = _clean_pasted_text(tok_raw)
    if not c_raw or not t_raw:
        return None, "NOT_CONFIGURED"

    creds = _decode_json_object(c_raw)
    tok_obj = _decode_json_object(t_raw)
    creds_dict = creds or {}
    if isinstance(creds_dict.get("installed"), dict):
        creds_dict = creds_dict["installed"]
    elif isinstance(creds_dict.get("web"), dict):
        creds_dict = creds_dict["web"]

    cid = str(creds_dict.get("client_id") or (tok_obj or {}).get("client_id") or "").strip()
    csec = str(creds_dict.get("client_secret") or (tok_obj or {}).get("client_secret") or "").strip()
    rtok = str((tok_obj or {}).get("refresh_token") or ("" if tok_obj else t_raw)).strip()

    if not cid:
        cid = _extract_field_regex(c_raw, "client_id") or _extract_field_regex(t_raw, "client_id")
    if not csec:
        csec = _extract_field_regex(c_raw, "client_secret") or _extract_field_regex(t_raw, "client_secret")
    if not rtok and t_raw.startswith("{"):
        rtok = _extract_field_regex(t_raw, "refresh_token")

    if creds is None and tok_obj is None and not cid:
        return None, "CREDS_NOT_JSON"

    if not cid:
        return None, "MISSING_CLIENT_ID"
    if not rtok:
        return None, "MISSING_REFRESH_TOKEN"
    return (cid, csec, rtok), "OK"


@dataclass(frozen=True)
class OAuthErrorDetail:
    """What Google's token endpoint actually said, parsed for action."""

    code: str
    description: str
    http_status: int | None
    error_id: str


def _oauth_error_id(payload: object) -> str:
    """Google's opaque error_id (e.g. 4/e101...), the handle support asks for."""
    if type(payload) is not dict:
        return ""
    for key in ("error_id", "errorId"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def oauth_error_detail(payload: object, http_status: int | None = None) -> OAuthErrorDetail | None:
    """Parse an OAuth error body; None when the body is not one.

    invalid_grant whose description names a revocation maps to the precise
    invalid_grant_token_revoked code, so the parsed view distinguishes a
    revoked grant from a wrong client or a bad clock even though the lane
    mode keeps the provider's own HTTP_<code>.
    """
    if type(payload) is not dict:
        return None
    code = str(payload.get("error") or "")
    description = str(payload.get("error_description") or "")
    if not code and not description:
        return None
    if code == "invalid_grant" and "revoked" in description.lower():
        code = "invalid_grant_token_revoked"
    return OAuthErrorDetail(
        code=code,
        description=description,
        http_status=http_status,
        error_id=_oauth_error_id(payload),
    )


def check_youtube_lane(lane: str, creds_env: str, tok_env: str) -> dict[str, Any]:
    creds_raw = os.environ.get(creds_env, "")
    tok_raw = os.environ.get(tok_env, "")
    if not creds_raw.strip() or not tok_raw.strip():
        return {"lane": lane, "ok": True, "configured": False, "mode": "NOT_CONFIGURED"}

    parsed, parse_diag = _parse_yt_creds(creds_raw, tok_raw)
    if not parsed:
        c_clean = _clean_pasted_text(creds_raw)
        return {
            "lane": lane,
            "ok": False,
            "configured": True,
            "mode": parse_diag,
            "shape": {
                "creds_len": len(creds_raw.strip()),
                "creds_is_json_like": c_clean.startswith("{"),
                "ends_with_brace": c_clean.endswith("}"),
                "unclosed_braces": c_clean.count("{") - c_clean.count("}"),
                "creds_looks_client_id": ".apps.googleusercontent.com" in creds_raw,
                "has_client_secret_key": "client_secret" in c_clean,
                "tok_len": len(tok_raw.strip()),
                "tok_is_json_like": tok_raw.strip().startswith("{"),
            },
        }

    cid, csec, rtok = parsed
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
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("access_token"):
            return {
                "lane": lane,
                "ok": True,
                "configured": True,
                "mode": "ACTIVE_REFRESHED",
                "expires_in_seconds": int(payload.get("expires_in") or 3600),
            }
        return {"lane": lane, "ok": False, "configured": True, "mode": "NO_ACCESS_TOKEN"}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        detail = _redact(raw, secrets)
        result: dict[str, Any] = {
            "lane": lane, "ok": False, "configured": True,
            "mode": f"HTTP_{exc.code}", "detail": detail,
        }
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        err = oauth_error_detail(parsed, exc.code)
        if err is not None and err.error_id:
            # The provider's opaque error_id is what support tickets quote;
            # without it a lane reads as a bare HTTP_400 with no handle.
            result["oauth_error_id"] = err.error_id
        return result
    except Exception as exc:  # noqa: BLE001
        return {"lane": lane, "ok": False, "configured": True, "mode": "NETWORK_ERROR", "detail": _redact(str(exc), secrets)}


def _http_get_json(url: str, secrets: list[str]) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = _redact(exc.read().decode("utf-8", errors="replace"), secrets)
        return exc.code, {"error": raw}
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": _redact(str(exc), secrets)}


def _sync_github_secret(repo: str, pat: str, secret_name: str, secret_value: str) -> bool:
    """Optionally update a GitHub Actions repository secret when PyNaCl + PAT are present."""
    if not (repo and pat and secret_name and secret_value):
        return False
    try:
        from nacl import encoding, public  # type: ignore
    except Exception:
        return False

    headers = {
        "Authorization": f"Bearer {pat}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "khattri-empire-token-lifecycle/1.0",
    }
    try:
        req_k = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
            headers=headers,
            method="GET",
        )
        with urllib.request.urlopen(req_k, timeout=15) as resp:
            pk = json.loads(resp.read().decode("utf-8"))
        pub = public.PublicKey(pk["key"].encode("utf-8"), encoding.Base64Encoder())
        sealed = public.SealedBox(pub).encrypt(secret_value.encode("utf-8"))
        body = json.dumps(
            {"encrypted_value": base64.b64encode(sealed).decode("utf-8"), "key_id": pk["key_id"]}
        ).encode("utf-8")
        req_u = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/{secret_name}",
            data=body,
            headers={**headers, "Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req_u, timeout=15) as resp:
            return resp.status in (201, 204)
    except Exception:
        return False


def check_meta_lane(
    lane: str,
    *,
    token_env: str,
    account_id_env: str,
    profile_fields: str,
) -> dict[str, Any]:
    token = os.environ.get(token_env, "").strip()
    acct_id = os.environ.get(account_id_env, "").strip()
    if not token or not acct_id:
        return {"lane": lane, "ok": True, "configured": False, "mode": "NOT_CONFIGURED"}

    app_id = os.environ.get("META_APP_ID", "").strip()
    app_secret = os.environ.get("META_APP_SECRET", "").strip()
    gh_pat = os.environ.get("GH_SECRETS_SYNC_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "praveenkhattri51296-beep/youtube-uploader").strip()
    secrets = [token, app_secret, gh_pat]

    # 1. Live profile verification
    p_qs = urllib.parse.urlencode({"fields": profile_fields, "access_token": token})
    p_status, p_data = _http_get_json(f"{META_GRAPH_BASE}/{acct_id}?{p_qs}", secrets)
    if p_status != 200 or not p_data.get("id"):
        return {
            "lane": lane,
            "ok": False,
            "configured": True,
            "mode": f"PROFILE_VERIFY_FAILED_HTTP_{p_status}",
            "detail": _redact(json.dumps(p_data), secrets),
        }

    # 2. Inspect expiry via /debug_token (uses app token if available, else self-inspect)
    inspect_tok = f"{app_id}|{app_secret}" if (app_id and app_secret) else token
    d_qs = urllib.parse.urlencode({"input_token": token, "access_token": inspect_tok})
    d_status, d_payload = _http_get_json(f"{META_GRAPH_BASE}/debug_token?{d_qs}", secrets)
    d_data = d_payload.get("data") if isinstance(d_payload.get("data"), dict) else {}

    expires_at = d_data.get("expires_at")
    if d_status == 200 and d_data:
        if d_data.get("is_valid") is False:
            return {"lane": lane, "ok": False, "configured": True, "mode": "TOKEN_INVALID"}
        if expires_at == 0:
            return {
                "lane": lane,
                "ok": True,
                "configured": True,
                "mode": "PERMANENT_LIFETIME",
                "expires_at": 0,
                "days_left": None,
            }
        if isinstance(expires_at, (int, float)) and expires_at > 0:
            days_left = round((float(expires_at) - time.time()) / 86400.0, 1)
            if days_left <= 0:
                return {"lane": lane, "ok": False, "configured": True, "mode": "EXPIRED", "days_left": days_left}

            # Attempt proactive renewal when <= 20 days remain
            renewed_synced = False
            if days_left <= 20.0:
                new_tok = ""
                if app_id and app_secret:
                    r_qs = urllib.parse.urlencode(
                        {
                            "grant_type": "fb_exchange_token",
                            "client_id": app_id,
                            "client_secret": app_secret,
                            "fb_exchange_token": token,
                        }
                    )
                    r_st, r_pl = _http_get_json(f"{META_GRAPH_BASE}/oauth/access_token?{r_qs}", secrets)
                    if r_st == 200 and r_pl.get("access_token"):
                        new_tok = str(r_pl["access_token"]).strip()
                if not new_tok and lane == "Instagram":
                    ig_qs = urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": token})
                    r_st, r_pl = _http_get_json(f"{IG_REFRESH_URL}?{ig_qs}", secrets)
                    if r_st == 200 and r_pl.get("access_token"):
                        new_tok = str(r_pl["access_token"]).strip()
                if new_tok and gh_pat:
                    renewed_synced = _sync_github_secret(repo, gh_pat, token_env, new_tok)

                return {
                    "lane": lane,
                    "ok": renewed_synced or days_left > 10.0,
                    "configured": True,
                    "mode": "AUTO_RENEWED_AND_SYNCED" if renewed_synced else "EXPIRING_SOON",
                    "days_left": days_left,
                    "auto_synced": renewed_synced,
                }

            return {
                "lane": lane,
                "ok": True,
                "configured": True,
                "mode": "LONG_LIVED_VALID",
                "days_left": days_left,
            }

    # Live verified even if debug_token requires app access token
    return {
        "lane": lane,
        "ok": True,
        "configured": True,
        "mode": "LIVE_VERIFIED",
        "days_left": None,
    }


def check_telegram() -> dict[str, Any]:
    bot = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not bot or not chat:
        return {"lane": "Telegram", "ok": True, "configured": False, "mode": "NOT_CONFIGURED"}
    if not TOKEN_RE.fullmatch(bot):
        return {"lane": "Telegram", "ok": False, "configured": True, "mode": "INVALID_BOT_FORMAT"}
    st, data = _http_get_json(f"https://api.telegram.org/bot{bot}/getMe", [bot])
    if st == 200 and data.get("ok"):
        return {"lane": "Telegram", "ok": True, "configured": True, "mode": "BOT_ALIVE"}
    return {"lane": "Telegram", "ok": False, "configured": True, "mode": f"HTTP_{st}"}


def evaluate_all() -> dict[str, Any]:
    checks = [
        check_youtube_lane("CH1", "YT_CREDENTIALS", "YT_TOKENS_MAIN"),
        check_youtube_lane("CH2", "CH2_YT_CREDENTIALS", "CH2_YT_TOKENS_MAIN"),
        check_youtube_lane("CH3", "CH3_YT_CREDENTIALS", "CH3_YT_TOKENS_MAIN"),
        check_meta_lane("Instagram", token_env="IG_GRAPH_ACCESS_TOKEN", account_id_env="IG_BUSINESS_ACCOUNT_ID", profile_fields="id,username"),
        check_meta_lane("Facebook", token_env="FB_PAGE_ACCESS_TOKEN", account_id_env="FB_PAGE_ID", profile_fields="id,name"),
        check_telegram(),
    ]
    configured = [c for c in checks if c.get("configured")]
    failed = [c for c in configured if not c.get("ok")]
    expiring = [c for c in configured if c.get("mode") == "EXPIRING_SOON"]

    if os.environ.get("GITHUB_ACTIONS") == "true":
        for c in checks:
            level = "notice" if c.get("ok") else "error"
            if c.get("mode") == "EXPIRING_SOON":
                level = "warning"
            extra = f" days_left={c['days_left']}" if c.get("days_left") is not None else ""
            if c.get("shape"):
                extra += f" shape={json.dumps(c['shape'])}"
            print(f"::{level}::TokenLifecycle {c['lane']} configured={c['configured']} mode={c['mode']}{extra}", file=sys.stderr)

    return {
        "schema": "EMPIRE_TOKEN_LIFECYCLE_V1",
        "checked_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "ok": len(failed) == 0,
        "configured_count": len(configured),
        "failed_count": len(failed),
        "expiring_count": len(expiring),
        "lanes": checks,
        "honesty_boundaries": {
            "exposes_secrets": False,
            "calls_telegram_get_updates": False,
        },
    }


def _write_redacted_state(path: Path, report: dict[str, Any]) -> None:
    """Write a minimal secret-free status snapshot for the 24/7 Watchdog HUD."""
    lanes = report.get("lanes") or []
    summary = {
        "schema": "EMPIRE_TOKEN_LIFECYCLE_STATE_V1",
        "checked_at_utc": report.get("checked_at_utc"),
        "ok": bool(report.get("ok")),
        "configured_count": int(report.get("configured_count") or 0),
        "healthy_count": sum(1 for c in lanes if c.get("configured") and c.get("ok")),
        "failed_count": int(report.get("failed_count") or 0),
        "expiring_count": int(report.get("expiring_count") or 0),
        "lanes": {
            str(c.get("lane")): {
                "ok": bool(c.get("ok")),
                "configured": bool(c.get("configured")),
                "mode": str(c.get("mode")),
                # The provider's own reason, already redacted against every
                # credential part before it reaches here. Without it a lane
                # reads as a bare "HTTP_400" and nobody can tell a revoked
                # refresh token from a wrong client or a bad clock; the detail
                # is what turns that into a one-line fix. Absent on success.
                **({"detail": str(c["detail"])[:400]} if c.get("detail") else {}),
                **({"oauth_error_id": str(c["oauth_error_id"])[:120]}
                   if c.get("oauth_error_id") else {}),
            }
            for c in lanes
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def _send_alert_if_needed(report: dict[str, Any], *, prev_ok: bool | None = None) -> None:
    recovered = (prev_ok is False) and bool(report.get("ok"))
    if report.get("ok") and report.get("expiring_count", 0) == 0 and not recovered:
        return
    if recovered:
        try:
            from scripts import empire_event_notifier

            cfg_n = int(report.get("configured_count", 6) or 6)
            empire_event_notifier.notify_event(
                lane="TOKEN LIFECYCLE",
                event="100% L5 GOD TIER • Tokens LIVE",
                summary=f"{cfg_n}/{cfg_n} auto-renewed & healthy",
                status="OK",
            )
        except Exception:
            pass
        return
    parts: list[str] = []
    for c in report.get("lanes", []):
        if not c.get("configured"):
            continue
        if not c.get("ok") or c.get("mode") == "EXPIRING_SOON":
            parts.append(f"{c['lane']}:{c['mode']}({c.get('days_left')}d)")
    try:
        from scripts import empire_24x7_watchdog, empire_event_notifier

        cfg_n = max(1, int(report.get("configured_count", 6) or 6))
        hlth_n = int(report.get("healthy_count", 0) or 0)
        tok_pct = round(100.0 * hlth_n / cfg_n)
        tok_lvl = empire_24x7_watchdog.level_from_pct(tok_pct)
        empire_event_notifier.notify_event(
            lane="TOKEN LIFECYCLE",
            event=f"{tok_pct}% {tok_lvl} • Token Alert",
            summary=" • ".join(parts) or "Token check active",
            status="ERROR" if not report.get("ok") else "WARN",
        )
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="24/7 Lifetime Token Auto-Renew & Health Heartbeat")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--write-state", type=Path, default=None)
    parser.add_argument("--notify", action="store_true")
    args = parser.parse_args(argv)

    prev_ok: bool | None = None
    if args.write_state and args.write_state.is_file():
        try:
            prev_ok = bool(json.loads(args.write_state.read_text(encoding="utf-8")).get("ok"))
        except Exception:
            prev_ok = None

    report = evaluate_all()
    if args.notify:
        _send_alert_if_needed(report, prev_ok=prev_ok)
    if args.write_state:
        _write_redacted_state(args.write_state, report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
