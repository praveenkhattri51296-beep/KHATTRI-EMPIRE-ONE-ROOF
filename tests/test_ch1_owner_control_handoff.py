#!/usr/bin/env python3
"""Tests for the phone handoff that produces CH1's owner-control proof.

The point of these tests is that this path may not be a second, looser opinion
about what owner control means. Every acceptance rule is pinned against the
real portable verifier's own constants, and the receipt shape is pinned against
the real gate's allowed fields.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sys
import unittest
import urllib.parse
from unittest import mock
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "scripts", ROOT / "bridge" / "ch1-verifier-v10"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import verifier as portable  # noqa: E402

from scripts import ch1_owner_control_handoff as handoff  # noqa: E402
from scripts import ch1_owner_receipt_gate as gate  # noqa: E402

CLIENT_ID = "682758480637-example.apps.googleusercontent.com"
CHANNEL_ID = "UCuy4vdFV3fHUmbhXCKmSHtg"


@pytest.fixture(autouse=True)
def _creds(monkeypatch):
    monkeypatch.setattr(handoff, "_creds", lambda: (CLIENT_ID, "secret"))
    monkeypatch.setenv("YT_CREDENTIALS", json.dumps(
        {"installed": {"client_id": CLIENT_ID, "client_secret": "secret"}}))


# --- the scope may not drift from the portable verifier ---------------------

def test_scope_is_the_portable_verifier_scope():
    assert portable.SCOPE == "https://www.googleapis.com/auth/youtube.readonly"


def test_url_carries_only_the_readonly_scope():
    url, _ = handoff.build_consent_url(CLIENT_ID)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert query["scope"] == [portable.SCOPE]
    assert "youtube.upload" not in url and "force-ssl" not in url


def test_no_refresh_token_can_be_issued():
    url, _ = handoff.build_consent_url(CLIENT_ID)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert query["access_type"] == ["online"]
    assert query["include_granted_scopes"] == ["false"]


# --- PKCE must survive two separate runs ------------------------------------

def test_pkce_verifier_is_deterministic_and_rfc_compliant():
    first = handoff._pkce_verifier(CLIENT_ID)
    second = handoff._pkce_verifier(CLIENT_ID)
    assert first == second, "two Actions runs must compute the same verifier"
    assert 43 <= len(first) <= 128
    assert all(ch.isalnum() or ch in "-._~" for ch in first)


def test_pkce_verifier_changes_with_the_client():
    assert handoff._pkce_verifier(CLIENT_ID) != handoff._pkce_verifier("other.apps.googleusercontent.com")


def test_url_challenge_is_the_sha256_of_the_verifier_we_will_use():
    url, _ = handoff.build_consent_url(CLIENT_ID)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(handoff._pkce_verifier(CLIENT_ID).encode()).digest()
    ).decode().rstrip("=")
    assert query["code_challenge"] == [expected]
    assert query["code_challenge_method"] == ["S256"]


def test_expected_verifier_recomputes_from_credentials():
    assert handoff.expected_verifier() == handoff._pkce_verifier(CLIENT_ID)


def test_state_is_deterministic_too_so_the_two_runs_agree():
    assert handoff._pkce_state(CLIENT_ID) == handoff._pkce_state(CLIENT_ID)


# --- the receipt must satisfy the real gate --------------------------------

def test_receipt_has_exactly_the_gate_allowed_fields():
    receipt = handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00")
    assert set(receipt) == gate.ALLOWED_FIELDS


def test_pin_has_exactly_the_four_contract_fields():
    pin = handoff.build_pin(CHANNEL_ID)
    assert set(pin) == {"schema", "handle", "channel_id", "source"}
    assert pin["source"] == handoff.PIN_SOURCE
    assert type(pin["schema"]) is int and pin["schema"] == 1


def test_receipt_scopes_are_the_single_readonly_scope():
    receipt = handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00")
    assert receipt["verified_scopes"] == [portable.SCOPE]


def test_receipt_build_id_matches_the_verifier():
    receipt = handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00")
    assert receipt["verifier_build_id"] == portable.BUILD_ID


def test_receipt_handle_matches_the_contract():
    receipt = handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00")
    assert receipt["handle"] == portable.EXPECTED_HANDLE


def test_receipt_contains_no_forbidden_key():
    receipt = handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00")
    lowered = {str(k).casefold() for k in receipt}
    assert not lowered & gate.FORBIDDEN


# --- the readback rules are the verifier's, not new ones --------------------

class _Response:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode()

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _patch_read(monkeypatch, payload):
    monkeypatch.setattr(handoff.urllib.request, "urlopen", lambda *a, **k: _Response(payload))


def test_readback_accepts_the_contract_handle(monkeypatch):
    _patch_read(monkeypatch, {"items": [
        {"id": CHANNEL_ID, "snippet": {"customUrl": portable.EXPECTED_HANDLE}}]})
    channel, diag = handoff.observe_channel("token")
    assert channel == {"handle": portable.EXPECTED_HANDLE, "channel_id": CHANNEL_ID}
    assert diag["mode"] == "OK"


def test_readback_matches_the_handle_case_insensitively(monkeypatch):
    _patch_read(monkeypatch, {"items": [
        {"id": CHANNEL_ID, "snippet": {"customUrl": portable.EXPECTED_HANDLE.upper()}}]})
    channel, _ = handoff.observe_channel("token")
    assert channel is not None


def test_readback_refuses_a_foreign_channel(monkeypatch):
    _patch_read(monkeypatch, {"items": [
        {"id": CHANNEL_ID, "snippet": {"customUrl": "@someone_else"}}]})
    channel, diag = handoff.observe_channel("token")
    assert channel is None and diag["mode"] == "HANDLE_MISMATCH"


def test_readback_refuses_more_than_one_channel(monkeypatch):
    _patch_read(monkeypatch, {"items": [
        {"id": CHANNEL_ID, "snippet": {"customUrl": portable.EXPECTED_HANDLE}},
        {"id": CHANNEL_ID, "snippet": {"customUrl": portable.EXPECTED_HANDLE}}]})
    channel, diag = handoff.observe_channel("token")
    assert channel is None and diag["mode"] == "CHANNEL_COUNT"


def test_readback_refuses_a_malformed_channel_id(monkeypatch):
    _patch_read(monkeypatch, {"items": [
        {"id": "nope", "snippet": {"customUrl": portable.EXPECTED_HANDLE}}]})
    channel, diag = handoff.observe_channel("token")
    assert channel is None and diag["mode"] == "CHANNEL_ID_MALFORMED"


# --- the token must never survive the run ----------------------------------

def test_store_refuses_without_a_pat(monkeypatch):
    monkeypatch.delenv("GH_SECRETS_SYNC_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    ok, diag = handoff.store(
        handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00"),
        handoff.build_pin(CHANNEL_ID))
    assert ok is False and diag["mode"] == "NO_PAT"


def test_store_writes_both_secret_names(monkeypatch):
    written = {}

    from scripts import empire_token_lifecycle as lifecycle

    def fake(repo, pat, name, value):
        written[name] = json.loads(value)
        return True

    monkeypatch.setenv("GH_SECRETS_SYNC_TOKEN", "pat")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(lifecycle, "_sync_github_secret", fake)
    ok, _ = handoff.store(
        handoff.build_receipt(CHANNEL_ID, "2026-12-10T00:00:00+00:00"),
        handoff.build_pin(CHANNEL_ID))
    assert ok is True
    assert set(written) == {handoff.SECRET_RECEIPT, handoff.SECRET_PIN}
    assert written[handoff.SECRET_PIN]["channel_id"] == CHANNEL_ID


def test_exchange_reports_a_scope_mismatch_rather_than_proceeding(monkeypatch):
    _patch_read(monkeypatch, {"access_token": "a", "scope": "https://www.googleapis.com/auth/youtube"})
    token, diag = handoff.exchange_code("code", "verifier")
    assert token is None and diag["mode"] == "SCOPE_MISMATCH"


def test_exchange_refuses_when_the_token_endpoint_fails(monkeypatch):
    import urllib.error

    def boom(*_a, **_k):
        raise urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(handoff.urllib.request, "urlopen", boom)
    token, diag = handoff.exchange_code("code", "verifier")
    assert token is None and diag["mode"].startswith("TOKEN_EXCHANGE_")


class NeverRevokeAnAlreadyProvenGrantTests(unittest.TestCase):
    """Re-running the proof must not cost the channel its upload token.

    Google's revoke endpoint takes a grant, not a token. The same OAuth client
    holds CH1's long-lived upload token, so a second proof run has twice taken
    the upload grant with it and dropped the lane to HTTP_400. The safe rule is
    that a receipt is minted once: if one is already stored, the grant is
    already proven and the revoke must not run at all.
    """

    def test_no_pat_means_not_proven(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(handoff.receipt_already_stored())

    def _patched(self, present: set[str]):
        calls = []

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def fake_urlopen(request, timeout=0):
            name = str(request.full_url).rsplit("/", 1)[-1]
            calls.append(name)
            if name in present:
                return _Resp()
            raise OSError("404")

        return fake_urlopen, calls

    def test_both_secrets_present_means_proven(self) -> None:
        fake, calls = self._patched({handoff.SECRET_RECEIPT, handoff.SECRET_PIN})
        with mock.patch.object(handoff.urllib.request, "urlopen", fake):
            self.assertTrue(handoff.receipt_already_stored("o/r", "pat"))
        self.assertEqual(set(calls), {handoff.SECRET_RECEIPT, handoff.SECRET_PIN})

    def test_only_the_receipt_is_not_enough(self) -> None:
        fake, _ = self._patched({handoff.SECRET_RECEIPT})
        with mock.patch.object(handoff.urllib.request, "urlopen", fake):
            self.assertFalse(handoff.receipt_already_stored("o/r", "pat"))

    def test_an_error_is_treated_as_unproven_not_as_proven(self) -> None:
        def boom(*_a, **_k):
            raise OSError("network")

        with mock.patch.object(handoff.urllib.request, "urlopen", boom):
            self.assertFalse(handoff.receipt_already_stored("o/r", "pat"))

    def test_exchange_returns_zero_without_revoking_when_already_proven(self) -> None:
        revoked = []
        with mock.patch.object(handoff, "exchange_code",
                               lambda *a, **k: ("access", {"mode": "OK"})), \
             mock.patch.object(handoff, "observe_channel",
                               lambda *a, **k: ({"channel_id": CHANNEL_ID,
                                                 "handle": portable.EXPECTED_HANDLE},
                                                {"mode": "OK"})), \
             mock.patch.object(handoff, "receipt_already_stored", lambda *a, **k: True), \
             mock.patch.object(handoff, "_creds", lambda: (CLIENT_ID, "secret")), \
             mock.patch.object(handoff.portable, "revoke",
                               lambda *a, **k: revoked.append(1) or True):
            import contextlib
            import io as _io
            with contextlib.redirect_stdout(_io.StringIO()):
                code = handoff.main(["--exchange", "some-code"])
        self.assertEqual(code, 0)
        self.assertEqual(revoked, [], "a proven grant must not be revoked again")
