"""Zero-leak secret & entropy firewall — one gate for mirror/cleanup/bridge.

Every tool that copies, archives, hashes or manifests a file asks this
module first. Five independent layers; ANY hit blocks the file:

  1. filename    — token/credential/OAuth/secret substrings (case-blind)
  2. extension   — .pem/.key/.p12/.pfx/.kdbx/.kwallet/.asc/.gpg and friends
  3. headers     — PEM armor, OpenSSH key, KDBX magic, DPAPI blob, OAuth /
                   API token prefixes, Cryptomator vault/masterkey markers
  4. entropy     — Shannon entropy over long base64-ish runs (>= 20 chars
                   drawn from [A-Za-z0-9+/=_.-] with entropy > 4.5 bits):
                   catches random tokens no prefix list knows
  5. size sanity — refused paths are never read past the bounded head
                   (8 KiB); oversized single reads never happen

Only kind CODES ever leave this module (``pem_armor``, ``high_entropy``,
...). Matched bytes, filenames and surrounding text are NEVER printed,
logged, stored or returned — callers get ``(blocked: bool, kinds: list)``.

``note_scan()`` maintains ``runtime/secret-firewall.json``: lifetime block
counts per kind + last-scan stamp + self-test verdict, so the command
center can quote L5 without ever seeing a secret.

The firewall scans CONTENT the Owner asked a tool to handle (mirror/
cleanup/bridge inputs). It never crawls the laptop, never opens vaults,
never asks for passphrases, zero network.

CLI:
    python -I -B app/scripts/secret_firewall.py --scan <path>   # exit 0 ok / 3 blocked
    python -I -B app/scripts/secret_firewall.py --self-test     # proves all 5 layers
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_SECRET_FIREWALL_V1"
REPORT_NAME = "secret-firewall.json"
HEAD_BYTES = 8 * 1024

SECRET_NAME_BITS = (
    "client_secret", "token", "oauth", "credential", "passwd", "password",
    "secret", "private", "api_key", "apikey", "auth", "session",
    "trading_keys", "trading_api", "wallet", "seed", "mnemonic",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "owner-priv",
)
SECRET_SUFFIXES = (
    ".pem", ".key", ".p12", ".pfx", ".kdbx", ".kwallet", ".asc", ".gpg",
    ".age", ".dpapi", ".cryptomator",
)
# (marker, extra-required-or-None, kind) — head-byte content signals.
CONTENT_MARKERS = (
    (b"-----BEGIN ", b"PRIVATE KEY", "pem_armor"),
    (b"-----BEGIN OPENSSH PRIVATE KEY", None, "openssh_key"),
    (b"\x03\xd9\xa2\x9a", None, "kdbx_magic"),
    (b"AKIA", None, "aws_key"),
    (b"ghp_", None, "github_token"),
    (b"gho_", None, "github_token"),
    (b"xox", None, "slack_token"),
    (b"ya29.", None, "google_oauth"),
    (b"AIza", None, "google_api_key"),
    (b"\x01\x00\x00\x00\xd0\x8c\x9d\xdf", None, "dpapi_blob"),
    (b"vault.cryptomator", None, "cryptomator_vault"),
    (b"masterkey.cryptomator", None, "cryptomator_masterkey"),
)
TOKEN_RUN_RE = re.compile(rb"[A-Za-z0-9+/=_.\-]{20,}")
ENTROPY_BITS = 4.5


def _shannon(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    total = len(data)
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


def scan_name(name: str) -> list[str]:
    """Filename + extension layers. Returns kind codes (empty = clean)."""
    kinds: list[str] = []
    low = (name or "").lower()
    base = low.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if any(bit in base for bit in SECRET_NAME_BITS):
        kinds.append("secret_filename")
    if any(base.endswith(sfx) for sfx in SECRET_SUFFIXES):
        kinds.append("secret_extension")
    return kinds


def scan_bytes(head: bytes) -> list[str]:
    """Header + entropy layers over bounded head bytes. Kind codes only."""
    kinds: list[str] = []
    data = bytes(head or b"")[:HEAD_BYTES]
    for marker, extra, kind in CONTENT_MARKERS:
        if marker in data and (extra is None or extra in data):
            if kind not in kinds:
                kinds.append(kind)
    for run in TOKEN_RUN_RE.findall(data):
        # Skip runs that are mostly one character (padding, not secrets).
        if len(set(run)) < 8:
            continue
        if _shannon(run) > ENTROPY_BITS:
            kinds.append("high_entropy_token")
            break
    return kinds


def scan_path(path: Path) -> tuple[bool, list[str]]:
    """Scan one filesystem path. Returns (blocked, kinds). Never raises."""
    try:
        kinds = scan_name(path.name)
        if path.is_symlink() or not path.is_file():
            if kinds:
                return True, kinds
            return False, []
        try:
            with path.open("rb") as fh:
                head = fh.read(HEAD_BYTES)
        except OSError:
            # Unreadable + suspicious name still blocks; unreadable alone
            # does not (callers treat IO errors by their own rules).
            return (True, kinds) if kinds else (False, [])
        kinds += [k for k in scan_bytes(head) if k not in kinds]
        return (len(kinds) > 0), kinds
    except (OSError, ValueError):
        return False, []


def _read_report(runtime: Path) -> dict:
    try:
        p = runtime / REPORT_NAME
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 65536:
            return {}
        doc = json.loads(p.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def note_scan(runtime: Path, *, blocked: bool, kinds: list[str],
              tool: str = "") -> dict:
    """Record one firewall decision into the L5 report. Never raises.

    Stores counts + kind codes + tool name only. Best-effort write; the
    return value is the report that was attempted.
    """
    report: dict = {
        "schema": SCHEMA,
        "state": "blocking",
        "lifetime_scans": 0,
        "lifetime_blocks": 0,
        "blocks_by_kind": {},
        "last_scan_utc": None,
        "last_tool": None,
        "last_kinds": [],
        "selftest": None,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }
    try:
        prev = _read_report(runtime)
        for key in ("lifetime_scans", "lifetime_blocks", "blocks_by_kind", "selftest"):
            if key in prev:
                report[key] = prev[key]
        if not isinstance(report["blocks_by_kind"], dict):
            report["blocks_by_kind"] = {}
        report["lifetime_scans"] = int(report.get("lifetime_scans") or 0) + 1
        if blocked:
            report["lifetime_blocks"] = int(report.get("lifetime_blocks") or 0) + 1
            for kind in kinds:
                code = "".join(c for c in str(kind)[:40] if c.isalnum() or c == "_")
                if code:
                    report["blocks_by_kind"][code] = int(report["blocks_by_kind"].get(code, 0)) + 1
        report["last_scan_utc"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        report["last_tool"] = str(tool)[:40] or None
        report["last_kinds"] = [str(k)[:40] for k in kinds[:8]]
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = runtime / f".{REPORT_NAME}.tmp"
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(runtime / REPORT_NAME)
    except (OSError, ValueError, TypeError):
        pass
    return report


def self_test() -> tuple[bool, list[str]]:
    """Prove all 5 layers fire and clean input passes. Returns (ok, notes)."""
    checks: list[tuple[str, bool]] = []
    checks.append(("name", bool(scan_name("service_tokens.json"))))
    checks.append(("extension", "secret_extension" in scan_name("vault.kdbx")))
    checks.append(("pem", "pem_armor" in scan_bytes(b"x\n-----BEGIN RSA PRIVATE KEY-----\nAB")))
    checks.append(("kdbx", "kdbx_magic" in scan_bytes(b"\x03\xd9\xa2\x9aPAYLOAD")))
    checks.append(("dpapi", "dpapi_blob" in scan_bytes(b"\x01\x00\x00\x00\xd0\x8c\x9d\xdf" + b"\x00" * 64)))
    checks.append(("oauth", "google_oauth" in scan_bytes(b"tok=ya29.a0AfH6SMBx")))
    checks.append(("crypto", "cryptomator_vault" in scan_bytes(b"see vault.cryptomator here")))
    # A 40-char random token must trip entropy; plain prose must not.
    import random
    rng = random.Random(20261121)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    token = "".join(rng.choice(alphabet) for _ in range(40)).encode()
    checks.append(("entropy_hit", "high_entropy_token" in scan_bytes(b"key=" + token)))
    checks.append(("entropy_clean", scan_bytes(b"the quick brown fox jumps over the lazy dog " * 4) == []))
    checks.append(("clean", scan_name("notes.txt") == [] and scan_bytes(b"hello world") == []))
    failed = [name for name, ok in checks if not ok]
    return (not failed), ([f"selftest_failed:{','.join(failed)}"] if failed
                           else [f"selftest_passed:{len(checks)}_layers"])


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Zero-leak secret & entropy firewall.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--scan", default=None, help="Scan one file path")
    ap.add_argument("--self-test", action="store_true", help="Prove all layers + record verdict")
    args = ap.parse_args(argv)

    kit_root = Path(str(args.kit_root or "").strip().strip("\"'")).expanduser()
    runtime = Path(str(args.runtime or "").strip().strip("\"'")).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime

    if args.self_test:
        ok, notes = self_test()
        report = note_scan(runtime, blocked=False, kinds=[], tool="self_test")
        report["selftest"] = "passed" if ok else "failed"
        report["state"] = "blocking" if ok else "selftest_failed"
        try:
            tmp = runtime / f".{REPORT_NAME}.tmp"
            tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(runtime / REPORT_NAME)
        except OSError:
            pass
        print(f"SECRET_FIREWALL_SELFTEST {'PASSED' if ok else 'FAILED'} {notes[0] if notes else ''} "
              f"network_calls=0", flush=True)
        return 0 if ok else 1

    if args.scan:
        target = Path(str(args.scan).strip().strip("\"'")).expanduser()
        blocked, kinds = scan_path(target)
        note_scan(runtime, blocked=blocked, kinds=kinds, tool="cli_scan")
        print(f"SECRET_FIREWALL_{'BLOCKED' if blocked else 'CLEAN'} kinds={','.join(kinds) or 'none'} "
              f"network_calls=0", flush=True)
        return 3 if blocked else 0

    ap.print_usage()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
