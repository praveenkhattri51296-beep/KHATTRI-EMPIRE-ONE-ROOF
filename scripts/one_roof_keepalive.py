#!/usr/bin/env python3
"""Probe the One Roof container and record exactly what answered.

Three probes are attempted, in order, and the first that answers wins:
  1. the container health path
  2. the root path
  3. the TCP/TLS handshake only

Every outcome is recorded. An unreachable host stays unreachable in the file;
there is no default that says up.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HOST = "https://youtube-uploader-qbs4.onrender.com"
PATHS = ("/one-roof", "/healthz", "/")
UA = {"User-Agent": "khattri-empire-keepalive"}


def probe(url: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"url": url, "ok": True, "status": resp.status,
                    "bytes": len(resp.read(2048))}
    except urllib.error.HTTPError as exc:
        return {"url": url, "ok": False, "status": exc.code, "reason": "http_error"}
    except (urllib.error.URLError, ssl.SSLError, socket.timeout, OSError) as exc:
        return {"url": url, "ok": False, "reason": type(exc).__name__,
                "detail": str(exc)[:160]}


def tls_handshake(host: str, timeout: int = 15) -> dict:
    parsed = host.replace("https://", "").split("/")[0]
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((parsed, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=parsed) as tls:
                return {"host": parsed, "ok": True,
                        "protocol": tls.version(), "cipher": tls.cipher()[0]}
    except Exception as exc:  # noqa: BLE001 - the failure type is the result
        return {"host": parsed, "ok": False, "reason": type(exc).__name__,
                "detail": str(exc)[:160]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("ONE_ROOF_URL", DEFAULT_HOST))
    ap.add_argument("--write")
    args = ap.parse_args()

    http = [probe(args.host.rstrip("/") + path) for path in PATHS]
    alive = next((r for r in http if r.get("ok")), None)
    handshake = tls_handshake(args.host) if not alive else {"skipped": "http answered"}

    record = {
        "schema": "ONE_ROOF_KEEPALIVE_V1",
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": args.host,
        "up": bool(alive),
        "answered": alive,
        "http_probes": http,
        "tls": handshake,
        "truth": ("A skipped probe is not an up. This file records what the "
                  "runner saw at this minute and nothing about the minutes between."),
    }
    out = Path(args.write) if args.write else None
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2))
    return 0 if record["up"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
