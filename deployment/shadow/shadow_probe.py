#!/usr/bin/env python3
"""Staging-only hosting probe. It never starts the creator control plane.

This is a fixed-response process for testing a hosting path, not a cloud health
check of the ecosystem, a production worker, an alert service, or a release
gate. No project modules, data files, secrets, or provider clients are read.
"""
from __future__ import annotations

import os
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Mapping

LIVE = (b'{"service":"hosting-shadow","status":"alive",'
        b'"scope":"probe-only","automation_started":false,'
        b'"ecosystem_verified":false}\n')
HELD = (b'{"service":"hosting-shadow","status":"held",'
        b'"reason":"ECOSYSTEM_NOT_VERIFIED","automation_started":false,'
        b'"ecosystem_verified":false}\n')
NOT_FOUND = b'{"status":"not_found"}\n'
NOT_ALLOWED = b'{"status":"method_not_allowed"}\n'
ERROR = b'{"status":"invalid_request"}\n'


def settings(env: Mapping[str, str]) -> tuple[str, int]:
    """Accept only explicit shadow mode, supported bind addresses and a port."""
    if env.get("SHADOW_PROBE_MODE") != "1":
        raise ValueError("shadow mode required")
    host = env.get("SHADOW_BIND", "127.0.0.1")
    port = env.get("PORT", "8080")
    if host not in {"127.0.0.1", "0.0.0.0"}:
        raise ValueError("invalid bind")
    if not isinstance(port, str) or not re.fullmatch(r"[0-9]{1,5}", port):
        raise ValueError("invalid port")
    number = int(port)
    if not 1 <= number <= 65535:
        raise ValueError("invalid port")
    return host, number


class ProbeServer(HTTPServer):
    """Single-request-at-a-time server; not a production reverse proxy."""

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(3.0)
        return connection, address

    def handle_error(self, _request, _client_address) -> None:
        # A disconnected client must not cause request details or a traceback
        # to enter service logs.
        return


class ProbeHandler(BaseHTTPRequestHandler):
    server_version = "hosting-shadow"
    sys_version = ""

    def log_message(self, _format: str, *args: object) -> None:
        # Request paths and headers may contain sensitive data; do not log them.
        return

    def _reply(self, status: int, body: bytes, *, head: bool = False,
               allow: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        if allow:
            self.send_header("Allow", "GET, HEAD")
        self.end_headers()
        self.close_connection = True
        if not head:
            self.wfile.write(body)

    def _get(self, *, head: bool = False) -> None:
        if self.path == "/livez":
            self._reply(200, LIVE, head=head)
        elif self.path == "/readyz":
            self._reply(503, HELD, head=head)
        else:
            self._reply(404, NOT_FOUND, head=head)

    def do_GET(self) -> None:
        self._get()

    def do_HEAD(self) -> None:
        self._get(head=True)

    def _not_allowed(self) -> None:
        self._reply(405, NOT_ALLOWED, allow=True)

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_TRACE = _not_allowed

    def send_error(self, code: int, message=None, explain=None) -> None:
        # Never reflect the path, request line, supplied headers or error text.
        self._reply(code, ERROR, head=getattr(self, "command", None) == "HEAD")


def main() -> int:
    try:
        host, port = settings(os.environ)
        with ProbeServer((host, port), ProbeHandler) as server:
            print("SHADOW_PROBE_ONLY: ecosystem readiness is not verified", flush=True)
            server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError):
        # Do not echo environment values, paths, exception details or secrets.
        print("SHADOW_PROBE_START_BLOCKED", file=sys.stderr, flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
