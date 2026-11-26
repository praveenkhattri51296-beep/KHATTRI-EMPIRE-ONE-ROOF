#!/usr/bin/env python3
"""V1 status link and bounded local prep entry for the existing kit.

The CLI writes one derived SYSTEM-MANIFEST.json in KHATTRI SUPREME V1's
03-RUNTIME-PROOF folder. It never falls back to an old kit or copies local
logs, test results, credentials, archives, or the Owner-rules document.
Local source reports stay in place. The old detailed mirror helpers remain
for historical compatibility tests; the launcher does not use them.

--detect-only is a read-only preview. --bind-dest records the reviewed
local folder, optionally with independently reviewed release pins. --watch
rechecks only that folder, the local reports, and the fixed installed files
when pinned. On Windows it tags a matching proof with the mirror process's
run ID. --capture-windows-receipt reads that exact local artifact without
starting a watcher. --review-proof checks a downloaded receipt without writing.
--one-tap-status checks the binding and task without writes. --one-tap-resume
uses the same reviewed native route, fresh runtime evidence and live local
Job checks to run only existing staged topic and idea prep. It cannot start
the legacy updater, install/start tasks or publish. The trading row quotes freshness of
the existing redacted paper-status export, never a broker or trading path.
Nothing here repairs or activates a release, authorizes remote access, or
attests device identity. Handoff and provider readback are separate checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import string
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from uuid import uuid4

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
    ambiguous = False
    for root in roots:
        target, reason = _find_mirror_target(root)
        if reason == "ambiguous_canonical_runtime_targets":
            return None, reason
        if reason == "ambiguous_runtime_targets":
            ambiguous = True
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
    if ambiguous or len(matches) > 1:
        return None, "ambiguous_runtime_targets"
    if len(matches) == 1:
        return matches[0], "detected_single_runtime_target"
    return None, "no_existing_runtime_target"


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
        if not _plain(dest_dir, stat.S_ISDIR):
            return 1, ["MIRROR_REFUSED reason=dest_not_an_existing_directory"]
    except OSError:
        return 1, ["MIRROR_REFUSED reason=dest_not_an_existing_directory"]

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


BRIDGE_PROOF_DIR = "03-RUNTIME-PROOF"
BRIDGE_PROOF_FILE = "SYSTEM-MANIFEST.json"
BRIDGE_PROOF_SCHEMA = "KHATTRI_V1_RUNTIME_STATUS_V1"
BRIDGE_WATCH_SCHEMA = "KHATTRI_V1_BRIDGE_WATCH_V1"
BRIDGE_UPDATE_DIR = "01-CORE-KIT"
BRIDGE_BINDING = ".v1-bridge-binding.json"
BRIDGE_BINDING_SCHEMA = "KHATTRI_V1_LOCAL_FOLDER_BINDING_V1"
BRIDGE_LOCK = ".v1-bridge.lock"
BRIDGE_REPORT_LIMIT = 256 * 1024
BRIDGE_SIGNAL_MAX_AGE = {"worker": 180, "scheduler": 120, "updater": 300}
BRIDGE_READBACK_MAX_AGE = 90
_PROOF_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
BRIDGE_PINNED_STATE = "pinned_local_reports_match"
BRIDGE_READBACK_SCOPE = "fixed_kit_files"
WINDOWS_RECEIPT_SCHEMA = "KHATTRI_V1_WINDOWS_OBSERVER_RECEIPT_V1"
WINDOWS_RUN_FIELD = "windows_observer_run_id"


def _native_windows() -> bool:
    return os.name == "nt" and sys.platform == "win32"


def _valid_windows_run_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"win-[0-9a-f]{32}", value) is not None


@lru_cache(maxsize=1)
def _windows_observer_run_id() -> str:
    # Correlates this watcher process's reports, not a device credential.
    return "win-" + uuid4().hex


def _plain_stat(info, kind) -> bool:
    # Junctions and symlinks are not Drive Desktop folders. Other reparse
    # tags may be used by the sync client for its regular files.
    return kind(info.st_mode) and getattr(info, "st_reparse_tag", None) not in (
        getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1),
        getattr(stat, "IO_REPARSE_TAG_SYMLINK", -1),
    )


def _plain(path: Path, kind) -> bool:
    return _plain_stat(path.lstat(), kind)


def _folder_identity(folder: Path) -> list[int] | None:
    info = folder.lstat()
    if _plain_stat(info, stat.S_ISDIR) and info.st_ino > 0:
        return [info.st_dev, info.st_ino]
    return None


def detect_bridge_dest() -> tuple[Path | None, str]:
    """Select one existing canonical home, without traversing other folders."""
    homes: set[Path] = set()
    for root in candidate_roots():
        if root.name.casefold() != "my drive" or not root.is_absolute() or _one_tap_protected_route(root):
            continue
        home = root / CANONICAL_KIT_SYNC_FOLDER_NAME
        try:
            if (not _plain(home, stat.S_ISDIR) or not _plain(root, stat.S_ISDIR)
                    or home.resolve(strict=True) != home):
                return None, "linked_or_invalid_v1_home"
            homes.add(home)
        except FileNotFoundError:
            continue
        except (OSError, RuntimeError):
            return None, "v1_home_unreadable"
    if len(homes) != 1:
        return None, "multiple_v1_homes" if homes else "v1_home_missing"
    target = next(iter(homes)) / BRIDGE_PROOF_DIR
    try:
        if _plain(target, stat.S_ISDIR):
            return target, "v1_proof_folder"
    except FileNotFoundError:
        return None, "v1_proof_folder_missing"
    except OSError:
        return None, "v1_proof_folder_unreadable"
    return None, "linked_or_invalid_v1_proof_folder"


def _unique_report_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate report field")
    return result


def _read_bridge_bytes(path: Path) -> bytes:
    try:
        if _plain(path, stat.S_ISREG):
            with path.open("rb") as stream:
                raw = stream.read(BRIDGE_REPORT_LIMIT + 1)
            if len(raw) <= BRIDGE_REPORT_LIMIT:
                return raw
    except (OSError, ValueError):
        pass
    return b""


def _decode_bridge_report(raw: bytes) -> dict:
    if raw:
        try:
            doc = json.loads(raw, object_pairs_hook=_unique_report_object)
            if isinstance(doc, dict):
                return doc
        except (ValueError, RecursionError):
            pass
    return {}


def _read_bridge_report(path: Path) -> dict:
    return _decode_bridge_report(_read_bridge_bytes(path))


def _version(raw: object) -> str | None:
    if isinstance(raw, str) and re.fullmatch(r"11\.[0-9]{1,4}\.[0-9]{1,4}", raw):
        return raw
    return None


def _read_utc(raw: object) -> datetime | None:
    # Do not normalize unknown offsets (-00:00) or malformed offset minutes.
    if not isinstance(raw, str) or not _PROOF_TIMESTAMP.fullmatch(raw) or raw.endswith("-00:00"):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _bridge_utc(now: datetime | None) -> datetime:
    # Explicit instants are for deterministic local checks. The CLI uses UTC
    # from the actual observer clock, not a state file or build timestamp.
    return datetime.now(timezone.utc) if now is None else now


def _sample(raw: object, now: datetime, max_age_seconds: int) -> dict:
    when = _read_utc(raw)
    if when is not None and when <= now:
        try:
            expiry = when + timedelta(seconds=max_age_seconds)
            return {"at_utc": when.isoformat(), "fresh_through_utc": expiry.isoformat(),
                    "state": "current" if now <= expiry else "stale"}
        except OverflowError:
            pass
    return {"at_utc": None, "fresh_through_utc": None, "state": "unknown"}


def _release_pin(version: object, digest: object, commit: object) -> dict | None:
    if (isinstance(version, str) and re.fullmatch(r"11\.(?:0|[1-9][0-9]{0,3})\.0", version)
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
            and isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit)):
        return {"version": version, "release_sha256": digest, "main_commit": commit}
    return None


def _update_route(updater: dict, v1_home: Path) -> str:
    """Report route drift without exporting the absolute path or applying a kit."""
    configured = updater.get("sync_dir")
    if not isinstance(configured, str) or not configured or len(configured) > 1024:
        return "unreported"
    update_dir = v1_home / BRIDGE_UPDATE_DIR
    if Path(configured) == v1_home:
        return "whole_v1_home_not_core_feed"
    if Path(configured) != update_dir:
        return "not_v1_core_kit"
    try:
        if not _plain(update_dir, stat.S_ISDIR):
            return "update_folder_unavailable"
    except OSError:
        return "update_folder_unavailable"
    return "reported_v1_core_kit" if updater.get("mode") == "watch" else "not_watching"


@lru_cache(maxsize=1)
def _load_kit_checker():
    # The launcher uses python -I. Load only the exact local sibling, never
    # code from the sync folder or from the updater's reported path. The
    # existing supervisor can start us by the canonical Windows junction.
    script = Path(__file__).absolute()
    root = _physical_kit_root(script.parents[2])
    if root is None:
        raise ImportError("invalid kit checker root")
    path = root / "app" / "scripts" / "kit_version.py"
    if not all(_plain_local_info(p.lstat(), stat.S_ISDIR) for p in reversed(path.parents)):
        raise ImportError("invalid kit checker route")
    raw = _read_plain_local_bytes(path)
    if not raw:
        raise ImportError("kit checker unavailable")
    module = ModuleType("_v1_kit_checker")
    module.__file__ = str(path)
    exec(compile(raw, str(path), "exec"), module.__dict__)
    return module


def _load_layout_audit():
    audit = getattr(_load_kit_checker(), "audit_v1_home_layout", None)
    if not callable(audit):
        raise ImportError("layout checker missing")
    return audit


def _audit_update_layout(home: Path, *, version: str | None = None) -> str | None:
    # Cache the code, not the audit result. Every pass rechecks the same home.
    try:
        return _load_layout_audit()(home, version=version)
    except (OSError, ImportError, RuntimeError, SyntaxError):
        return "layout_checker_unavailable"


def _readback_matches(runtime: Path, home: Path, pin: dict) -> bool:
    try:
        verify = getattr(_load_kit_checker(), "verify_installed_v1_home", None)
        if callable(verify):
            rc, _ = verify(runtime.parent, home, version=pin["version"],
                           zip_sha256=pin["release_sha256"], expected_main_commit=pin["main_commit"])
            return rc == 0
    except (OSError, ImportError, RuntimeError, SyntaxError):
        pass
    return False


def _add_pinned_readback(payload: dict, runtime: Path, home: Path, now: datetime,
                         pin: object, updater: dict) -> None:
    if pin is None:
        return  # Existing unpinned bindings still report only what they know.
    readback = {"state": "not_checked", "scope": BRIDGE_READBACK_SCOPE}
    payload["installed_readback"] = readback
    if payload["state"] != "matching_local_reports":
        return
    if updater.get("decision") != "up_to_date":
        payload["state"] = "updater_attention"
        return
    validated = (_release_pin(pin.get("version"), pin.get("release_sha256"), pin.get("main_commit"))
                 if isinstance(pin, dict) else None)
    if (validated is None or pin != validated
            or payload["kit_version"] != validated["version"]
            or payload["build_commit"] != validated["main_commit"]
            or not _readback_matches(runtime, home, validated)):
        readback["state"] = "unconfirmed"
        payload["state"] = "installed_readback_unconfirmed"
        return
    # A sync conflict may land while hashing. Recheck the exact pinned names
    # before reporting a match; this is not an atomic provider transaction.
    issue = _audit_update_layout(home, version=validated["version"])
    if issue is not None:
        payload.update(state="update_layout_unconfirmed", update_layout_audit=issue)
        return
    readback.update(state="match", checked_utc=now.isoformat(), release_sha256=validated["release_sha256"])
    payload.update(state=BRIDGE_PINNED_STATE, release_bytes_verified=True)


def _bridge_snapshot(runtime: Path, now: datetime | None, *, v1_home: Path, pin: object = None) -> dict:
    # Explicit fields only; do not forward notes, logs, paths, PIDs, payloads,
    # or even raw copies of the status files. A fresh write is not live proof.
    manifest = _read_bridge_report(runtime.parent / "VERSION.json")
    installed = _version(manifest.get("version"))
    commit = manifest.get("main_commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}", commit):
        commit = None
    clean_build = (manifest.get("schema") == "KHATTRI_KIT_VERSION_MANIFEST_V1"
                   and manifest.get("tree_dirty") is False
                   and manifest.get("publish_authorized") is False and commit is not None)
    worker = _read_bridge_report(runtime / "heartbeat.json")
    if worker.get("schema_version") != 11:
        worker = {}
    reports = {}
    for name, schema in (
        ("scheduler-status", "KHATTRI_SCHEDULER_STATUS_V1"),
        ("auto-updater-status", "KHATTRI_AUTO_UPDATER_STATUS_V1"),
        ("stage1-suite", "KHATTRI_STAGE1_SUITE_V1"),
    ):
        doc = _read_bridge_report(runtime / f"{name}.json")
        reports[name] = doc if doc.get("schema") == schema else {}
    scheduler, updater, checks = reports.values()
    route = _update_route(updater, v1_home)
    layout_checked = route == "reported_v1_core_kit"
    layout_issue = _audit_update_layout(v1_home) if layout_checked else None
    layout = layout_issue or ("single_core_trio_names_only" if layout_checked else "not_checked")
    # A writer may legitimately finish a report while this pass reads its
    # inputs. Sample UTC afterwards, before starting the byte comparison.
    # Keep an explicit fixture clock, if supplied, for the later paper quote.
    quote_clock = now
    now = _bridge_utc(now)
    epoch = worker.get("sidecar_epoch")
    worker_version = _version(epoch.get("version")) if isinstance(epoch, dict) else None
    signals = {
        "worker": {**_sample(worker.get("updated_at_utc"), now, BRIDGE_SIGNAL_MAX_AGE["worker"]),
                   "version": worker_version, "ok": worker.get("ok") is True},
        "scheduler": {**_sample(scheduler.get("tick_utc"), now, BRIDGE_SIGNAL_MAX_AGE["scheduler"]),
                      "version": _version(scheduler.get("kit_version"))},
        "updater": {**_sample(updater.get("updated_utc"), now, BRIDGE_SIGNAL_MAX_AGE["updater"]),
                    "version": _version(updater.get("current_version"))},
    }
    observed = {signal["version"] for signal in signals.values() if signal["version"]}
    if len(observed | ({installed} if installed else set())) > 1:
        state = "version_mismatch"
    elif not (clean_build and installed and signals["worker"]["ok"] and all(
            s["state"] == "current" and s["version"] == installed for s in signals.values())):
        state = "waiting_for_matching_reports"
    elif not layout_checked:
        state = "update_route_unconfirmed"
    elif layout_issue is not None:
        state = "update_layout_unconfirmed"
    else:
        state = "matching_local_reports"
    test_sample = _sample(checks.get("generated_utc"), now, 7200)
    result = checks.get("state")
    test_sample["result"] = result if result in ("ok", "partial", "pending", "blocked", "error") else "unknown"
    payload = {
        "schema": BRIDGE_PROOF_SCHEMA, "name": "KHATTRI SUPREME V1", "state": state,
        "kit_version": installed, "build_commit": commit, "clean_build_reported": clean_build,
        "update_route": route, "update_layout_audit": layout, "release_bytes_verified": False,
        "signals": signals, "local_stage1_summary": test_sample,
        "remote_device_access": False, "provider_delivery_verified": False,
        "publish_authorized": False, "uploads_performed": 0,
    }
    if (state == "matching_local_reports" and pin is not None and _native_windows()
            and any(doc.get("publish_authorized") is not False for doc in (worker, scheduler, updater))):
        payload["state"] = "publisher_boundary_unconfirmed"
    _add_pinned_readback(payload, runtime, v1_home, now, pin, updater)
    if _native_windows() and payload["state"] == BRIDGE_PINNED_STATE:
        payload["trading_observation"] = _trading_observation(runtime, quote_clock)
        prep = _prep_counts(checks.get("modules")) if test_sample["state"] == "current" else {}
        if prep:
            test_sample["content_prep"] = prep
    return payload


def _recheck_handoff_times(payload: dict, now: datetime) -> None:
    """Only downgrade: slow reads or a wall-clock step cannot renew a sample."""
    signals = payload["signals"]
    for name, max_age in BRIDGE_SIGNAL_MAX_AGE.items():
        signal = signals[name]
        if signal["state"] == "current":
            signal.update(_sample(signal["at_utc"], now, max_age))
    stage1 = payload["local_stage1_summary"]
    if stage1["state"] == "current":
        stage1.update(_sample(stage1["at_utc"], now, 7200))
    if stage1["state"] != "current":
        stage1.pop("content_prep", None)
    trade = payload.get("trading_observation", {})
    if trade.get("state") == "fresh_paper_report_only":
        expiry, source = (_read_utc(trade.get(key)) for key in ("fresh_through_utc", "reported_utc"))
        if expiry is None or source is None or not source <= now <= expiry:
            trade["state"] = "paper_report_not_current"
    state = payload["state"]
    if state not in ("matching_local_reports", BRIDGE_PINNED_STATE):
        return
    pinned = state == BRIDGE_PINNED_STATE
    if pinned:
        checked = _read_utc(payload["installed_readback"]["checked_utc"])
        if checked is None or not 0 <= (now - checked).total_seconds() <= BRIDGE_READBACK_MAX_AGE:
            state = "installed_readback_time_unconfirmed"
    if state == payload["state"] and any(s["state"] != "current" for s in signals.values()):
        state = "waiting_for_matching_reports"
    if state != payload["state"]:
        payload["state"] = state
        if pinned:
            payload["release_bytes_verified"] = False
            payload["installed_readback"] = {"state": "unconfirmed", "scope": BRIDGE_READBACK_SCOPE}


def _review_pinned_report(doc: dict, pin: dict, received: datetime | None,
                          now: datetime | None = None, *, expected_windows_run_id: str | None = None) -> tuple[int, str]:
    if (doc.get("schema") != BRIDGE_PROOF_SCHEMA or doc.get("name") != CANONICAL_KIT_SYNC_FOLDER_NAME
            or _writer_id(doc) is None):
        return 1, "receipt_schema_invalid"
    run_id = doc.get(WINDOWS_RUN_FIELD)
    if WINDOWS_RUN_FIELD in doc and not _valid_windows_run_id(run_id):
        return 1, "windows_observer_run_id_invalid"
    if expected_windows_run_id is not None and run_id != expected_windows_run_id:
        return 1, "windows_observer_run_id_mismatch" if run_id is not None else "windows_observer_run_id_missing"
    if (doc.get("state") != BRIDGE_PINNED_STATE or doc.get("release_bytes_verified") is not True
            or doc.get("clean_build_reported") is not True
            or doc.get("update_route") != "reported_v1_core_kit"
            or doc.get("update_layout_audit") != "single_core_trio_names_only"):
        return 1, "pinned_readback_missing"
    if (any(doc.get(key) is not False for key in (
            "publish_authorized", "remote_device_access", "provider_delivery_verified"))
            or type(doc.get("uploads_performed")) is not int or doc["uploads_performed"] != 0):
        return 1, "receipt_boundary_mismatch"
    readback = doc.get("installed_readback")
    if (not isinstance(readback, dict) or readback.get("state") != "match"
            or readback.get("scope") != BRIDGE_READBACK_SCOPE
            or doc.get("kit_version") != pin["version"] or doc.get("build_commit") != pin["main_commit"]
            or readback.get("release_sha256") != pin["release_sha256"]):
        return 1, "release_pin_mismatch"
    # Use the time after reading and hashing; starting a review before its
    # expiry is not enough. Do not make a provider timestamp the clock.
    now = _bridge_utc(now)
    if received is not None and received > now:
        return 1, "provider_time_ahead"
    checked = _read_utc(readback.get("checked_utc"))
    if checked is None:
        return 1, "readback_time_invalid"
    if checked > now:
        return 1, "readback_time_ahead"
    if received is not None and received < checked:
        return 1, "provider_time_precedes_readback"
    if (now - checked).total_seconds() > BRIDGE_READBACK_MAX_AGE:
        return 1, "receipt_not_fresh"
    signals = doc.get("signals")
    if not isinstance(signals, dict) or signals.keys() != BRIDGE_SIGNAL_MAX_AGE.keys():
        return 1, "runtime_signals_not_current"
    for name, max_age in BRIDGE_SIGNAL_MAX_AGE.items():
        signal = signals[name]
        if not isinstance(signal, dict) or signal.get("version") != pin["version"]:
            return 1, "runtime_signals_not_current"
        sampled = _sample(signal.get("at_utc"), now, max_age)
        at = _read_utc(sampled["at_utc"])
        if (at is None or at > checked or sampled["state"] != "current"
                or any(sampled[k] != signal.get(k) for k in sampled)
                or (name == "worker" and signal.get("ok") is not True)):
            return 1, "runtime_signals_not_current"
    return 0, "fresh_pinned_report"


def _review_bridge_proof(path: Path, pin: dict, receipt_sha256: str | None,
                         provider_modified_utc: str, now: datetime | None = None, *,
                         receipt_dropbox_content_hash: str | None = None,
                         expected_windows_run_id: str | None = None,
                         expected_local_receipt_sha256: str | None = None) -> tuple[int, str]:
    """Check provider bytes without conflating Drive SHA-256 and Dropbox content_hash."""
    received = _read_utc(provider_modified_utc)
    dropbox = receipt_dropbox_content_hash is not None
    expected = receipt_dropbox_content_hash if dropbox else receipt_sha256
    if (path.name != BRIDGE_PROOF_FILE or received is None or (dropbox and receipt_sha256 is not None)
            or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
            or (expected_windows_run_id is not None and not _valid_windows_run_id(expected_windows_run_id))
            or (expected_local_receipt_sha256 is not None
                and (expected_windows_run_id is None or not re.fullmatch(r"[0-9a-f]{64}", expected_local_receipt_sha256)))):
        return 1, "receipt_input_invalid"
    raw = _read_bridge_bytes(path)
    if not raw:
        return 1, "receipt_unavailable"
    digest = hashlib.sha256(raw)
    # A nonempty proof is bounded to 256 KiB, one Dropbox 4 MiB block.
    provider_hash = hashlib.sha256(digest.digest()).hexdigest() if dropbox else digest.hexdigest()
    if provider_hash != expected:
        return 1, "receipt_hash_mismatch"
    if expected_local_receipt_sha256 is not None and digest.hexdigest() != expected_local_receipt_sha256:
        return 1, "local_capture_hash_mismatch"
    return _review_pinned_report(_decode_bridge_report(raw), pin, received, now,
                                 expected_windows_run_id=expected_windows_run_id)


def _replace_bridge_report(folder: Path, name: str, payload: dict) -> None:
    if not _plain(folder, stat.S_ISDIR):
        raise OSError("unsafe destination folder")
    target = folder / name
    try:
        if not _plain(target, stat.S_ISREG):
            raise OSError("unsafe destination file")
    except FileNotFoundError:
        pass
    fd, scratch = tempfile.mkstemp(prefix=".v1-bridge-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(scratch, target)
    finally:
        Path(scratch).unlink(missing_ok=True)


def _matches_binding(binding: dict, dest: Path) -> bool:
    raw_path = binding.get("proof_dir")
    identity = _folder_identity(dest)
    return (binding.get("schema") == BRIDGE_BINDING_SCHEMA
            and isinstance(raw_path, str) and Path(raw_path) == dest
            and identity is not None and binding.get("directory_id") == identity)


def _bind_bridge_dest(runtime: Path, requested: Path, pin: dict | None = None) -> tuple[int, str]:
    """Pin the reviewed folder and optionally the installed release, local-only."""
    if _bridge_halted(runtime):
        return 2, "paused"
    dest, reason = detect_bridge_dest()
    if dest is None:
        return 2, reason
    if requested != dest:
        return 1, "destination_not_canonical"
    identity = _folder_identity(dest)
    if identity is None:
        return 2, "destination_identity_unavailable"
    path = runtime / BRIDGE_BINDING
    try:
        path.lstat()
    except FileNotFoundError:
        binding = {"schema": BRIDGE_BINDING_SCHEMA, "proof_dir": str(dest),
                   "directory_id": identity, "writer_id": uuid4().hex}
        state = "destination_bound"
    else:
        binding = _read_bridge_report(path)
        if not _writer_id(binding) or not _matches_binding(binding, dest):
            return 1, "binding_change_requires_review"
        if pin is None or pin == binding.get("release_pin"):
            return 0, "destination_already_bound"
        state = "release_pin_updated"
    if pin is not None:
        if not _readback_matches(runtime, dest.parent, pin):
            return 1, "installed_readback_unconfirmed"
        if detect_bridge_dest()[0] != dest or not _matches_binding(binding, dest):
            return 2, "bound_destination_changed"
        binding["release_pin"] = pin
    if _bridge_halted(runtime):
        return 2, "paused"
    _replace_bridge_report(runtime, BRIDGE_BINDING, binding)
    return 0, state


def _writer_id(binding: dict) -> str | None:
    writer = binding.get("writer_id")
    return writer if isinstance(writer, str) and re.fullmatch(r"[0-9a-f]{32}", writer) else None


@contextmanager
def _bridge_writer(runtime: Path):
    """One local writer; OS lock releases after a crash (no stale PID file)."""
    path = runtime / BRIDGE_LOCK
    try:
        if not _plain(path, stat.S_ISREG):
            raise OSError("unsafe writer lock")
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _bridge_halted(runtime: Path) -> bool:
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        return True
    for folder in (runtime.parent, runtime.parent / "app", runtime):
        for flag in ("STOP", "PAUSE.flag", "SECURITY-HALT.flag", "ROLLBACK-REQUESTED.flag",
                     "UPDATE-HEALTH-REQUIRED.json", "RESTART-FOR-UPDATE.flag"):
            try:
                (folder / flag).lstat()
            except FileNotFoundError:
                continue
            except OSError:
                return True
            return True
    return False


def _owned_proof(dest: Path, writer: str, *, read_report=None) -> tuple[dict | None, str | None]:
    # Detect conflicts without inspecting other files or destinations.
    for count, path in enumerate(dest.iterdir(), 1):
        if count > 1024:
            return None, "proof_folder_inventory_limit"
        if (path.name != BRIDGE_PROOF_FILE and path.suffix.lower() == ".json"
                and path.stem.casefold().startswith("system-manifest")):
            return None, "status_name_conflict"
    target = dest / BRIDGE_PROOF_FILE
    try:
        target.lstat()
    except FileNotFoundError:
        return None, None
    doc = (_read_bridge_report if read_report is None else read_report)(target)
    if doc.get("schema") != BRIDGE_PROOF_SCHEMA or doc.get("writer_id") != writer:
        return None, "unknown_status_owner"
    return doc, None


def _handoff_bridge(runtime: Path, explicit_dest: Path | None, now: datetime | None) -> tuple[int, str]:
    if _bridge_halted(runtime):
        return 2, "paused"
    binding = _read_bridge_report(runtime / BRIDGE_BINDING)
    writer = _writer_id(binding)
    if writer is None:
        return 2, "destination_not_bound"
    dest, reason = detect_bridge_dest()
    if dest is None:
        return 2, reason
    try:
        if explicit_dest is not None and explicit_dest != dest:
            return 1, "destination_not_canonical"
        if not _matches_binding(binding, dest):
            return 2, "bound_destination_changed"
        previous, issue = _owned_proof(dest, writer)
        if issue:
            return 1, issue
        payload = _bridge_snapshot(runtime, now, v1_home=dest.parent, pin=binding.get("release_pin"))
        payload["writer_id"] = writer
        if _bridge_halted(runtime):
            return 2, "paused"
        _recheck_handoff_times(payload, _bridge_utc(now))
        if payload != previous:
            # The mount may have changed while the local reports were read.
            current, reason = detect_bridge_dest()
            if current is None:
                return 2, reason
            if not _matches_binding(binding, current):
                return 2, "bound_destination_changed"
            latest, issue = _owned_proof(current, writer)
            if issue:
                return 1, issue
            if latest != previous:
                return 2, "status_changed_during_readback"
            if _bridge_halted(runtime):
                return 2, "paused"
            _recheck_handoff_times(payload, _bridge_utc(now))
            if payload["state"] == BRIDGE_PINNED_STATE and _native_windows():
                payload[WINDOWS_RUN_FIELD] = _windows_observer_run_id()
            if payload != previous:
                _replace_bridge_report(current, BRIDGE_PROOF_FILE, payload)
        return 0, "local_handoff_" + payload["state"]
    except (OSError, RuntimeError):
        return 2, "handoff_unavailable"


def _bridge_pass(runtime: Path, explicit_dest: Path | None, now: datetime | None = None) -> tuple[int, str]:
    rc, state = _handoff_bridge(runtime, explicit_dest, now)
    stamp = _bridge_utc(now).isoformat()
    try:
        _replace_bridge_report(runtime, STATUS_NAME, {
            "schema": BRIDGE_WATCH_SCHEMA, "watcher_utc": stamp, "state": state,
            "local_handoff_utc": stamp if rc == 0 else None,
            "provider_delivery_verified": False, "publish_authorized": False,
        })
    except OSError:
        return 1, "local_status_unwritable"
    return rc, state


def _capture_windows_receipt(source_dir: str, pin: dict) -> tuple[int, dict]:
    """Read an existing native watcher's proof; never mint a run ID or write a file."""
    result = {
        "schema": WINDOWS_RECEIPT_SCHEMA, "state": "native_windows_required",
        WINDOWS_RUN_FIELD: None, "capture_utc": None, "receipt_sha256": None,
        "device_identity_verified": False, "process_identity_verified": False,
        "provider_delivery_verified": False, "live_deployment_verified": False,
        "remote_device_access": False, "publish_authorized": False, "files_written": False,
    }

    def hold(state: str) -> tuple[int, dict]:
        result["state"] = state
        return 2, result

    if not _native_windows():
        return hold("native_windows_required")
    try:
        runtime = _physical_runtime_path(Path(clean_path_arg(source_dir)))
        if not runtime.is_absolute() or ".." in runtime.parts or runtime.name.casefold() != "runtime":
            return hold("installed_runtime_route_invalid")
        dest, reason = detect_bridge_dest()
        if dest is None:
            return hold(reason)
        # The installed comparator enforces the physical CORE-LIVE slot and
        # the pinned feed before the requested runtime is read.
        if not _readback_matches(runtime, dest.parent, pin):
            return hold("installed_readback_unconfirmed")
        if not _plain(runtime, stat.S_ISDIR) or runtime.resolve(strict=True) != runtime:
            return hold("installed_runtime_route_invalid")
        if _bridge_halted(runtime):
            return hold("paused")
        binding = _read_bridge_report(runtime / BRIDGE_BINDING)
        writer = _writer_id(binding)
        if writer is None or binding.get("release_pin") != pin or not _matches_binding(binding, dest):
            return hold("pinned_destination_not_bound")
        _, issue = _owned_proof(dest, writer)
        if issue is not None:
            return hold(issue)
        target = dest / BRIDGE_PROOF_FILE
        raw = _read_bridge_bytes(target)
        if not raw:
            return hold("receipt_unavailable")
        doc = _decode_bridge_report(raw)
        if _writer_id(doc) != writer:
            return hold("unknown_status_owner")
        run_id = doc.get(WINDOWS_RUN_FIELD)
        if not _valid_windows_run_id(run_id):
            return hold("windows_observer_run_id_missing_or_invalid")
        # Do not read a mismatched or re-bound object, or emit an identifier
        # after a pause or while the watcher replaces the record.
        if (_read_bridge_report(runtime / BRIDGE_BINDING) != binding or not _matches_binding(binding, dest)
                or _read_bridge_bytes(target) != raw):
            return hold("receipt_changed_during_capture")
        if _bridge_halted(runtime):
            return hold("paused")
        captured = _bridge_utc(None)
        rc, state = _review_pinned_report(doc, pin, None, captured, expected_windows_run_id=run_id)
        if rc:
            return hold(state)
        result.update({
            "state": "native_observer_readback_only", WINDOWS_RUN_FIELD: run_id,
            "capture_utc": captured.isoformat(), "release": pin,
            "receipt_sha256": hashlib.sha256(raw).hexdigest(),
            "proof_checked_utc": doc["installed_readback"]["checked_utc"],
            "signal_utc": {name: doc["signals"][name]["at_utc"] for name in BRIDGE_SIGNAL_MAX_AGE},
        })
        return 0, result
    except (OSError, ValueError, RuntimeError):
        return hold("native_readback_unavailable")


_LOGON_TASK = r"\KhattriSovereignCoreV11"
_START_LAUNCHER = "1-START-LIVE-24X7-CORE-V11.cmd"
_LOGON_CONFIG_MATCH = "logon_target_matches_configuration_only"
_CORE_LIVE_SLOT = r"D:\Khattri-Supreme-V1\CORE-LIVE"
_LEGACY_CORE_NAME = "Khattri-Sovereign-Core-v11"
_TASK_XML_LIMIT = 64 * 1024
_TASK_NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"


def _local_logon_task_xml() -> bytes:
    """Read one existing local task, never using a PATH lookup or a shell."""
    if not _native_windows():
        return b""
    import ctypes
    import subprocess

    directory = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < length < len(directory):
        return b""
    system = Path(directory.value)
    if not system.is_absolute() or system.drive.startswith("\\\\"):
        return b""
    try:
        result = subprocess.run(
            [str(system / "schtasks.exe"), "/Query", "/TN", _LOGON_TASK, "/XML"],
            cwd=system, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return b""
    return result.stdout if result.returncode == 0 and len(result.stdout) <= _TASK_XML_LIMIT else b""


def _logon_task_config(raw: bytes, root: Path) -> str:
    """Recognize one enabled logon target. Configuration is not a run receipt."""
    from xml.etree import ElementTree

    if not raw or len(raw) > _TASK_XML_LIMIT:
        return "existing_logon_task_unavailable"
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16")
        elif raw.startswith(b"<\x00"):
            text = raw.decode("utf-16-le")
        else:
            text = raw.decode("utf-8-sig")
        if "<!" in text:  # No DTD, entities or other markup declarations.
            return "task_definition_unreviewable"
        task = ElementTree.fromstring(text.strip())
    except (UnicodeError, ElementTree.ParseError, ValueError):
        return "task_definition_unreviewable"
    ns = _TASK_NS
    if task.tag != ns + "Task" or any(len(task.findall(ns + name)) != 1
                                     for name in ("Settings", "Triggers", "Actions")):
        return "task_definition_unreviewable"
    settings, triggers, actions = (task.find(ns + name) for name in ("Settings", "Triggers", "Actions"))
    enabled = ns + "Enabled"
    if len(settings.findall(enabled)) > 1 or settings.findtext(enabled, "true").strip().lower() not in {"true", "1"}:
        return "logon_task_disabled_or_ambiguous"
    if (len(triggers) != 1 or triggers[0].tag != ns + "LogonTrigger"
            or len(triggers[0].findall(enabled)) > 1
            or triggers[0].findtext(enabled, "true").strip().lower() not in {"true", "1"}):
        return "enabled_logon_trigger_unconfirmed"
    if len(actions) != 1 or actions[0].tag != ns + "Exec":
        return "logon_target_unconfirmed"
    action = actions[0]
    command, arguments, working_dir = (ns + name for name in ("Command", "Arguments", "WorkingDirectory"))
    commands = action.findall(command)
    if (len(commands) != 1 or any(len(node) or node.tag not in {command, arguments, working_dir} for node in action)
            or len(action.findall(arguments)) > 1 or action.findtext(arguments, "").strip()
            or len(action.findall(working_dir)) > 1
            or action.findtext(working_dir, "").strip().casefold() not in {"", str(root).casefold()}):
        return "logon_target_unconfirmed"
    target = (commands[0].text or "").strip()
    if target.startswith('"') and target.endswith('"'):
        target = target[1:-1]
    if target.casefold() != str(root / _START_LAUNCHER).casefold():
        return "logon_target_unconfirmed"
    return _LOGON_CONFIG_MATCH


def _plain_local_info(info, kind) -> bool:
    return (_plain_stat(info, kind) and not getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _canonical_core_root() -> Path:
    return Path(_CORE_LIVE_SLOT) / "KHATTRI-SUPREME-V1"


def _physical_kit_root(root: Path) -> Path | None:
    """Check the supervisor's exact, already-existing alias; never follow a link."""
    if not root.is_absolute() or root.drive.startswith("\\\\") or ".." in root.parts:
        return None

    def junction_id(info):
        if (stat.S_ISDIR(info.st_mode) and getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                and getattr(info, "st_reparse_tag", None) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
                and info.st_ino > 0):
            return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns
        return None

    try:
        if not all(_plain_local_info(p.lstat(), stat.S_ISDIR) for p in reversed(root.parents)):
            return None
        entry = root.lstat()
        if _plain_local_info(entry, stat.S_ISDIR):
            return root
        if not _native_windows() or root != _canonical_core_root():
            return None
        legacy = root.with_name(_LEGACY_CORE_NAME)
        before = junction_id(entry)
        if (before is not None and os.readlink(root).removeprefix("\\\\?\\").casefold() == str(legacy).casefold()
                and _plain_local_info(legacy.lstat(), stat.S_ISDIR) and before == junction_id(root.lstat())):
            return legacy
    except (OSError, ValueError):
        pass
    return None


def _physical_runtime_path(path: Path) -> Path:
    if _native_windows() and path == _canonical_core_root() / "runtime":
        root = _physical_kit_root(path.parent)
        if root is None:
            raise OSError("canonical install route unavailable")
        return root / "runtime"
    return path


def _plain_local_identity(info, *, cross_view: bool = False) -> tuple | None:
    if not _plain_local_info(info, stat.S_ISREG) or info.st_nlink != 1:
        return None
    # Match path to descriptor by the shared Windows birth time, without
    # masking descriptor change time on the later fstat-to-fstat check.
    timestamp = info.st_ctime_ns
    if cross_view and hasattr(info, "st_file_attributes"):
        timestamp = getattr(info, "st_birthtime_ns", timestamp)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, timestamp


def _read_plain_local_bytes(path: Path, limit: int = BRIDGE_REPORT_LIMIT) -> bytes:
    """Read only an expected local file. Refuse hard links and reparse points."""
    try:
        info = path.lstat()
        before = _plain_local_identity(info)
        if before is None or not 0 < before[2] <= limit:
            return b""
        flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if _plain_local_identity(opened, cross_view=True) != _plain_local_identity(info, cross_view=True):
                return b""
            raw = stream.read(limit + 1)
            if (_plain_local_identity(opened) != _plain_local_identity(os.fstat(stream.fileno()))
                    or before != _plain_local_identity(path.lstat()) or len(raw) != before[2]):
                return b""
        return raw
    except (OSError, ValueError):
        return b""


def _one_tap_binding(path: Path) -> dict:
    # Binding is a folder/release pin. It is not a device credential.
    return _decode_bridge_report(_read_plain_local_bytes(path))


def observe_bound_v1_update_feed(runtime: Path, explicit: Path | None) -> tuple[Path | None, str]:
    """Read the already bound current release for the existing updater watch.

    No bind, swap, history scan, receipt write or update authorization here.
    The mirror still checks its own fresh signals and readback separately.
    """
    if _bridge_halted(runtime):
        return None, "paused_or_halted"
    dest, reason = detect_bridge_dest()
    if dest is None:
        return None, reason
    core = dest.parent / BRIDGE_UPDATE_DIR
    if explicit is not None and explicit != core:
        return None, "explicit_feed_not_bound_core"
    binding_path = runtime / BRIDGE_BINDING
    binding = _one_tap_binding(binding_path)
    pin = binding.get("release_pin")
    if (not isinstance(pin, dict) or not _writer_id(binding)
            or pin != _release_pin(pin.get("version"), pin.get("release_sha256"), pin.get("main_commit"))
            or not _matches_binding(binding, dest)):
        return None, "existing_pinned_binding_required"
    issue = _audit_update_layout(dest.parent, version=pin["version"])
    if issue:
        return None, issue
    if not _readback_matches(runtime, dest.parent, pin):
        return None, "installed_readback_unconfirmed"
    if (detect_bridge_dest()[0] != dest or _one_tap_binding(binding_path) != binding
            or not _matches_binding(binding, dest) or _bridge_halted(runtime)):
        return None, "bound_route_changed_during_watch"
    issue = _audit_update_layout(dest.parent, version=pin["version"])
    return (None, issue) if issue else (core, "pinned_v1_core_match")


_TRADING_REPORT_AGE_SECONDS = 180


def _trading_observation(runtime: Path, now: datetime | None = None) -> dict:
    """No direct access to Trading: consume just the existing kit's quote."""
    result = {"state": "paper_report_unavailable", "reported_utc": None, "fresh_through_utc": None,
              "live_trading_verified": False, "trading_accessed": False}
    try:
        if not all(_plain_local_info(p.lstat(), stat.S_ISDIR) for p in (*reversed(runtime.parents), runtime)):
            return result
    except OSError:
        return result
    nightly = _decode_bridge_report(_read_plain_local_bytes(runtime / "nightly-status.json"))
    quote = nightly.get("trading_paper_status")
    if nightly.get("schema") != "KHATTRI_NIGHTLY_STATUS_V1" or not isinstance(quote, dict):
        return result
    if quote.get("schema") != "KHATTRI_TRADING_PAPER_STATUS_V1":
        return {**result, "state": "paper_report_unconfirmed"}
    if quote.get("state") == "not_reported":
        return {**result, "state": "paper_report_not_seen"}
    if (quote.get("state") != "reported" or quote.get("mode") != "paper" or quote.get("paper_only") is not True
            or quote.get("reported") is not True):
        return {**result, "state": "paper_report_unconfirmed"}
    fields = quote.get("fields")
    # The writer of the paper report supplies its own time. A fresh nightly
    # poll (or provider mtime) cannot make stale trading evidence current.
    observed = _read_utc(nightly.get("generated_utc"))
    source = _read_utc(fields.get("updated_utc")) if isinstance(fields, dict) else None
    instant = _bridge_utc(now)
    if observed is None or source is None or not source <= observed <= instant:
        return {**result, "state": "paper_report_time_unconfirmed"}
    sample = _sample(source.isoformat(), instant, _TRADING_REPORT_AGE_SECONDS)
    return {**result, "reported_utc": sample["at_utc"], "fresh_through_utc": sample["fresh_through_utc"],
            "state": "fresh_paper_report_only" if sample["state"] == "current" else "paper_report_not_current"}


_ONE_TAP_PROTECTED_PARTS = frozenset({
    ".secure", "personal_encrypted_vault", "00-token-security-vault",
    "09-version-history", "trading", "runtime",
})


def _one_tap_protected_route(path: Path) -> bool:
    # Inspect names only; do not look up any file or other repo there.
    return any(p in _ONE_TAP_PROTECTED_PARTS or "do not touch" in p
               for p in (piece.casefold() for piece in path.parts))


def _one_tap_status(root: Path, *, resume: bool = False) -> dict:
    """Read one physical kit and, if requested and eligible, run its prep."""
    result = {
        "install": "not_checked", "windows_logon_task": "not_checked",
        "review_scope": "local_only", "execution_state": "hold",
        "autostart_verified": False, "provider_delivery_verified": False,
        "live_deployment_verified": False, "pending_actions_started": 0,
        "publish_authorized": False, "files_changed": False,
        "trading": "protected_out_of_scope", "trading_accessed": False,
    }

    def held(reason):
        return {**result, "install": reason, "windows_logon_task": reason}

    if not _native_windows():
        return held("native_windows_required")
    try:
        parts = tuple(piece.casefold() for piece in root.parts)
        if (not root.is_absolute() or root.drive.startswith("\\\\") or ".." in parts
                or parts[-3:-1] != ("khattri-supreme-v1", "core-live")
                or parts[-1] not in {"khattri-supreme-v1", "khattri-sovereign-core-v11"}
                or "my drive" in parts or _one_tap_protected_route(root)):
            return held("reviewed_physical_install_required")
        physical = _physical_kit_root(root)
        if (physical is None or physical.resolve(strict=True) != physical
                or not all(_plain_local_info(p.lstat(), stat.S_ISDIR)
                           for p in (physical / "app", physical / "runtime"))):
            return held("reviewed_physical_install_required")
        checked_alias = root if root != physical else None
        root = physical
        runtime = root / "runtime"
        if _bridge_halted(runtime):
            return held("paused_or_halted")
        raw_task = _local_logon_task_xml()
        task = _logon_task_config(raw_task, root)
        canonical = _canonical_core_root()
        if (task == "logon_target_unconfirmed" and root == canonical.with_name(_LEGACY_CORE_NAME)
                and _logon_task_config(raw_task, canonical) == _LOGON_CONFIG_MATCH
                and _physical_kit_root(canonical) == root):
            checked_alias = canonical
            task = _LOGON_CONFIG_MATCH
        result["windows_logon_task"] = task
        # Make sure the manifest used to select approved recipe bytes is the
        # one actually compared in readback, not a later replacement.
        manifest_path = root / "VERSION.json"
        manifest = _read_plain_local_bytes(manifest_path) if resume else b""
        manifest_identity = _plain_local_identity(manifest_path.lstat()) if manifest else None
        binding_path = runtime / BRIDGE_BINDING
        binding = _one_tap_binding(binding_path)
        pin = binding.get("release_pin")
        if (not isinstance(pin, dict) or not _writer_id(binding)
                or pin != _release_pin(pin.get("version"), pin.get("release_sha256"), pin.get("main_commit"))):
            result["install"] = "existing_pinned_binding_required"
        else:
            raw = binding.get("proof_dir")
            dest = Path(raw) if isinstance(raw, str) and 0 < len(raw) <= 1024 else None
            if (dest is None or not dest.is_absolute() or dest.drive.startswith("\\\\") or ".." in dest.parts
                    or _one_tap_protected_route(dest)
                    or tuple(p.casefold() for p in dest.parts[-3:]) != (
                        "my drive", CANONICAL_KIT_SYNC_FOLDER_NAME.casefold(), BRIDGE_PROOF_DIR.casefold())
                    or dest.resolve(strict=True) != dest or not _matches_binding(binding, dest)):
                result["install"] = "bound_proof_route_unconfirmed"
            else:
                issue = _audit_update_layout(dest.parent, version=pin["version"])
                if issue:
                    result["install"] = issue
                elif not _readback_matches(runtime, dest.parent, pin):
                    result["install"] = "installed_bytes_unconfirmed"
                elif _one_tap_binding(binding_path) != binding or not _matches_binding(binding, dest):
                    result["install"] = "binding_changed_during_readback"
                else:
                    result["install"] = (_audit_update_layout(dest.parent, version=pin["version"])
                                         or "installed_files_match_saved_pin_only")
                    if resume and result["install"] == "installed_files_match_saved_pin_only" and not _bridge_halted(runtime):
                        return _resume_pending_content(
                            root, runtime, dest, binding, manifest, manifest_identity, result,
                            checked_alias=checked_alias)
        return held("paused_or_halted") if _bridge_halted(runtime) else result
    except (OSError, ValueError, RuntimeError):
        return held("local_readback_unavailable")


_ONE_TAP_PREP = ("igfb_prep", "pillar_package")
_PREP_REASONS = frozenset({
    "topics_missing", "ideas_missing", "halt_or_route_unconfirmed", "halt_or_input_drift",
    "unsafe_or_unreadable_content_input", "content_list_invalid_or_over_limit", "content_input_busy",
    "content_recipe_unavailable", "some_content_items_unresolved",
})


def _prep_counts(modules: object) -> dict:
    if not isinstance(modules, dict):
        return {}
    counts = ("created", "reused", "conflict", "invalid", "held")
    result = {}
    for name in _ONE_TAP_PREP:
        row = modules.get(name)
        if (isinstance(row, dict) and row.get("state") in ("ok", "partial", "error", "pending")
                and all(type(row.get(k)) is int and 0 <= row[k] <= 20 for k in counts)):
            result[name] = {"state": row["state"], **{k: row[k] for k in counts}}
            reason = row.get("reason")
            if isinstance(reason, str) and reason in _PREP_REASONS:
                result[name]["reason"] = reason
    return result


def _app_script_pin(entries: object, name: str) -> str:
    entry = entries.get(f"app/scripts/{name}.py") if isinstance(entries, dict) else None
    sha = entry.get("sha256") if isinstance(entry, dict) else None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("app_script_pin_unavailable")
    return sha


def _load_pinned_app_script(root: Path, name: str, sha: str):
    path = root / "app" / "scripts" / f"{name}.py"
    if not _plain_local_info(path.parent.lstat(), stat.S_ISDIR):
        raise ValueError("app_script_route_unavailable")
    raw = _read_plain_local_bytes(path)
    if not raw or hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("app_script_pin_mismatch")
    module = ModuleType(f"_v1_one_tap_{name}")
    module.__file__ = str(path)
    exec(compile(raw, str(path), "exec"), module.__dict__)
    return module


def _load_pinned_stage1(root: Path, manifest: bytes):
    entries = _decode_bridge_report(manifest).get("files")
    pins = {name: _app_script_pin(entries, name) for name in ("stage1_suite", *_ONE_TAP_PREP)}
    module = _load_pinned_app_script(root, "stage1_suite", pins["stage1_suite"])
    return module.resume_pending_content, pins


def _load_pinned_job_probe(root: Path, manifest: bytes):
    entries = _decode_bridge_report(manifest).get("files")
    module = _load_pinned_app_script(root, "boot_preflight", _app_script_pin(entries, "boot_preflight"))
    return module.owned_jobs_running


_ONE_TAP_REQUIRED_JOBS = ("worker", "KHATTRI-DRIVE-MIRROR", "KHATTRI-SCHEDULER", "KHATTRI-AUTO-UPDATER")


def _one_tap_reported_jobs(runtime: Path, version: str) -> dict[str, int] | None:
    # This receipt selects only known roles and is not proof of liveness.
    # The caller checks those exact PIDs against native Job/process handles.
    status = _one_tap_binding(runtime / "core-supervisor-status.json")
    worker = _one_tap_binding(runtime / "heartbeat.json")
    now = _bridge_utc(None)
    rows = status.get("sidecars")
    if (status.get("schema") != "KHATTRI_CORE_SUPERVISOR_V1" or status.get("loop") != "watch"
            or status.get("supervisor_state") not in ("running", "degraded")
            or status.get("publish_authorized") is not False or not isinstance(rows, dict)
            or _sample(status.get("generated_utc"), now, BRIDGE_READBACK_MAX_AGE)["state"] != "current"):
        return None
    pids = {}
    for role in _ONE_TAP_REQUIRED_JOBS:
        row = rows.get(role)
        pid = row.get("pid") if isinstance(row, dict) and row.get("state") == "owned_running" else None
        if type(pid) is not int or not 0 < pid <= 0xffffffff:
            return None
        pids[role] = pid
    epoch = worker.get("sidecar_epoch")
    if (worker.get("schema_version") != 11 or worker.get("ok") is not True
            or type(worker.get("pid")) is not int or worker["pid"] != pids["worker"]
            or worker.get("publish_authorized") is not False
            or not isinstance(epoch, dict) or epoch.get("version") != version
            or _sample(worker.get("updated_at_utc"), now, BRIDGE_SIGNAL_MAX_AGE["worker"])["state"] != "current"):
        return None
    return pids


def _resume_pending_content(root: Path, runtime: Path, dest: Path, binding: dict,
                            manifest: bytes, manifest_identity: tuple | None, result: dict, *,
                            checked_alias: Path | None = None) -> dict:
    # This is local execution of a fixed prep list, not a release approval,
    # authenticated device session, or a claim of observed ONLOGON execution.
    result["trading_observation"] = _trading_observation(runtime)
    result["resume_reason"] = "existing_logon_target_required"
    if result["windows_logon_task"] != _LOGON_CONFIG_MATCH:
        return result
    if detect_bridge_dest()[0] != dest:
        result["resume_reason"] = "existing_v1_route_ambiguous_or_unavailable"
        return result
    def read_proof():
        return _owned_proof(dest, binding["writer_id"], read_report=_one_tap_binding)

    payload, issue = read_proof()
    if issue or not payload or not _valid_windows_run_id(payload.get(WINDOWS_RUN_FIELD)):
        result["resume_reason"] = issue or "fresh_native_observer_report_required"
        return result
    pin = binding["release_pin"]
    rc, reason = _review_pinned_report(payload, pin, None)
    if rc:
        result["resume_reason"] = reason
        return result

    def updater_current() -> bool:
        updater = _decode_bridge_report(_read_plain_local_bytes(runtime / "auto-updater-status.json"))
        return (updater.get("schema") == "KHATTRI_AUTO_UPDATER_STATUS_V1"
                and updater.get("current_version") == pin["version"]
                and updater.get("publish_authorized") is False and updater.get("decision") == "up_to_date"
                and _update_route(updater, dest.parent) == "reported_v1_core_kit"
                and _sample(updater.get("updated_utc"), _bridge_utc(None), BRIDGE_SIGNAL_MAX_AGE["updater"])["state"]
                == "current")

    if not updater_current():
        result["resume_reason"] = "existing_update_route_not_current"
        return result

    runtime_id = _folder_identity(runtime)

    def proof_current() -> bool:
        current, issue = read_proof()
        return (not issue and current is not None and current.get(WINDOWS_RUN_FIELD) == payload[WINDOWS_RUN_FIELD]
                and _review_pinned_report(current, pin, None)[0] == 0)

    def evidence_current() -> bool:
        try:
            return (manifest_identity is not None and runtime_id is not None
                    and _folder_identity(runtime) == runtime_id
                    and all(_plain_local_info(p.lstat(), stat.S_ISDIR)
                            for p in (*reversed(root.parents), root, root / "app", runtime))
                    and not _bridge_halted(runtime)
                    and _plain_local_identity((root / "VERSION.json").lstat()) == manifest_identity
                    and _read_plain_local_bytes(root / "VERSION.json") == manifest
                    and _one_tap_binding(runtime / BRIDGE_BINDING) == binding
                    and _matches_binding(binding, dest)
                    and _audit_update_layout(dest.parent, version=pin["version"]) is None
                    and updater_current() and proof_current()
                    and (checked_alias is None or _physical_kit_root(checked_alias) == root)
                    and not _bridge_halted(runtime))
        except (OSError, RuntimeError, ValueError):
            return False

    result["resume_reason"] = "paused_or_evidence_changed"
    if not evidence_current():
        return result
    # A recent synchronized receipt may outlive a stopped or restarted runner.
    # Recheck the same owned jobs before using prep and at each local write.
    result["resume_reason"] = "existing_owned_runner_not_current"
    job_pids = _one_tap_reported_jobs(runtime, pin["version"])
    if job_pids is None:
        return result
    try:
        jobs_running = _load_pinned_job_probe(root, manifest)
    except (OSError, ValueError, ImportError, AttributeError, SyntaxError):
        return result

    def allowed() -> bool:
        return (evidence_current() and _one_tap_reported_jobs(runtime, pin["version"]) == job_pids
                and jobs_running(job_pids) and not _bridge_halted(runtime))

    if not allowed():
        return result
    try:
        run, pins = _load_pinned_stage1(root, manifest)
    except (OSError, ValueError, ImportError, AttributeError, SyntaxError):
        result["resume_reason"] = "pinned_prep_recipe_unavailable"
        return result
    jobs = run(root, runtime, guard=allowed, pins=pins)
    # Never pass topic text, paths or full file contents to the console.
    summary = _prep_counts(jobs)
    created = sum(row["created"] for row in summary.values())
    blocked = (set(summary) != set(_ONE_TAP_PREP)
               or any(row["state"] in {"error", "partial"} or row["held"] for row in summary.values()))
    result.update(prep=summary, pending_actions_started=created, files_changed=created > 0,
                  execution_state="prep_completed_with_holds" if created and blocked else
                                  "prep_completed" if created else "hold" if blocked else "no_new_prep",
                  resume_reason="independent_items_preserved" if blocked else
                                "existing_pending_prep_completed" if created else "no_new_eligible_prep")
    return result


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Write or review the single V1 status summary.")
    parser.add_argument("--source-dir", help="Existing local kit runtime folder")
    parser.add_argument("--dest-dir", help="Optional exact check against the bound V1 proof folder")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--detect-only", action="store_true", help="Preview the candidate without writing")
    modes.add_argument("--bind-dest", metavar="REVIEWED_FOLDER", help="Save one reviewed V1 path locally before starting")
    modes.add_argument("--review-proof", metavar="DOWNLOADED_SYSTEM_MANIFEST", help="Check a downloaded receipt; read-only")
    modes.add_argument("--capture-windows-receipt", action="store_true",
                       help="Print redacted readback of an already-bound Windows watcher's proof; no writes")
    modes.add_argument("--one-tap-status", action="store_true",
                       help="Read this installed kit's saved binding and existing local logon task; no writes")
    modes.add_argument("--one-tap-resume", action="store_true",
                       help="Resume only existing topic/idea prep on a pinned, running native installation")
    modes.add_argument("--once", action="store_true", help="Run one pass and exit")
    modes.add_argument("--watch", action="store_true", help="Retry until stopped")
    parser.add_argument("--expect-version", help="Independently reviewed release version")
    parser.add_argument("--expect-main-commit", help="Independently reviewed full main commit")
    parser.add_argument("--release-sha256", help="Independently reviewed release ZIP SHA-256")
    digests = parser.add_mutually_exclusive_group()
    digests.add_argument("--receipt-sha256", help="SHA-256 from exact Drive receipt metadata")
    digests.add_argument("--receipt-dropbox-content-hash", help="content_hash from exact Dropbox revision metadata")
    parser.add_argument("--expect-windows-run-id", help="Observer run ID from an independent local capture")
    parser.add_argument("--expect-local-receipt-sha256", help="Exact proof SHA-256 from that same local capture")
    parser.add_argument("--provider-modified-utc", help="Modified time from the same provider receipt metadata")
    parser.add_argument("--interval", type=int, default=30, help="Retry interval in seconds (10–30)")
    args = parser.parse_args(argv)
    pins = (args.expect_version, args.release_sha256, args.expect_main_commit)
    args.release_pin = _release_pin(*pins)
    if args.review_proof is not None:
        if (args.release_pin is None
                or not re.fullmatch(r"[0-9a-f]{64}", args.receipt_sha256 or args.receipt_dropbox_content_hash or "")
                or _read_utc(args.provider_modified_utc) is None or args.dest_dir is not None
                or (args.expect_windows_run_id is not None and not _valid_windows_run_id(args.expect_windows_run_id))
                or (args.expect_local_receipt_sha256 is not None
                    and (args.expect_windows_run_id is None
                         or not re.fullmatch(r"[0-9a-f]{64}", args.expect_local_receipt_sha256)))):
            parser.error("proof review needs release pins, exact digest and provider UTC; local capture SHA needs its run ID")
    elif any(field is not None for field in (args.receipt_sha256, args.receipt_dropbox_content_hash,
                                             args.provider_modified_utc, args.expect_windows_run_id,
                                             args.expect_local_receipt_sha256)):
        parser.error("receipt metadata requires --review-proof")
    elif args.capture_windows_receipt:
        if args.release_pin is None or args.dest_dir is not None:
            parser.error("Windows capture needs all three release pins and uses only the bound destination")
    elif args.one_tap_status or args.one_tap_resume:
        if argv != (["--one-tap-resume"] if args.one_tap_resume else ["--one-tap-status"]):
            parser.error("1-Tap uses this installed kit and its existing local binding only")
        return args
    elif any(pin is not None for pin in pins) and (args.bind_dest is None or args.release_pin is None):
        parser.error("all three release pins are required together with --bind-dest")
    if args.source_dir is None:
        args.source_dir = str(Path(__file__).absolute().parents[2] / "runtime")
    return args


def _local_runtime(path_arg: str) -> Path:
    path = _physical_runtime_path(Path(clean_path_arg(path_arg)).expanduser())
    if not _plain(path, stat.S_ISDIR):
        raise OSError("not a plain runtime")
    path = path.resolve(strict=True)
    if (_looks_like_drive_root(path) or path.name.casefold() != "runtime"
            or not _plain(path.parent / "VERSION.json", stat.S_ISREG)):
        raise OSError("runtime is not local kit runtime")
    return path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if os.name == "nt" and args.watch and not args.once:
        from runpy import run_path

        try:
            allowed = run_path(str(Path(__file__).resolve().with_name("boot_preflight.py")))["in_owned_job"]("KHATTRI-DRIVE-MIRROR")
        except (OSError, KeyError, RuntimeError, SyntaxError):
            allowed = False
        if not allowed:
            return 2
    if args.one_tap_resume:
        result = _one_tap_status(Path(__file__).absolute().parents[2], resume=True)
        print("KHATTRI V1 - 1-Tap Pending Prep")
        print(f"Install ki files: {result['install']}")
        print(f"Windows sign-in task: {result['windows_logon_task']}")
        trade = result.get("trading_observation", {})
        print(f"Trading (read-only): {trade.get('state', 'paper_report_unavailable')}")
        if trade.get("reported_utc"):
            print(f"Trading report time: {trade['reported_utc']}")
        print(f"Pending prep: {result['pending_actions_started']} completed; "
              f"{result['execution_state']} ({result.get('resume_reason', result['install'])})")
        for name, row in result.get("prep", {}).items():
            label = "IG/FB topics" if name == "igfb_prep" else "Pillar ideas"
            print(f"  {label}: {row['created']} new, {row['reused']} existing, "
                  f"{row['conflict'] + row['invalid'] + row['held']} held "
                  f"({row.get('reason', row['state'])})")
        return 0 if result["execution_state"] in {"prep_completed", "no_new_prep"} else 2
    if args.one_tap_status:
        result = _one_tap_status(Path(__file__).absolute().parents[2])
        install = result["install"]
        task = result["windows_logon_task"]
        print("KHATTRI V1 - 1-Tap Check (read-only)")
        print(f"Install ki files: {install}")
        print(f"Windows sign-in task: {task}")
        print("Offline: local check only. Online: actual auto-start, deploy aur provider proof alag hain.")
        print("Publish: CH1 public manual; CH2 / Instagram / Facebook prep-only.")
        print("Trading: PROTECTED / UNTOUCHED. Is check ne trading ka data, repo ya lock nahi khola.")
        print("Execution: HOLD. 1-Tap ne koi install, pending job, publish ya file change nahi kiya.")
        # Even both local matches must not become a GO in an &&/errorlevel chain.
        return 2
    if args.review_proof is not None:
        rc, state = _review_bridge_proof(Path(clean_path_arg(args.review_proof)).expanduser(), args.release_pin,
                                         args.receipt_sha256, args.provider_modified_utc,
                                         receipt_dropbox_content_hash=args.receipt_dropbox_content_hash,
                                         expected_windows_run_id=args.expect_windows_run_id,
                                         expected_local_receipt_sha256=args.expect_local_receipt_sha256)
        run_match = str(rc == 0 and args.expect_windows_run_id is not None).lower()
        capture_match = str(rc == 0 and args.expect_local_receipt_sha256 is not None).lower()
        print(f"V1_BRIDGE_PROOF state={state} windows_run_id_matches={run_match} local_capture_matches={capture_match} "
              "device_identity_verified=false provider_route_verified=false "
              "live_deployment_verified=false remote_access=false publish_authorized=false")
        return rc
    if args.capture_windows_receipt:
        rc, receipt = _capture_windows_receipt(args.source_dir, args.release_pin)
        print(json.dumps(receipt, sort_keys=True))
        return rc
    if args.detect_only:
        dest, reason = detect_bridge_dest()
        print(f"V1_BRIDGE_DETECT reason={reason} path={_diag_path(dest)}")
        return 0 if dest is not None else 2
    explicit = Path(clean_path_arg(args.dest_dir)).expanduser() if args.dest_dir else None
    try:
        runtime = _local_runtime(args.source_dir)
        with _bridge_writer(runtime):
            if args.bind_dest is not None:
                requested = Path(clean_path_arg(args.bind_dest)).expanduser()
                rc, state = _bind_bridge_dest(runtime, requested, pin=args.release_pin)
                print(f"V1_BRIDGE_BIND state={state}", flush=True)
                return rc
            previous = None
            while True:
                rc, state = _bridge_pass(runtime, explicit)
                if state != previous:
                    print(f"V1_BRIDGE_STATUS state={state}", flush=True)
                previous = state
                if args.once or not args.watch:
                    return rc
                time.sleep(max(10, min(args.interval, 30)))
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError):
        print("V1_BRIDGE_NOT_STARTED reason=runtime_or_writer_unavailable", flush=True)
        return 2


CRASH_LOG_NAME = "runtime-mirror-crash.log"
CRASH_SCHEMA = "KHATTRI_SIDECAR_CRASH_V1"


def _write_crash_log(crash_name, exc, argv=None):
    """Best effort. Never creates a runtime folder or logs the command arguments."""
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
        if not (args.detect_only or args.capture_windows_receipt or args.one_tap_status or args.one_tap_resume
                or args.review_proof is not None):
            _replace_bridge_report(_local_runtime(args.source_dir), crash_name, {
                "schema": CRASH_SCHEMA, "sidecar": crash_name,
                "utc": datetime.now(timezone.utc).isoformat(), "error_type": type(exc).__name__,
            })
    except (Exception, SystemExit):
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
