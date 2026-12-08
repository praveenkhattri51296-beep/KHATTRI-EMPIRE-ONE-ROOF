#!/usr/bin/env python3
"""Bounded protocol-v2 capability preflight; never fetch Git objects.

An advertised filter is necessary but is not, by itself, proof that a checkout
excluded protected blobs. This module never authorizes a checkout.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request

try:
    from scripts.pr_change_metadata import REPOSITORY
except ModuleNotFoundError:
    from pr_change_metadata import REPOSITORY

MAX_CAPABILITY_BYTES = 65_536


class TransportError(ValueError):
    """Transport capabilities are unavailable or cannot be trusted."""


@dataclass(frozen=True)
class TransportCapabilities:
    protocol_v2: bool = True
    filter_advertised: bool = True
    shallow_advertised: bool = True
    checkout_authorized: bool = False


def parse_capability_advertisement(raw: bytes) -> TransportCapabilities:
    """Require protocol v2 plus advertised shallow and object filtering.

    Accept only a capability advertisement, not references, Git objects, or a
    packet stream containing a request/response body. Values are never logged.
    """
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_CAPABILITY_BYTES:
        raise TransportError('Git capability metadata unavailable')
    position = 0
    groups: list[list[bytes]] = [[]]
    while position < len(raw):
        if position + 4 > len(raw):
            raise TransportError('Git capability metadata malformed')
        header = raw[position:position + 4]
        if any(c not in b'0123456789abcdef' for c in header):
            raise TransportError('Git capability metadata malformed')
        length = int(header, 16)
        position += 4
        if length == 0:
            groups.append([])
            continue
        if length < 4 or length > 65_520 or position + length - 4 > len(raw):
            raise TransportError('Git capability metadata malformed')
        payload = raw[position:position + length - 4]
        position += length - 4
        if not payload.endswith(b'\n') or b'\0' in payload or b'\r' in payload:
            raise TransportError('Git capability metadata malformed')
        try:
            text = payload[:-1].decode('ascii')
        except UnicodeError:
            raise TransportError('Git capability metadata malformed') from None
        if not text or any(ord(c) < 32 or ord(c) > 126 for c in text):
            raise TransportError('Git capability metadata malformed')
        groups[-1].append(payload[:-1])
    if not raw.endswith(b'0000'):
        raise TransportError('Git capability metadata incomplete')
    if groups and not groups[-1]:
        groups.pop()
    if groups and groups[0] == [b'# service=git-upload-pack']:
        groups.pop(0)
    if len(groups) != 1 or not groups[0] or groups[0][0] != b'version 2':
        raise TransportError('Git protocol v2 is required')
    caps = groups[0][1:]
    names = [item.split(b'=', 1)[0] for item in caps]
    if (len(caps) > 64 or len(set(names)) != len(names)
            or any(not re.fullmatch(rb'[A-Za-z0-9][A-Za-z0-9-]*', name) for name in names)):
        raise TransportError('Git capability metadata malformed')
    fetch = [item.split(b'=', 1)[1] for item in caps if item.startswith(b'fetch=')]
    formats = [item.split(b'=', 1)[1] for item in caps if item.startswith(b'object-format=')]
    if len(fetch) != 1 or b'filter' not in fetch[0].split() or b'shallow' not in fetch[0].split():
        raise TransportError('Git shallow blob filtering is unavailable')
    if len(formats) > 1 or (formats and formats != [b'sha1']):
        raise TransportError('Git object format is not supported')
    return TransportCapabilities()


def read_v2_advertisement(stream) -> bytes:
    """Read only a v2 capability stream, stopping before any v1 refs payload."""
    consumed = 0

    def read_exact(length: int) -> bytes:
        nonlocal consumed
        if consumed + length > MAX_CAPABILITY_BYTES:
            raise TransportError('Git capability metadata over budget')
        data = bytearray()
        while len(data) < length:
            remaining = length - len(data)
            chunk = stream.read(remaining)
            if not isinstance(chunk, bytes) or not chunk or len(chunk) > remaining:
                raise TransportError('Git capability metadata incomplete')
            data.extend(chunk)
            consumed += len(chunk)
        return bytes(data)

    def header_for(payload: bytes) -> bytes:
        return f'{len(payload) + 4:04x}'.encode('ascii')

    service = b'# service=git-upload-pack\n'
    version = b'version 2\n'
    first = read_exact(4)
    result = bytearray(first)
    if first == header_for(service):
        payload = read_exact(len(service))
        separator = read_exact(4)
        result.extend(payload + separator)
        if payload != service or separator != b'0000':
            raise TransportError('Git capability metadata malformed')
        first = read_exact(4)
        result.extend(first)
    if first != header_for(version):
        # In a v1 advertisement the next packet can contain reference names.
        # Reject its length header without reading that packet's payload.
        raise TransportError('Git protocol v2 is required')
    payload = read_exact(len(version))
    result.extend(payload)
    if payload != version:
        raise TransportError('Git protocol v2 is required')
    while len(result) <= MAX_CAPABILITY_BYTES:
        header = read_exact(4)
        result.extend(header)
        if header == b'0000':
            return bytes(result)
        if any(c not in b'0123456789abcdef' for c in header):
            raise TransportError('Git capability metadata malformed')
        length = int(header, 16)
        if length < 4 or length > 65_520 or len(result) + length - 4 > MAX_CAPABILITY_BYTES:
            raise TransportError('Git capability metadata over budget')
        result.extend(read_exact(length - 4))
    raise TransportError('Git capability metadata over budget')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def github_capabilities(repository: str, token: str) -> TransportCapabilities:
    """Request only GitHub's protocol capability advertisement.

    The URL is fixed to github.com, proxies and redirects are disabled, and
    credentials and response bytes are never printed. No refs or objects are
    requested. Any unsupported or ambiguous response is blocked.
    """
    if (not isinstance(repository, str) or not REPOSITORY.fullmatch(repository)
            or any(part in ('.', '..') for part in repository.split('/'))
            or not isinstance(token, str) or not token or '\n' in token or '\r' in token):
        raise TransportError('Git capability metadata unavailable')
    try:
        credential = base64.b64encode(('x-access-token:' + token).encode('ascii')).decode('ascii')
    except UnicodeError:
        raise TransportError('Git capability metadata unavailable') from None
    url = 'https://github.com/' + repository + '.git/info/refs?service=git-upload-pack'
    request = urllib.request.Request(url, headers={
        'Authorization': 'Basic ' + credential,
        'Git-Protocol': 'version=2',
        'Accept': 'application/x-git-upload-pack-advertisement',
        'User-Agent': 'repository-safe-git-preflight',
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                         urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=30) as response:
            if (response.status != 200 or response.headers.get_content_type()
                    != 'application/x-git-upload-pack-advertisement'):
                raise TransportError('Git capability metadata unavailable')
            length = response.headers.get('Content-Length')
            if length is not None and (not length.isdecimal() or int(length) > MAX_CAPABILITY_BYTES):
                raise TransportError('Git capability metadata over budget')
            raw = read_v2_advertisement(response)
    except (OSError, urllib.error.URLError, ValueError):
        raise TransportError('Git capability metadata unavailable') from None
    return parse_capability_advertisement(raw)


def probe(repository: str, token: str) -> dict:
    """Return an explicit verdict for the scheduler, never a silent blank.

    This gate exists so a scheduler can tell "capabilities proven" apart from
    "not observable here". Both are refusals to authorize a checkout; only the
    first is a pass. Without this entry a run printed nothing, so every caller
    saw a missing verdict and could not distinguish unproven from healthy.
    """
    try:
        capabilities = github_capabilities(repository, token)
    except TransportError as exc:
        return {
            "ok": False,
            "state": "CAPABILITIES_NOT_OBSERVABLE",
            "reason": str(exc),
            "checkout_authorized": False,
        }
    return {
        "ok": bool(capabilities.protocol_v2
                   and capabilities.filter_advertised
                   and capabilities.shallow_advertised),
        "state": "V2_SHALLOW_FILTER_PROVEN",
        "checkout_authorized": False,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Needs a token; with none it reports unobservable."""
    argv = sys.argv[1:] if argv is None else argv
    repository = argv[0] if argv else ""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    report = probe(repository, token)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
