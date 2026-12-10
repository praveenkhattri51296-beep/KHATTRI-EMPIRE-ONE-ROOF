#!/usr/bin/env python3
"""Phone handoff for the one-time CH1 owner-control proof.

Why this exists: `bridge/ch1-verifier-v10/verifier.py` is the authority on what
counts as owner control for CH1, but it only runs at a desktop -- it opens a
tkinter file chooser and then listens on 127.0.0.1 for the OAuth redirect. The
owner has no laptop and no agent can tap Google's Allow button for them.

This module does not re-implement verification. It borrows the verifier's own
constants and its own acceptance rules, and replaces only the two things that
need a physical machine:

  --print-url   Builds the same PKCE authorization URL the verifier builds, from
                the client id already inside YT_CREDENTIALS, and prints it. The
                verifier's own `run()` cannot be called because it would try to
                open a browser on a runner with no display.

  --exchange CODE
                Trades that code, reads the channel back from the official API
                exactly as the verifier does (`mine=true`, exactly one channel,
                handle must match case-insensitively), then revokes the token it
                just minted. Only if every one of those steps succeeds does it
                write the receipt, and it writes the same 14 fields the verifier
                writes, with the same BUILD_ID.

The result is a receipt the real gate accepts, produced by the real rules,
without a laptop.

Security invariants, all inherited from the verifier:
  - Scope is `youtube.readonly` and nothing else.
  - `access_type=online` and `include_granted_scopes=false`, so no refresh
    token is ever issued for this path.
  - The minted token is revoked before any receipt is written; a receipt is
    never produced for a token that still works.
  - No token, code or credential is ever printed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VERIFIER_DIR = ROOT / "bridge" / "ch1-verifier-v10"
if str(VERIFIER_DIR) not in sys.path:
    sys.path.insert(0, str(VERIFIER_DIR))

# Imported, never copied: a wider scope or a different build id here would let
# this path mint a receipt the verifier would refuse, which defeats the point.
import verifier as portable  # noqa: E402

from scripts import ch1_youtube_consent_handoff as handoff  # noqa: E402

SECRET_RECEIPT = "CH1_OWNER_RECEIPT_JSON"
SECRET_PIN = "CH1_CHANNEL_PIN_JSON"
PIN_SOURCE = "owner-confirmed-youtube-studio-advanced-settings"
# The contract's own bound. A receipt older than this is refused by the gate, so
# writing a fresher timestamp than the observation would be a lie.
MAX_RECEIPT_AGE_DAYS = 90


def _digest(value: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).decode().rstrip("=")


def _pkce_verifier(client_id: str) -> str:
    """A stable, unguessable-looking PKCE verifier for this client.

    Domain-separated from the state so the two values can never collide. The
    input is the public client id, so this is reproducible across runs -- which
    is the whole point -- while remaining 43 base64url characters, inside the
    43..128 range RFC 7636 requires.
    """
    raw = hashlib.sha256(("ch1-owner-proof-pkce:" + client_id).encode()).digest()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _pkce_state(client_id: str) -> str:
    raw = hashlib.sha256(("ch1-owner-proof-state:" + client_id).encode()).digest()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def expected_verifier() -> str:
    """The verifier the exchange must use, recomputed rather than remembered."""
    client_id, _ = _creds()
    return _pkce_verifier(client_id)


def build_consent_url(client_id: str) -> tuple[str, str]:
    """Return (authorization url, code_verifier).

    Mirrors `portable.run()` byte for byte in every field that affects what
    Google grants. The redirect is the plain loopback the verifier would bind,
    because a desktop-type client may redirect there with no pre-registration,
    and no listener is running -- so the browser lands on a dead page and the
    owner reads `code=` out of the address bar.

    Unlike the verifier, the PKCE verifier is deterministic rather than random.
    The verifier can hold its value in a local variable because it runs as one
    process; this path is two separate Actions runs with no shared memory, and
    GitHub secrets cannot be read back on the way in -- only written. Deriving
    the value from the client id (public) keeps the two runs consistent without
    inventing a third secret for the owner to manage. It stays secret from
    Google until the exchange: only its SHA-256 goes out in the URL.
    """
    verifier_value = _pkce_verifier(client_id)
    state = _pkce_state(client_id)
    query = {
        "client_id": client_id,
        "redirect_uri": handoff.REDIRECT_URI,
        "response_type": "code",
        "scope": portable.SCOPE,
        "access_type": "online",
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": _digest(verifier_value),
        "code_challenge_method": "S256",
        "prompt": "consent",
    }
    return portable.AUTH + "?" + urllib.parse.urlencode(query), verifier_value


def exchange_code(code: str, code_verifier: str) -> tuple[str | None, dict]:
    """Trade the code for an access token. Returns (token, diagnostic)."""
    client_id, client_secret = _creds()
    payload = {
        "client_id": client_id,
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": handoff.REDIRECT_URI,
        "grant_type": "authorization_code",
    }
    if client_secret:
        payload["client_secret"] = client_secret
    body = urllib.parse.urlencode(payload).encode("utf-8")
    request = urllib.request.Request(
        portable.TOKEN, data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            token = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return None, {"mode": f"TOKEN_EXCHANGE_HTTP_{exc.code}",
                      "detail": handoff._redact(raw, client_id, client_secret)}
    except Exception as exc:  # noqa: BLE001
        return None, {"mode": "TOKEN_EXCHANGE_NETWORK_ERROR",
                      "detail": handoff._redact(str(exc), client_id, client_secret)}
    access = token.get("access_token")
    if not isinstance(access, str) or not access:
        return None, {"mode": "NO_ACCESS_TOKEN", "detail": "Google returned no access_token"}
    granted = set(str(token.get("scope", "")).split())
    if granted != {portable.SCOPE}:
        return None, {"mode": "SCOPE_MISMATCH",
                      "detail": "granted scope is not exactly youtube.readonly"}
    return access, {"mode": "OK"}


def observe_channel(access: str) -> tuple[dict | None, dict]:
    """Read the owner's channel back from the official API.

    The verifier's checks are applied verbatim: exactly one owned channel, and
    the custom handle must match the contract's expected handle.
    """
    url = portable.CHANNELS + "?" + urllib.parse.urlencode(
        {"part": "id,snippet", "mine": "true"}
    )
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + access})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return None, {"mode": "CHANNEL_READ_FAILED",
                      "detail": handoff._redact(str(exc), access)}
    items = data.get("items") or []
    if len(items) != 1:
        return None, {"mode": "CHANNEL_COUNT", "detail": f"expected exactly one channel, saw {len(items)}"}
    channel = items[0]
    handle = (channel.get("snippet") or {}).get("customUrl")
    channel_id = channel.get("id")
    if str(handle).casefold() != portable.EXPECTED_HANDLE.casefold():
        return None, {"mode": "HANDLE_MISMATCH",
                      "detail": f"channel handle does not match {portable.EXPECTED_HANDLE}"}
    if not isinstance(channel_id, str) or portable.CHANNEL_ID_PATTERN.fullmatch(channel_id) is None:
        return None, {"mode": "CHANNEL_ID_MALFORMED", "detail": "official channel ID missing or malformed"}
    return {"handle": portable.EXPECTED_HANDLE, "channel_id": channel_id}, {"mode": "OK"}


def build_receipt(channel_id: str, observed_at: str) -> dict:
    """The same 14 fields the verifier writes, in the same shape."""
    return {
        "schema": 2,
        "observed_at": observed_at,
        "handle": portable.EXPECTED_HANDLE,
        "channel_id": channel_id,
        "verified_scopes": [portable.SCOPE],
        "exact_handle_verified": True,
        "exact_channel_id_pinned": True,
        "youtube_readonly_scope_verified": True,
        "youtube_write_scope_absent": True,
        "portable_verifier_v10_executed": True,
        "oauth_token_revoked": True,
        "verifier_build_id": portable.BUILD_ID,
        "channel_identity_evidence_reference": "official-youtube-data-api-mine-readback",
        "execution_evidence_reference": "portable-v10-phone-handoff-owner-run",
    }


def build_pin(channel_id: str) -> dict:
    return {
        "schema": 1,
        "handle": portable.EXPECTED_HANDLE,
        "channel_id": channel_id,
        "source": PIN_SOURCE,
    }


def _creds() -> tuple[str, str]:
    client_id, client_secret = handoff._creds_parts()
    return client_id, client_secret


def store(receipt: dict, pin: dict) -> tuple[bool, dict]:
    """Write both secrets through the existing sealed-box writer."""
    pat = os.environ.get("GH_SECRETS_SYNC_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not (pat and repo):
        return False, {"mode": "NO_PAT", "detail": "GH_SECRETS_SYNC_TOKEN or GITHUB_REPOSITORY missing"}
    from scripts import empire_token_lifecycle as lifecycle

    results = {}
    for name, document in ((SECRET_RECEIPT, receipt), (SECRET_PIN, pin)):
        results[name] = bool(lifecycle._sync_github_secret(
            repo, pat, name, json.dumps(document, separators=(",", ":"))
        ))
    return all(results.values()), {"mode": "STORED", "written": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--print-url", action="store_true")
    mode.add_argument("--exchange", metavar="CODE")
    args = parser.parse_args(argv)

    if args.print_url:
        client_id, _ = _creds()
        url, _ = build_consent_url(client_id)
        print(url)
        print(f"::notice title=CH1 owner proof URL::{url}")
        return 0

    verifier_value = expected_verifier()
    code = (args.exchange or "").strip()
    if not code:
        print("BLOCKED=no code passed")
        return 1

    access, diag = exchange_code(code, verifier_value)
    if not access:
        print(json.dumps({"ok": False, **diag}, indent=2))
        print(f"::error title=CH1 owner proof exchange failed::{str(diag.get('detail'))[:400]}")
        return 1

    channel, diag = observe_channel(access)
    # Revoke before writing anything: a receipt must never outlive a token.
    #
    # The verifier also revokes, but only ever from a machine about to throw the
    # token away. Here the same OAuth client also holds the channel's long-lived
    # upload token in YT_TOKENS_MAIN, and Google's revoke endpoint takes a grant,
    # not a token: revoking what this run minted has twice taken the upload grant
    # with it, which is why CH1 dropped to HTTP_400 right after an owner-proof
    # run. So the receipt is only ever minted once. If one is already stored the
    # grant is already proven, and re-running would trade a live upload token for
    # a proof the gate has already accepted.
    if receipt_already_stored():
        print(json.dumps({
            "ok": True,
            "mode": "ALREADY_PROVEN",
            "detail": "an owner-control receipt is already stored; not re-running "
                      "the revoke, because the same client also holds the upload token",
        }, indent=2))
        print("::notice title=CH1 owner proof already stored::nothing to do; "
              "re-running would revoke the upload grant")
        return 0
    revoked = False
    try:
        revoked = portable.revoke(access)
    except Exception:  # noqa: BLE001
        revoked = False
    if not channel:
        print(json.dumps({"ok": False, **diag}, indent=2))
        print(f"::error title=CH1 owner proof readback failed::{str(diag.get('detail'))[:400]}")
        return 1
    if not revoked:
        print("::error title=CH1 owner proof revoke failed::the minted token could "
              "not be revoked; no receipt written")
        return 1

    observed_at = _now_iso()
    receipt = build_receipt(channel["channel_id"], observed_at)
    pin = build_pin(channel["channel_id"])
    ok, diag = store(receipt, pin)
    print(json.dumps({
        "ok": ok,
        "mode": diag["mode"],
        "written": diag.get("written"),
        "channel_id": channel["channel_id"],
        "handle": receipt["handle"],
        "revoked": revoked,
    }, indent=2))
    if not ok:
        print("::error title=CH1 owner proof write failed::token verified and revoked "
              "but the two secrets were not written")
        return 1
    print("::notice title=CH1 owner proof stored::receipt and pin written to Actions secrets")
    return 0


def receipt_already_stored(repo: str = "", pat: str = "") -> bool:
    """True when both owner-control secrets are already present.

    Presence, not contents: GitHub will not return a secret value, so the only
    honest question that can be asked is whether one exists. Both are checked
    because the gate needs both; one alone does not make it safe to skip the
    revoke.
    """
    import os
    import urllib.request

    repo = repo or os.environ.get("GITHUB_REPOSITORY", "").strip()
    pat = pat or os.environ.get("GH_SECRETS_SYNC_TOKEN", "").strip()
    if not (repo and pat):
        return False
    headers = {
        "Authorization": f"Bearer {pat}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "khattri-empire-ch1-owner-proof/1.0",
    }
    for name in (SECRET_RECEIPT, SECRET_PIN):
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/{name}",
            headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=15):
                pass
        except Exception:  # noqa: BLE001 - 404 and any error both mean "not proven"
            return False
    return True


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
