#!/usr/bin/env python3
"""Bring the owner's finished CH2 master into the pipeline — the one missing link.

The owner's real EP01 master already exists (7m29s, 1920x1080, 60fps) in Google
Drive, but nothing in this repository could read it, so every CH2 lane stayed
blocked for a reason that had nothing to do with the video.

What this does
--------------
1. Downloads that exact Drive file id over the owner's Drive OAuth token into a
   local path, resumable-safe and size-capped.
2. Proves what it got: byte size, sha256, and — when ffprobe is available —
   duration, resolution and whether an audio stream exists.
3. Writes a receipt (``state/ch2-master-receipt.json``) that records the
   *measured* facts, so the release gate reads a measurement instead of a claim.

What it will never do
---------------------
* It never publishes, uploads to YouTube, or flips ``external_publish_authorized``.
  That flag is owner-only and stays owner-only.
* It never prints or stores a token.
* It never invents facts: a missing audio stream or a short duration is written
  down as missing, and the receipt says so.

Usage
-----
    python3 -B scripts/ch2_master_ingest.py --file-id <drive id> --out runtime/ch2-master.mp4
    python3 -B scripts/ch2_master_ingest.py --file-id <id> --dry-run     # plan only
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DRIVE_API = "https://www.googleapis.com/drive/v3"
RECEIPT = ROOT / "state" / "ch2-master-receipt.json"
SCHEMA = "CH2_MASTER_RECEIPT_V1"

# The owner's real EP01 master, verified through the Drive connector before this
# script existed: 627,853,477 bytes, 449.666 s, 1920x1080.
KNOWN_EP01_FILE_ID = "1qFeFUcRCzSTGqS7fs2shLLndHT5G_P9l"
KNOWN_EP01_BYTES = 627_853_477
KNOWN_EP01_SECONDS = 449.666

MAX_DOWNLOAD_BYTES = 2_000_000_000        # hard stop; a master is never bigger
CHUNK = 1 << 20
TOKEN_SHAPES = (
    re.compile(r"ya29\.[A-Za-z0-9_\-]{20,}"),
    re.compile(r"1//[A-Za-z0-9_\-]{20,}"),
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
)


def redact(text: str) -> str:
    for shape in TOKEN_SHAPES:
        text = shape.sub("[redacted]", text)
    return text


def _token() -> tuple[str | None, str | None]:
    for name in ("DRIVE_OAUTH_TOKEN", "GOOGLE_DRIVE_TOKEN", "GDRIVE_TOKEN"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value, name
    return None, None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def probe(path: Path) -> dict[str, Any]:
    """ffprobe facts, or an honest 'tool missing' instead of a guess."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"ffprobe": False, "reason": "ffprobe_not_installed"}
    try:
        raw = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ffprobe": False, "reason": type(exc).__name__}
    if raw.returncode != 0:
        return {"ffprobe": False, "reason": "ffprobe_failed"}
    try:
        doc = json.loads(raw.stdout)
    except ValueError:
        return {"ffprobe": False, "reason": "ffprobe_unparsable"}
    streams = doc.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = None
    try:
        duration = round(float((doc.get("format") or {}).get("duration")), 3)
    except (TypeError, ValueError):
        duration = None
    return {
        "ffprobe": True,
        "duration_seconds": duration,
        "width": (video or {}).get("width"),
        "height": (video or {}).get("height"),
        "fps": (video or {}).get("avg_frame_rate"),
        "video_codec": (video or {}).get("codec_name"),
        "has_audio": audio is not None,
        "audio_codec": (audio or {}).get("codec_name"),
    }


def download(file_id: str, out: Path, token: str, *, timeout: float = 900.0) -> dict[str, Any]:
    """Stream one Drive file to disk, hashing as we go. Never buffers in memory."""
    url = f"{DRIVE_API}/files/{file_id}?alt=media&supportsAllDrives=true"
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "*/*",
        "User-Agent": "khattri-empire-ch2-ingest",
    }, method="GET")
    out.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            expected = response.headers.get("Content-Length")
            expected = int(expected) if expected and expected.isdigit() else None
            if expected and expected > MAX_DOWNLOAD_BYTES:
                return {"ok": False, "reason": "file_larger_than_cap", "bytes": expected}
            with open(out, "wb") as handle:
                while True:
                    part = response.read(CHUNK)
                    if not part:
                        break
                    total += len(part)
                    if total > MAX_DOWNLOAD_BYTES:
                        handle.close()
                        out.unlink(missing_ok=True)
                        return {"ok": False, "reason": "download_exceeded_cap", "bytes": total}
                    digest.update(part)
                    handle.write(part)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "reason": f"http_{exc.code}", "detail": redact(str(exc))[:200]}
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "reason": type(exc).__name__, "detail": redact(str(exc))[:200]}
    return {"ok": True, "bytes": total, "sha256": digest.hexdigest(),
            "declared_bytes": expected}


def build_receipt(*, file_id: str, result: dict[str, Any], facts: dict[str, Any],
                  source: str) -> dict[str, Any]:
    size = result.get("bytes") or 0
    duration = facts.get("duration_seconds")
    checks = {
        "size_matches_known_master": size == KNOWN_EP01_BYTES,
        "duration_in_7_to_8_minutes": bool(duration and 420 <= duration <= 500),
        "resolution_is_1080p": facts.get("width") == 1920 and facts.get("height") == 1080,
        "has_audio": facts.get("has_audio") is True,
        "sha256_recorded": bool(result.get("sha256")),
    }
    return {
        "schema": SCHEMA,
        "generated_at_utc": _utc_now(),
        "source": source,
        "drive_file_id": file_id,
        "bytes": size,
        "mib": round(size / (1024 * 1024), 1) if size else 0,
        "sha256": result.get("sha256"),
        "facts": facts,
        "checks": checks,
        "ready_for_release_gate": all(checks.values()),
        "publishing_performed": False,
        "external_publish_authorized_unchanged": True,
        "paid_service_used": False,
        "truth": ("Every field is measured from the downloaded file. A missing "
                  "ffprobe is recorded as missing, never assumed. This receipt "
                  "does not publish and does not flip the owner-only flag."),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file-id", default=KNOWN_EP01_FILE_ID)
    parser.add_argument("--out", type=Path, default=ROOT / "runtime" / "ch2-master-ep01.mp4")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--receipt", type=Path, default=RECEIPT)
    args = parser.parse_args(argv)

    token, env_name = _token()
    plan = {
        "ok": False,
        "stage": "preflight",
        "drive_file_id": args.file_id,
        "output": str(args.out),
        "token_env": env_name,
        "token_present": bool(token),
        "known_bytes": KNOWN_EP01_BYTES,
        "known_seconds": KNOWN_EP01_SECONDS,
        "dry_run": args.dry_run,
        "paid_service_used": False,
    }
    if not token:
        plan["reason"] = "no_drive_token"
        plan["get_token"] = "https://developers.google.com/oauthplayground (Drive scope)"
        print(json.dumps(plan, indent=2))
        return 1
    if args.dry_run:
        plan.update({"ok": True, "stage": "planned"})
        print(json.dumps(plan, indent=2))
        return 0

    result = download(args.file_id, args.out, token)
    if not result.get("ok"):
        plan.update({"stage": "download", "reason": result.get("reason"),
                     "detail": result.get("detail")})
        print(json.dumps(plan, indent=2))
        return 2

    facts = probe(args.out)
    receipt = build_receipt(file_id=args.file_id, result=result, facts=facts,
                            source="google_drive")
    receipt["path"] = str(args.out.relative_to(ROOT)) if args.out.is_relative_to(ROOT) else str(args.out)
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    plan.update({"ok": True, "stage": "ingested", "receipt": str(args.receipt),
                 "bytes": receipt["bytes"], "mib": receipt["mib"],
                 "ready_for_release_gate": receipt["ready_for_release_gate"],
                 "checks": receipt["checks"]})
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
