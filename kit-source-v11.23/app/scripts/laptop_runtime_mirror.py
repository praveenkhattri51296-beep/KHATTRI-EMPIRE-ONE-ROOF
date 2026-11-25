#!/usr/bin/env python3
"""Mirror the laptop runtime telemetry (heartbeat + ledger + nightly-status +
auto-updater-status + scheduler/integrity/thermal/backup/suite/stage1/e4d/
storage reports, plus any sidecar crash receipts) into a Google Drive Desktop folder.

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
sync root (registry `PerUserDbLocation` / `MountPoint` / `DriveFSRoot`, then
`%USERPROFILE%` / `%LOCALAPPDATA%`, then `G:\\My Drive`, `H:\\`, `I:\\`, ...),
and then locates the telemetry SUBFOLDER inside it: a folder named `runtime`
or `KHATTRI-BLIND-OUTPUT` that already holds `heartbeat.json` (the canonical
live folder `1uHhr6rudqBtoHv7LlWy46UWLcED37s1F`). Telemetry is NEVER dumped
into the My Drive root; if no target folder exists yet, `<sync root>/runtime`
is created instead.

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

# Folder NAMES (on the synced disk) that hold the live telemetry. The Drive
# folder above is named "runtime" today; the Owner also calls it
# KHATTRI-BLIND-OUTPUT, so both names are accepted. The mirror searches the
# sync root for a folder with one of these names that already contains
# heartbeat.json, instead of dumping telemetry into the My Drive root.
MIRROR_TARGET_NAMES = ("runtime", "KHATTRI-BLIND-OUTPUT")
MIRROR_TARGET_MAX_DEPTH = 5
CANONICAL_KIT_SYNC_FOLDER_NAME = "KHATTRI SUPREME V1"
LEGACY_KIT_SYNC_FOLDER_NAME = "00-KHATTRI-LAPTOP-24X7-CORE-V11"
KIT_SYNC_FOLDER_NAMES = (CANONICAL_KIT_SYNC_FOLDER_NAME, LEGACY_KIT_SYNC_FOLDER_NAME)
KIT_SYNC_FOLDER_NAME = CANONICAL_KIT_SYNC_FOLDER_NAME
# Canonical kit-root names accepted as telemetry parents. Legacy unversioned
# names remain aliases so an installed kit keeps mirroring until it updates.
CANONICAL_KIT_FOLDER_NAMES = (
    "KHATTRI-SUPREME-V1-Laptop-Kit", "KHATTRI SUPREME V1",
    "Khattri-Sovereign-Core-v11-Laptop-Kit",
)
CANONICAL_KIT_FOLDER_NAME = CANONICAL_KIT_FOLDER_NAMES[0]

MIRRORABLE = (
    "heartbeat.json",
    "khattri_v11_ledger.jsonl",
    "nightly-status.json",
    "auto-updater-status.json",
    "scheduler-status.json",
    "SYSTEM-MANIFEST.json",
    "core-supervisor-status.json",
    "integrity-guard.json",
    "thermal-guard.json",
    "backup-verify.json",
    "system-suite.json",
    "stage1-suite.json",
    "legal-uploader-hook.json",
    "e4d-probe.json",
    "storage-pool.json",
    # Kit v11.26: iPhone PWA live status + readiness — synced to
    # G:\My Drive\KHATTRI-BLIND-OUTPUT\ every cycle so the Owner sees it
    # on Drive and locally at 127.0.0.1:8090.
    "live-status.html",
    "live-readiness.json",
)

# Crash receipts: copied when present (a death must be visible from Drive),
# silently skipped when absent (no crash is the healthy state). An optional
# copy failure never fails the pass.
MIRRORABLE_OPTIONAL = (
    "legal-uploader-result.json",
    "auto-updater-crash.log",
    "nightly-status-crash.log",
    "runtime-mirror-crash.log",
    "core-supervisor-crash.log",
    "integrity-guard-crash.log",
    "thermal-guard-crash.log",
    "backup-verify-crash.log",
    "system-suite-crash.log",
    "health-doctor-crash.log",
    "keep-awake-crash.log",
    "scheduler-crash.log",
)

FORBIDDEN_NAMES = frozenset({
    "token.local.json", "token.json", "client_secret.json",
    "owner-priv.pem", "owner-pub.pem", "credentials.json",
    ".netrc", "id_rsa", "id_ed25519",
})
FORBIDDEN_SUFFIXES = (".pem", ".key", ".kdbx", ".pfx", ".p12")

STATUS_NAME = ".mirror-status.json"


def clean_path_arg(raw: object) -> str:
    """Tolerate the quoting artifacts Windows hands us (cmd backslash-quote artifact)."""
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def _diag_path(path: object) -> str:
    """JSON-encode a path for logs so quotes/spaces/backslashes stay unambiguous."""
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'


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
    if path.name not in MIRRORABLE and path.name not in MIRRORABLE_OPTIONAL:
        return "not_in_mirrorable_set"
    return None


def _mirror_file(source_dir: Path, dest_dir: Path, name: str,
                 notes: list[str]) -> str:
    """Copy one file when its content differs. Returns an outcome token.

    Outcomes: copied | unchanged | blocked | skipped | failed. Missing
    sources are handled by the caller (required counts absent, optional
    stays silent).
    """
    src = source_dir / name
    reason = _refuse_reason(src)
    if reason is not None:
        notes.append(f"MIRROR_SKIPPED name={name} reason={reason}")
        return "skipped"
    # L5 firewall: content + entropy gate before ANY byte leaves the laptop.
    fw_blocked, fw_kinds = _firewall_scan(src)
    _firewall_note(source_dir, blocked=fw_blocked, kinds=fw_kinds)
    if fw_blocked:
        notes.append(f"MIRROR_FIREWALL_BLOCKED name={name} kinds={','.join(fw_kinds) or 'none'}")
        return "blocked"
    dst = dest_dir / name
    try:
        if dst.is_file() and _sha256(dst) == _sha256(src):
            notes.append(f"MIRROR_UNCHANGED name={name} bytes={src.stat().st_size}")
            return "unchanged"
        tmp = dest_dir / f".{name}.mirror.tmp"
        shutil.copyfile(src, tmp)
        shutil.copystat(src, tmp)
        os.replace(tmp, dst)
        notes.append(
            f"MIRROR_COPIED name={name} bytes={src.stat().st_size} sha256={_sha256(dst)}"
        )
        return "copied"
    except OSError as exc:
        notes.append(f"MIRROR_COPY_FAILED name={name} err={type(exc).__name__}")
        return "failed"


def _firewall_scan(path: Path) -> tuple[bool, list[str]]:
    """Ask the L5 secret firewall (name+header+entropy). Kind codes only.

    Fails closed: if the firewall module itself is missing/unloadable, the
    file is refused with ``firewall_unavailable`` rather than copied blind.
    """
    try:
        import importlib.util

        fw_py = Path(__file__).resolve().parent / "secret_firewall.py"
        if fw_py.is_symlink() or not fw_py.is_file():
            return True, ["firewall_unavailable"]
        spec = importlib.util.spec_from_file_location("_mirror_firewall", fw_py)
        if spec is None or spec.loader is None:
            return True, ["firewall_unavailable"]
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.scan_path(path)
    except Exception:  # noqa: BLE001 - any firewall fault blocks the copy
        return True, ["firewall_unavailable"]


def _firewall_note(source_dir: Path, *, blocked: bool, kinds: list[str]) -> None:
    try:
        import importlib.util

        fw_py = Path(__file__).resolve().parent / "secret_firewall.py"
        spec = importlib.util.spec_from_file_location("_mirror_firewall_note", fw_py)
        if spec is None or spec.loader is None:
            return
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.note_scan(source_dir, blocked=blocked, kinds=kinds, tool="runtime_mirror")
    except Exception:  # noqa: BLE001 - accounting must never break the mirror
        pass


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


def _is_canonical_runtime(match: Path) -> bool:
    """Only the immediate kit parent (or runtime parent) makes a match canonical.

    The Drive sync folder itself is now named ``KHATTRI SUPREME V1``. Counting
    every ancestor with that name would mark every old kit subfolder as
    canonical and silently disable fail-closed ambiguity detection.
    """
    try:
        names = [part.name.casefold() for part in (match.parent, match.parent.parent)
                 if part.name]
    except OSError:
        return False
    return any(name in {candidate.casefold() for candidate in CANONICAL_KIT_FOLDER_NAMES}
               for name in names)


def _find_mirror_target(sync_root: Path) -> tuple[Path | None, str]:
    """Find one unambiguous, canonical telemetry directory under Drive sync.

    Search is bounded/offline and never follows symlinks. Prefer the stable,
    unversioned canonical kit folder identified by Drive metadata. A single
    noncanonical match remains a backward-compatible fallback; multiple
    matches without a canonical parent fail closed instead of choosing an
    arbitrary stale kit runtime.
    """
    matches: list[Path] = []
    frontier: list[tuple[Path, int]] = [(sync_root, 0)]
    seen: set[str] = set()
    while frontier:
        current, depth = frontier.pop()
        if depth > MIRROR_TARGET_MAX_DEPTH:
            continue
        try:
            key = str(current).casefold()
        except Exception:
            continue
        if key in seen:
            continue
        seen.add(key)
        try:
            if (current.name.casefold() in {n.casefold() for n in MIRROR_TARGET_NAMES}
                    and (current / "heartbeat.json").is_file()):
                matches.append(current)
            if depth == MIRROR_TARGET_MAX_DEPTH:
                continue
            for child in current.iterdir():
                try:
                    if child.is_dir() and not child.is_symlink() and not child.name.startswith("."):
                        frontier.append((child, depth + 1))
                except OSError:
                    continue
        except OSError:
            continue
    canonical = [match for match in matches if _is_canonical_runtime(match)]
    if len(canonical) == 1:
        return canonical[0], "canonical_kit_runtime"
    if len(canonical) > 1:
        return None, "ambiguous_canonical_runtime_targets"
    if len(matches) == 1:
        return matches[0], "single_runtime_target"
    if len(matches) > 1:
        return None, "ambiguous_runtime_targets"
    return None, "no_existing_runtime_target"


def detect_dest() -> tuple[Path | None, str]:
    """Return (path, reason), preferring canonical targets across all mounts.

    Drive Desktop can expose the same sync area through overlapping registry,
    profile, and drive-letter roots. Resolve each root before choosing so an
    early stale/versioned match cannot shadow a canonical runtime in a later
    candidate root. Multiple canonical targets or multiple fallback targets
    remain fail-closed. No files are created during detection.
    """
    roots: list[Path] = []
    for candidate in candidate_roots():
        try:
            if candidate.is_dir() and str(candidate).casefold() not in {
                    str(root).casefold() for root in roots}:
                roots.append(candidate)
        except OSError:
            continue
    if not roots:
        return None, "no_drive_sync_root_found"

    canonical: list[Path] = []
    matches: list[Path] = []
    for root in roots:
        target, reason = _find_mirror_target(root)
        if target is not None:
            if str(target).casefold() not in {str(item).casefold() for item in matches}:
                matches.append(target)
            if reason == "canonical_kit_runtime" and str(target).casefold() not in {
                    str(item).casefold() for item in canonical}:
                canonical.append(target)
    if len(canonical) == 1:
        return canonical[0], "detected_canonical_kit_runtime"
    if len(canonical) > 1:
        return None, "ambiguous_canonical_runtime_targets"
    if len(matches) == 1:
        return matches[0], "detected_single_runtime_target"
    if len(matches) > 1:
        return None, "ambiguous_runtime_targets"
    return roots[0] / "runtime", "detected_root_target_created"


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
        return 1, [f"MIRROR_REFUSED reason=source_dir_missing path={_diag_path(source_dir)}"]
    if not allow_any_dest and not _looks_like_drive_root(dest_dir):
        return 1, [
            f"MIRROR_REFUSED reason=dest_is_not_a_drive_sync_root path={_diag_path(dest_dir)}",
            "Pass --allow-any-dest only if you are certain that folder is synced.",
        ]

    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return 1, [f"MIRROR_REFUSED reason=dest_not_writable err={type(exc).__name__}"]

    copied = skipped = missing = failed = blocked = 0
    opt_copied = opt_failed = 0
    for name in MIRRORABLE:
        if not (source_dir / name).is_file():
            missing += 1
            notes.append(f"MIRROR_SOURCE_ABSENT name={name}")
            continue
        outcome = _mirror_file(source_dir, dest_dir, name, notes)
        if outcome == "copied":
            copied += 1
        elif outcome == "unchanged":
            skipped += 1
        elif outcome == "blocked":
            blocked += 1
        elif outcome == "failed":
            failed += 1
    for name in MIRRORABLE_OPTIONAL:
        if not (source_dir / name).is_file():
            continue
        outcome = _mirror_file(source_dir, dest_dir, name, notes)
        if outcome == "copied":
            opt_copied += 1
        elif outcome == "unchanged":
            skipped += 1
        elif outcome == "blocked":
            blocked += 1
        elif outcome == "failed":
            opt_failed += 1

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
        "firewall_blocked": blocked,
        "optional_copied": opt_copied,
        "optional_failed": opt_failed,
        "deleted": 0,
        "secrets_copied": 0,
        "network_calls": 0,
        "publish_authorized": False,
    })

    notes.append(
        f"MIRROR_SUMMARY schema={SCHEMA} copied={copied} unchanged={skipped} "
        f"absent={missing} failed={failed} blocked={blocked} "
        f"optional_copied={opt_copied} optional_failed={opt_failed} "
        f"deleted=0 secrets_copied=0 network_calls=0"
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
            print(f"MIRROR_CANDIDATE path={_diag_path(cand)} state={state}")
        if detected is None:
            print(f"MIRROR_DETECT_FAILED reason={reason}")
            print("  Point --dest-dir at your Drive folder, e.g. \"G:\\My Drive\\KHATTRI-LIVE\".")
            return 1
        print(f"MIRROR_DETECTED path={_diag_path(detected)} reason={reason}")
        print(f"  canonical Drive folder 1uHhr6rudqBtoHv7LlWy46UWLcED37s1F (runtime / KHATTRI-BLIND-OUTPUT)")
        print(f"  telemetry lands in this SUBFOLDER, never the My Drive root")
        return 0

    source_dir = Path(clean_path_arg(args.source_dir)).expanduser()
    if args.dest_dir is not None:
        dest_dir = Path(clean_path_arg(args.dest_dir)).expanduser()
        notes_prefix = []
    else:
        detected, reason = detect_dest()
        if detected is None:
            print(f"MIRROR_REFUSED reason={reason}", flush=True)
            print("  No Drive Desktop sync root was found. Run --detect-only, or pass "
                  "--dest-dir explicitly.", flush=True)
            return 1
        dest_dir = detected
        notes_prefix = [f"MIRROR_DEST_AUTO_DETECTED path={_diag_path(dest_dir)} reason={reason}"]

    if not args.watch or args.once:
        rc, notes = mirror_once(source_dir, dest_dir, allow_any_dest=args.allow_any_dest)
        for line in notes_prefix + notes:
            print(line, flush=True)
        return rc

    print(f"MIRROR_WATCH_ACTIVE schema={SCHEMA} interval={args.interval}s dest={_diag_path(dest_dir)}",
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




CRASH_LOG_NAME = "runtime-mirror-crash.log"
CRASH_SCHEMA = "KHATTRI_SIDECAR_CRASH_V1"


def _crash_runtime_dir(argv=None):
    """Best-effort runtime dir from --runtime (default: ./runtime)."""
    args = list(sys.argv[1:] if argv is None else argv)
    for i, arg in enumerate(args):
        if arg == "--runtime" and i + 1 < len(args):
            try:
                return Path(args[i + 1]).expanduser()
            except Exception:
                break
    return Path("runtime")


def _write_crash_log(crash_name, exc, argv=None):
    """One-line crash receipt. Never raises, never prints secrets."""
    try:
        args = [str(a) for a in (sys.argv[1:] if argv is None else argv)][-4:]
        payload = {
            "schema": CRASH_SCHEMA,
            "sidecar": crash_name,
            "utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "error_type": type(exc).__name__,
            "argv_tail": args,
        }
        runtime_dir = _crash_runtime_dir(argv)
        runtime_dir.mkdir(parents=True, exist_ok=True)
        tmp = runtime_dir / (crash_name + ".tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(runtime_dir / crash_name)
    except Exception:
        pass


def _guarded_main(argv=None, _main=None):
    """Run main(); any escaping death becomes a crash receipt, never silence."""
    target = _main if _main is not None else main
    try:
        return target() if argv is None else target(argv)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:  # noqa: BLE001 - death must leave a receipt
        print(f"MIRROR_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
