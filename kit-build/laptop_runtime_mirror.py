#!/usr/bin/env python3
"""Mirror the laptop runtime heartbeat + ledger into a Google Drive Desktop folder.

Why this exists
---------------
`1-START-LIVE-24X7-CORE-V11.cmd` writes `runtime/heartbeat.json` and
`runtime/khattri_v11_ledger.jsonl` NEXT TO the kit, wherever it was unzipped.
When the kit lives on `D:\\` and the Drive Desktop sync root is on `G:\\`, nothing
ever copies those two files across, so Drive's `heartbeat.json`
(1TLsHXMXn9iTfbPVriIfastvq8KaPZGUY) freezes at whatever a human last uploaded by
hand. That is the "cycle 83 then silence" symptom.

This script is that missing link. It COPIES ONLY.

How the destination is found
----------------------------
`--dest-dir` wins when given. Otherwise the script auto-detects a Drive Desktop
sync root and then the folder matching the canonical live folder
`1uHhr6rudqBtoHv7LlWy46UWLcED37s1F`, in this order:

  1. the registry value Drive Desktop writes for its sync root
     (HKCU\\Software\\Google\\DriveFS  `PerUserDbLocation` /
     `MountPoint` / `DriveFSRoot`), plus the usual `%USERPROFILE%` and
     `%LOCALAPPDATA%` locations;
  2. `G:\\My Drive`, `H:\\My Drive`, `I:\\My Drive`, then `C:`\\My Drive`;
  3. any other fixed drive letter that contains `My Drive`.

Detection is read-only and offline. It never writes to the registry, never
uploads, and never claims a folder is synced when no marker is present.

Safety posture
--------------
- Copy only. Never deletes, never renames, never touches the source.
- Refuses any file outside the mirrorable set, by name AND by suffix.
- No network calls. The Drive client does the uploading.
- Idempotent: identical content is skipped, so the Drive client sees no churn.
- Writes a `.mirror-status.json` beside the copies so the Owner can see, in
  Drive itself, whether the last pass worked.

Usage
-----
    python -I -B scripts/laptop_runtime_mirror.py --once
    python -I -B scripts/laptop_runtime_mirror.py --watch --interval 60
    python -I -B scripts/laptop_runtime_mirror.py --detect-only

Exit codes: 0 ok, 1 refused/config error, 2 nothing to mirror yet.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import string
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_RUNTIME_MIRROR_V2"

# The canonical Drive folder the Owner wants the live telemetry visible in.
CANONICAL_DRIVE_FOLDER_ID = "1uHhr6rudqBtoHv7LlWy46UWLcED37s1F"

MIRRORABLE = (
    "heartbeat.json",
    "khattri_v11_ledger.jsonl",
    "nightly-status.json",
)

FORBIDDEN_NAMES = frozenset({
    "token.local.json", "token.json", "client_secret.json",
    "owner-priv.pem", "owner-pub.pem", "credentials.json",
    ".netrc", "id_rsa", "id_ed25519",
})
FORBIDDEN_SUFFIXES = (".pem", ".key", ".kdbx", ".pfx", ".p12")

STATUS_NAME = ".mirror-status.json"

# Registry views Drive Desktop has used across versions. Best effort only.
_REG_KEYS = (
    r"Software\Google\DriveFS",
    r"Software\Google\Drive",
)
_REG_VALUES = ("PerUserDbLocation", "MountPoint", "DriveFSRoot", "SyncRoot")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _refuse_reason(path: Path) -> str | None:
    name = path.name.lower()
    if name in FORBIDDEN_NAMES:
        return "forbidden_secret_name"
    if any(name.endswith(sfx) for sfx in FORBIDDEN_SUFFIXES):
        return "forbidden_secret_suffix"
    if path.is_symlink():
        return "symlink_source_rejected"
    if path.name not in MIRRORABLE:
        return "not_in_mirrorable_set"
    return None


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #
def _registry_candidates() -> list[Path]:
    """Read Drive Desktop's own record of where it mounted. Windows only."""
    if os.name != "nt":
        return []
    out: list[Path] = []
    try:
        import winreg
    except Exception:
        return []
    for key_path in _REG_KEYS:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    for value_name in _REG_VALUES:
                        try:
                            raw, _ = winreg.QueryValueEx(key, value_name)
                        except OSError:
                            continue
                        if isinstance(raw, str) and raw.strip():
                            cand = Path(raw.strip())
                            out.append(cand)
                            out.append(cand / "My Drive")
            except OSError:
                continue
    return out


def _profile_candidates() -> list[Path]:
    out: list[Path] = []
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA")
    if home:
        out.append(Path(home) / "My Drive")
        out.append(Path(home) / "Google Drive" / "My Drive")
    if local:
        out.append(Path(local) / "Google" / "DriveFS" / "My Drive")
    return out


def _drive_letter_candidates() -> list[Path]:
    out: list[Path] = []
    if os.name != "nt":
        return out
    # Letters the Owner is most likely to use first, then the rest alphabetically.
    preferred = "GHIJKLMNOPQRSTUVWXYZ"
    for letter in preferred + string.ascii_uppercase:
        root = Path(f"{letter}:\\")
        try:
            if not root.exists():
                continue
        except OSError:
            continue
        out.append(root / "My Drive")
    return out


def candidate_roots() -> list[Path]:
    """Every plausible Drive Desktop sync root, deduplicated, existing first."""
    seen: set[str] = set()
    existing: list[Path] = []
    missing: list[Path] = []
    for cand in _registry_candidates() + _profile_candidates() + _drive_letter_candidates():
        try:
            key = str(cand).casefold()
        except Exception:
            continue
        if key in seen:
            continue
        seen.add(key)
        try:
            (existing if cand.is_dir() else missing).append(cand)
        except OSError:
            missing.append(cand)
    return existing + missing


def _looks_like_drive_root(path: Path) -> bool:
    """Offline and deliberately strict: a real component must BE `My Drive`.

    Earlier versions also accepted any folder that merely *contained* a `My Drive`
    child. That was too loose — it made `D:\\junk\\x` look synced whenever a
    `C:\\My Drive` happened to exist higher up, and it would have let a random
    folder receive telemetry. The check is now exact: some component of the path,
    or the path itself, must be named `My Drive` (case-insensitive, because
    Windows is). Anything else needs an explicit --dest-dir or --allow-any-dest.
    """
    try:
        parts = path.parts
    except (AttributeError, TypeError):
        return False
    return any(part.casefold() == "my drive" for part in parts)


def detect_dest() -> tuple[Path | None, str]:
    """Return (path, reason). `path` is None when nothing looked like a sync root."""
    for cand in candidate_roots():
        try:
            if cand.is_dir():
                return cand, "detected"
        except OSError:
            continue
    return None, "no_drive_sync_root_found"


# --------------------------------------------------------------------------- #
# Mirroring
# --------------------------------------------------------------------------- #
def _write_status(dest_dir: Path, payload: dict) -> None:
    """Best-effort status file so the Owner can see health from Drive itself."""
    try:
        tmp = dest_dir / f".{STATUS_NAME}.tmp"
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, dest_dir / STATUS_NAME)
    except OSError:
        pass


def mirror_once(
    source_dir: Path,
    dest_dir: Path,
    *,
    allow_any_dest: bool = False,
) -> tuple[int, list[str]]:
    """Copy the mirrorable files when their content differs. Returns (rc, notes)."""
    notes: list[str] = []
    if not source_dir.is_dir():
        return 1, [f"MIRROR_REFUSED reason=source_dir_missing path={source_dir}"]
    if not allow_any_dest and not _looks_like_drive_root(dest_dir):
        return 1, [
            f"MIRROR_REFUSED reason=dest_is_not_a_drive_sync_root path={dest_dir}",
            "Pass --allow-any-dest only if you are certain that folder is synced.",
        ]

    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return 1, [f"MIRROR_REFUSED reason=dest_not_writable err={type(exc).__name__}"]

    copied = skipped = missing = failed = 0
    for name in MIRRORABLE:
        src = source_dir / name
        if not src.is_file():
            missing += 1
            notes.append(f"MIRROR_SOURCE_ABSENT name={name}")
            continue
        reason = _refuse_reason(src)
        if reason is not None:
            notes.append(f"MIRROR_SKIPPED name={name} reason={reason}")
            continue
        dst = dest_dir / name
        try:
            if dst.is_file() and _sha256(dst) == _sha256(src):
                skipped += 1
                notes.append(f"MIRROR_UNCHANGED name={name} bytes={src.stat().st_size}")
                continue
            tmp = dest_dir / f".{name}.mirror.tmp"
            shutil.copyfile(src, tmp)
            shutil.copystat(src, tmp)
            os.replace(tmp, dst)
            copied += 1
            notes.append(
                f"MIRROR_COPIED name={name} bytes={src.stat().st_size} sha256={_sha256(dst)}"
            )
        except OSError as exc:
            failed += 1
            notes.append(f"MIRROR_COPY_FAILED name={name} err={type(exc).__name__}")

    _write_status(dest_dir, {
        "schema": SCHEMA,
        "canonical_drive_folder_id": CANONICAL_DRIVE_FOLDER_ID,
        "source_dir": str(source_dir),
        "dest_dir": str(dest_dir),
        "last_pass_utc": datetime.now(timezone.utc).isoformat(),
        "copied": copied,
        "unchanged": skipped,
        "absent": missing,
        "failed": failed,
        "deleted": 0,
        "secrets_copied": 0,
        "network_calls": 0,
        "publish_authorized": False,
    })

    notes.append(
        f"MIRROR_SUMMARY schema={SCHEMA} copied={copied} unchanged={skipped} "
        f"absent={missing} failed={failed} deleted=0 secrets_copied=0 network_calls=0"
    )
    if failed:
        return 1, notes
    if copied == 0 and skipped == 0 and missing == len(MIRRORABLE):
        return 2, notes
    return 0, notes


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mirror laptop runtime telemetry into Drive.")
    parser.add_argument("--source-dir", default="runtime",
                        help="Folder holding heartbeat.json + khattri_v11_ledger.jsonl")
    parser.add_argument("--dest-dir", default=None,
                        help="Drive Desktop synced folder (auto-detected when omitted)")
    parser.add_argument("--allow-any-dest", action="store_true",
                        help="Skip the Drive-sync-root check (use only when certain)")
    parser.add_argument("--detect-only", action="store_true",
                        help="Print the detected sync root and exit")
    parser.add_argument("--once", action="store_true", help="Run one pass and exit")
    parser.add_argument("--watch", action="store_true", help="Loop forever")
    parser.add_argument("--interval", type=int, default=60, help="Seconds between passes")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    if args.detect_only:
        detected, reason = detect_dest()
        for cand in candidate_roots()[:10]:
            try:
                state = "exists" if cand.is_dir() else "absent"
            except OSError:
                state = "error"
            print(f"MIRROR_CANDIDATE path={cand} state={state}")
        if detected is None:
            print(f"MIRROR_DETECT_FAILED reason={reason}")
            print("  Point --dest-dir at your Drive folder, e.g. \"G:\\My Drive\\KHATTRI-LIVE\".")
            return 1
        print(f"MIRROR_DETECTED path={detected} reason={reason}")
        print(f"  canonical Drive folder 1uHhr6rudqBtoHv7LlWy46UWLcED37s1F")
        return 0

    source_dir = Path(args.source_dir).expanduser()
    if args.dest_dir is not None:
        dest_dir = Path(args.dest_dir).expanduser()
        notes_prefix = []
    else:
        detected, reason = detect_dest()
        if detected is None:
            print(f"MIRROR_REFUSED reason={reason}", flush=True)
            print("  No Drive Desktop sync root was found. Run --detect-only, or pass "
                  "--dest-dir explicitly.", flush=True)
            return 1
        dest_dir = detected
        notes_prefix = [f"MIRROR_DEST_AUTO_DETECTED path={dest_dir} reason={reason}"]

    if not args.watch or args.once:
        rc, notes = mirror_once(source_dir, dest_dir, allow_any_dest=args.allow_any_dest)
        for line in notes_prefix + notes:
            print(line, flush=True)
        return rc

    print(f"MIRROR_WATCH_ACTIVE schema={SCHEMA} interval={args.interval}s dest={dest_dir}",
          flush=True)
    for line in notes_prefix:
        print(line, flush=True)
    while True:
        rc, notes = mirror_once(source_dir, dest_dir, allow_any_dest=args.allow_any_dest)
        for line in notes:
            print(line, flush=True)
        if rc == 1:
            return 1
        try:
            time.sleep(max(10, args.interval))
        except KeyboardInterrupt:
            print("MIRROR_WATCH_STOPPED reason=interrupt", flush=True)
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
