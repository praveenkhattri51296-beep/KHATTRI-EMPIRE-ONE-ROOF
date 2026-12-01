#!/usr/bin/env python3
"""EXIF / Owner-leak scrubber + False-Strike SHA-256 counter-proof — Stage 1.

Ported from kit-source-v11.23/app/scripts/exif_scrubber.py (standby laptop
kit) into the GitHub-Actions CH1 pipeline so the daily autopilot runs it
automatically on any JPEG/PNG assets every cycle (see
ch1_stage1_autorun.py). Logic is unchanged. CH1 does not generate a custom
thumbnail image file today (YouTube auto-picks one), so this currently has
nothing to scrub in normal operation -- it activates automatically the day
a thumbnail-image step is added, with no further wiring needed.

Two jobs, both offline and both about keeping the Owner's identity out of
published media:

  1. SCRUB — strip metadata that can leak who made a file and where: JPEG
     APP1/EXIF, XMP, IPTC and comment segments; PNG text chunks (tEXt, iTXt,
     zTXt) and ancillary metadata chunks. The scrubbed copy is written beside
     the original; the original is NEVER modified or deleted. Pure Python,
     no third-party decoder, no network.

  2. COUNTER-PROOF — for every scrubbed file, emit a SHA-256 receipt binding
     the ORIGINAL bytes, the SCRUBBED bytes, the scrub timestamp and the
     scrubber schema. If a false copyright strike ever lands, this receipt is
     the Owner's timestamped proof of prior, independent creation.

Truth rules this module will not break:

* Copy-only. Originals are read, never written, never deleted. A scrubbed
  file that fails verification is discarded, never shipped.
* Only JPEG (.jpg/.jpeg) and PNG (.png) are scrubbed. Anything else is
  reported `unsupported`, never guessed at.
* A receipt is only written for a scrubbed file whose own SHA-256 re-verifies
  after the write. No receipt, no claim.
* Zero-Mix: scrubbing is per-file and per-pillar agnostic; it never mixes
  CH1/CH2/IG/FB assets. RULE 10: it refuses to read or write any .pem/.key.

Usage:
    python -I -B app/scripts/exif_scrubber.py --file photo.jpg
    python -I -B app/scripts/exif_scrubber.py --dir assets --runtime runtime

Exit codes: 0 scrubbed + receipt, 1 refused, 2 nothing scrubbed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import tempfile
import struct
import sys
import zlib
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_EXIF_SCRUB_RECEIPT_V1"

JPEG_SUFFIXES = (".jpg", ".jpeg")
PNG_SUFFIXES = (".png",)
SUPPORTED_SUFFIXES = JPEG_SUFFIXES + PNG_SUFFIXES
REFUSED_SUFFIXES = (".pem", ".key", ".kdbx", ".pfx", ".p12")

# JPEG markers that carry metadata and are dropped. SOS (0xDA) and everything
# after it (the entropy-coded scan) is preserved byte-for-byte.
_JPEG_DROP_MARKERS = frozenset({0xE1, 0xE0, 0xED, 0xEE, 0xFE})  # APP1, APP0, APP13, APP14, COM
# PNG ancillary chunks dropped (text/metadata); critical chunks are kept.
# tRNS is ancillary in PNG syntax but encodes pixel transparency, not identity
# metadata. Preserve it with PLTE/IDAT or transparent pixels become opaque.
_PNG_DROP_CHUNKS = frozenset({
    b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME", b"pHYs", b"gAMA",
    b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"hIST",
    b"sPLT", b"oFFs", b"pCAL", b"sCAL", b"gIFg", b"gIFt", b"gIFx",
    b"fRAc", b"acTL", b"fcTL", b"fdAT", b"prVt", b"sTER", b"dSIG",
    b"eXIf",
})


def clean_path_arg(raw: object) -> str:
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def path_problem(raw: object) -> str | None:
    text = "" if raw is None else str(raw)
    for ch in text:
        if ch in ('"', "'"):
            return "embedded_quote"
        if ord(ch) < 32 or ch == "\x7f":
            return "control_character"
    return None


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def scrub_jpeg(data: bytes) -> bytes | None:
    """Return the JPEG with metadata segments removed, or None if unparseable."""
    if len(data) < 4 or data[0:2] != b"\xff\xd8":
        return None
    out = bytearray(data[0:2])  # SOI
    pos = 2
    end = len(data)
    while pos < end:
        if data[pos] != 0xFF:
            return None  # malformed: expected a marker
        marker = data[pos + 1] if pos + 1 < end else 0
        if marker == 0xDA:  # SOS: copy the rest verbatim and stop.
            out.extend(data[pos:])
            return bytes(out)
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD9:
            out.extend(data[pos:pos + 2])
            pos += 2
            continue
        if pos + 4 > end:
            return None
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if length < 2 or pos + 2 + length > end:
            return None
        segment = data[pos:pos + 2 + length]
        if marker not in _JPEG_DROP_MARKERS:
            out.extend(segment)
        pos += 2 + length
    return bytes(out)


def scrub_png(data: bytes) -> bytes | None:
    """Return the PNG with metadata chunks removed, or None if unparseable."""
    signature = b"\x89PNG\r\n\x1a\n"
    if len(data) < 8 or data[0:8] != signature:
        return None
    out = bytearray(signature)
    pos = 8
    end = len(data)
    seen_ihdr = False
    while pos < end:
        if pos + 12 > end:
            return None
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        chunk_type = data[pos + 4:pos + 8]
        chunk_end = pos + 8 + length + 4
        if chunk_end > end:
            return None
        chunk = data[pos:chunk_end]
        if chunk_type == b"IHDR":
            seen_ihdr = True
        if chunk_type not in _PNG_DROP_CHUNKS:
            out.extend(chunk)
        pos = chunk_end
        if chunk_type == b"IEND":
            break
    if not seen_ihdr:
        return None
    return bytes(out)


def scrub_bytes(data: bytes, suffix: str) -> bytes | None:
    low = suffix.lower()
    if low in JPEG_SUFFIXES:
        return scrub_jpeg(data)
    if low in PNG_SUFFIXES:
        return scrub_png(data)
    return None


def _matching_output(path: Path, expected: bytes) -> bool:
    """Read back only a stable, unlinked regular output; never follow aliases."""
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or getattr(before, "st_file_attributes", 0) & 0x400
            or before.st_size != len(expected)):
        return False
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened):
            return False
        raw = stream.read(len(expected) + 1)
        after = os.fstat(stream.fileno())
    current = path.lstat()
    fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_nlink")
    return (raw == expected and all(getattr(before, key) == getattr(after, key)
            == getattr(current, key) for key in fields))


def scrub_file(source: Path, out_dir: Path) -> dict:
    """Scrub one file and write a counter-proof receipt. Never raises."""
    record: dict = {"source": str(source), "state": "unknown"}
    low = source.name.lower()
    if any(low.endswith(sfx) for sfx in REFUSED_SUFFIXES):
        record["state"] = "refused"
        record["reason"] = "secret_suffix_refused"
        return record
    if source.is_symlink():
        record["state"] = "refused"
        record["reason"] = "symlink_source_rejected"
        return record
    if not any(low.endswith(sfx) for sfx in SUPPORTED_SUFFIXES):
        record["state"] = "unsupported"
        record["reason"] = "not_jpeg_or_png"
        return record
    try:
        original = source.read_bytes()
    except OSError as exc:
        record["state"] = "failed"
        record["reason"] = f"read_failed:{type(exc).__name__}"
        return record

    scrubbed = scrub_bytes(original, source.suffix)
    if scrubbed is None:
        record["state"] = "failed"
        record["reason"] = "unparseable_image"
        return record

    out_path = out_dir / f"{source.stem}.scrubbed{source.suffix.lower()}"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(out_path):
            fd, temporary = tempfile.mkstemp(prefix=f".{out_path.name}-", suffix=".tmp", dir=out_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(scrubbed)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    if os.name == "nt":
                        os.rename(temporary, out_path)  # Windows: refuse existing target.
                    else:
                        os.link(temporary, out_path, follow_symlinks=False)  # Atomic no-clobber.
                except FileExistsError:
                    pass  # Concurrent output must independently match below.
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        # Reuse matching output without replacing it. Conflicts/aliases never
        # earn a receipt and are never overwritten or removed.
        if not _matching_output(out_path, scrubbed):
            record["state"] = "failed"
            record["reason"] = "scrubbed_output_conflict_or_unconfirmed"
            return record
        landed = scrubbed
    except OSError as exc:
        record["state"] = "failed"
        record["reason"] = f"write_failed:{type(exc).__name__}"
        return record
    if _sha256(landed) != _sha256(scrubbed):
        record["state"] = "failed"
        record["reason"] = "scrubbed_output_mismatch"
        return record

    record.update({
        "state": "scrubbed",
        "scrubbed_path": str(out_path),
        "original_sha256": _sha256(original),
        "scrubbed_sha256": _sha256(scrubbed),
        "original_bytes": len(original),
        "scrubbed_bytes": len(scrubbed),
        "bytes_removed": len(original) - len(scrubbed),
        "scrubbed_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "receipt_schema": SCHEMA,
        "network_calls": 0,
    })
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EXIF scrubber + false-strike counter-proof.")
    ap.add_argument("--file", default=None, help="Single image to scrub")
    ap.add_argument("--dir", default=None, help="Folder of images to scrub")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder for receipts")
    ap.add_argument("--out-dir", default=None,
                    help="Scrubbed output folder (default <runtime>/scrubbed)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    if (args.file is None) == (args.dir is None):
        print("EXIF_SCRUB_REFUSED reason=exactly_one_of_file_or_dir_required", flush=True)
        return 1
    for label, raw in (("file", args.file), ("dir", args.dir),
                       ("runtime", args.runtime), ("out-dir", args.out_dir)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"EXIF_SCRUB_REFUSED reason={problem} arg={label}", flush=True)
                return 1

    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    out_dir = (Path(clean_path_arg(args.out_dir)).expanduser()
               if args.out_dir else runtime / "scrubbed")
    if args.file:
        files = [Path(clean_path_arg(args.file)).expanduser()]
    else:
        root = Path(clean_path_arg(args.dir)).expanduser()
        if not root.is_dir():
            print(f"EXIF_SCRUB_REFUSED reason=dir_missing path={_diag_path(root)}", flush=True)
            return 1
        files = sorted(p for p in root.iterdir()
                       if p.is_file() and p.name.lower().endswith(SUPPORTED_SUFFIXES))

    records = [scrub_file(f, out_dir) for f in files]
    scrubbed = [r for r in records if r["state"] == "scrubbed"]

    receipts_path = runtime / "counter-proof-receipts.json"
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = receipts_path.with_name(f".{receipts_path.name}.tmp")
        tmp.write_text(json.dumps({
            "schema": SCHEMA,
            "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "receipts": scrubbed,
            "network_calls": 0,
            "publish_authorized": False,
            "uploads_performed": 0,
            "zero_mix": True,
        }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(receipts_path)
    except OSError as exc:
        print(f"EXIF_SCRUB_RECEIPT_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    for r in records:
        print(f"EXIF_SCRUB state={r['state']} file={_diag_path(r['source'])} "
              f"reason={r.get('reason', '-')}", flush=True)
    print(f"EXIF_SCRUB_OK receipts={len(scrubbed)} path={_diag_path(receipts_path)} "
          f"originals_untouched=True network_calls=0", flush=True)
    return 0 if scrubbed else 2


if __name__ == "__main__":
    raise SystemExit(main())
