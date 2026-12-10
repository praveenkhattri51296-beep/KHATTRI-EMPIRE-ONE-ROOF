#!/usr/bin/env python3
"""Phone handoff for the one-time CH1 YouTube consent.

Why this exists: `ch1_youtube_oauth_consent.py` listens on 127.0.0.1 on the
machine that runs it, so it only works at a desktop. The owner has no laptop,
and no agent can click Google's consent button for them. This adds the missing
bridge: consent happens in whatever browser the owner already has, and a
GitHub Actions run does the token exchange and the secret write.

Two modes, both invoked from the Actions UI (so the owner needs only a phone):

  --print-url   Prints Google's consent URL using the client id that is
                already inside the YT_CREDENTIALS secret. Nothing secret is
                printed: the client id is a public identifier and the URL
                carries no credential. The owner opens it, taps Allow, and
                copies the `code=` value out of the address bar.

  --exchange CODE
                Trades that one-time code for a refresh token, then writes
                YT_TOKENS_MAIN into this repo's Actions secrets using the
                existing GH_SECRETS_SYNC_TOKEN sealed-box writer. The code is
                short-lived, single-use, and worthless once redeemed.

Security invariants:
  - The OAuth client stays `Desktop app` type, because only that type may
    redirect to 127.0.0.1 without a pre-registered URI in Google Console.
  - Scope is the same narrow pair the desktop script uses: youtube.upload and
    youtube.force-ssl. No delete scope, never bare `youtube`.
  - Nothing secret is printed. The refresh token goes straight from Google's
    response into GitHub's encrypted secret store and is never logged or
    written to disk.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Identical to ch1_youtube_oauth_consent.py. Kept in lockstep deliberately: a
# wider scope here would silently widen what CH1 is allowed to do.
SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
)
SCOPE = " ".join(SCOPES)
AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
# The same loopback URI the desktop script registers. Google accepts it for
# `Desktop app` clients with no pre-registration, and since no listener is
# running the browser simply lands on a dead page -- which is exactly what
# lets the owner read the code out of the address bar.
REDIRECT_URI = "http://127.0.0.1:8743/"
SECRET_NAME = "YT_TOKENS_MAIN"


def _redact(text: str, *secrets: str) -> str:
    out = str(text or "")
    for s in secrets:
        if s and len(s) >= 8:
            out = out.replace(s, "[REDACTED]")
    return out[:600]


def _creds_parts(creds_env: str = "YT_CREDENTIALS") -> tuple[str, str]:
    """Pull the client id/secret out of the already-configured secret.

    `creds_env` defaults to CH1's secret so every existing caller keeps working.
    The other lanes pass their own name; nothing else about the parsing changes,
    because all of them store the same installed-app JSON shape.
    """
    import os

    raw = os.environ.get(creds_env, "").strip()
    if not raw:
        raise SystemExit(f"BLOCKED={creds_env} secret is empty")

    cid = csec = ""
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError:
        # Not every lane stores this as clean JSON. CH2's and CH3's secrets were
        # pasted from a phone, so they can arrive wrapped in backticks, with
        # smart quotes, or with stray invisible characters -- and
        # empire_token_lifecycle already tolerates all of that because those
        # lanes have been running on it. Falling straight to "is not JSON" here
        # rejected a secret the rest of the empire reads happily.
        doc = None
    if isinstance(doc, dict):
        if isinstance(doc.get("installed"), dict):
            doc = doc["installed"]
        elif isinstance(doc.get("web"), dict):
            doc = doc["web"]
        cid = str((doc or {}).get("client_id") or "").strip()
        csec = str((doc or {}).get("client_secret") or "").strip()
        # Even parseable JSON can carry an invisible character inside a value,
        # and a client id with one in it is silently rejected by Google as a
        # different client. Only these five are stripped, and only from the
        # two fields that go into the URL.
        for _zw in ("\ufeff", "\u200b", "\u200c", "\u200d", "\u2060"):
            cid = cid.replace(_zw, "")
            csec = csec.replace(_zw, "")
    if not cid or not csec:
        from scripts import empire_token_lifecycle as lifecycle

        cleaned = lifecycle._clean_pasted_text(raw)
        if not cid:
            cid = (lifecycle._extract_field_regex(cleaned, "client_id") or "").strip()
        if not csec:
            csec = (lifecycle._extract_field_regex(cleaned, "client_secret") or "").strip()
        if not cid:
            raise SystemExit(f"BLOCKED={creds_env} has no client_id")
    return cid, csec


def build_consent_url(client_id: str, scope: str = SCOPE, scopes=()) -> str:
    """Build the consent URL.

    `scope`/`scopes` exist so another lane can ask for one wider scope without
    editing CH1's pair. Passing either is additive only: the requested set is the
    union of CH1's narrow pair and whatever was asked for, never a replacement,
    so a caller cannot silently drop `youtube.upload` from a token it then stores
    back into a lane that needs it.
    """
    requested = list(SCOPES)
    if scope:
        requested.extend(part for part in str(scope).split() if part)
    requested.extend(s for s in scopes if s)
    # Refuse the one scope that can delete a channel's videos. Every other
    # youtube.* scope is additive; bare `youtube` is not, and a typo that turned
    # on destructive access must fail loudly here rather than at Google.
    for candidate in requested:
        if str(candidate).rstrip("/").casefold() == "https://www.googleapis.com/auth/youtube":
            raise ValueError("the bare youtube scope grants delete access and is never allowed")
        if not str(candidate).startswith("https://www.googleapis.com/auth/youtube"):
            raise ValueError(f"refusing a non-YouTube scope: {candidate}")
    ordered = list(dict.fromkeys(requested))
    return AUTH_ENDPOINT + "?" + urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": " ".join(ordered),
            "access_type": "offline",
            # Force a fresh refresh token even if a stale grant still exists;
            # that is the whole point of a re-consent.
            "prompt": "consent",
        }
    )


def exchange_code(code: str, creds_env: str = "YT_CREDENTIALS") -> tuple[str | None, dict]:
    cid, csec = _creds_parts(creds_env)
    body = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": cid,
            "client_secret": csec,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_ENDPOINT,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return None, {"mode": f"TOKEN_EXCHANGE_HTTP_{exc.code}", "detail": _redact(raw, cid, csec)}
    except Exception as exc:  # noqa: BLE001
        return None, {"mode": "TOKEN_EXCHANGE_NETWORK_ERROR", "detail": _redact(str(exc), cid, csec)}

    token = payload.get("refresh_token")
    if not token:
        # Google only returns a refresh token on a genuine first grant.
        return None, {
            "mode": "NO_REFRESH_TOKEN",
            "detail": "Google returned no refresh_token. Revoke the old grant at "
                      "https://myaccount.google.com/permissions and run step 1 again.",
        }
    return str(token), {"mode": "OK"}


def store_refresh_token(refresh_token: str, secret_name: str = SECRET_NAME) -> bool:
    """Write the token into Actions secrets using the existing sync PAT.

    Reuses `empire_token_lifecycle._sync_github_secret`, which already does the
    libsodium sealed-box encryption GitHub requires. No second code path to the
    secret store is introduced here.
    """
    import os

    from scripts import empire_token_lifecycle as lifecycle

    pat = os.environ.get("GH_SECRETS_SYNC_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not pat or not repo:
        return False
    return bool(lifecycle._sync_github_secret(repo, pat, secret_name, refresh_token))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Browser-only CH1 consent handoff")
    parser.add_argument("--print-url", action="store_true",
                        help="print the consent URL (safe to show; no secret in it)")
    parser.add_argument("--exchange", metavar="CODE",
                        help="trade the one-time code for a refresh token and store it")
    args = parser.parse_args(argv)

    if not args.print_url and not args.exchange:
        parser.error("one of --print-url / --exchange is required")

    if args.print_url:
        cid, _ = _creds_parts()
        print("OPEN_THIS_URL_ON_YOUR_PHONE")
        print(build_consent_url(cid))
        print()
        print("Allow dabao. Page fail hogi -- usse pehle address bar se")
        print("code= ke baad ka value copy karo (aur & se pehle tak).")
        return 0

    code = args.exchange.strip()
    if not code:
        print("BLOCKED=empty code")
        return 1
    token, diag = exchange_code(code)
    if not token:
        print(json.dumps({"ok": False, **diag}, indent=2))
        return 1
    stored = store_refresh_token(token)
    print(json.dumps({
        "ok": stored,
        "mode": "STORED" if stored else "EXCHANGED_BUT_NOT_STORED",
        "secret": SECRET_NAME,
        "note": ("Refresh token written to Actions secrets."
                 if stored else
                 "Token obtained but the secret write failed; check GH_SECRETS_SYNC_TOKEN."),
    }, indent=2))
    return 0 if stored else 1


if __name__ == "__main__":
    raise SystemExit(main())
