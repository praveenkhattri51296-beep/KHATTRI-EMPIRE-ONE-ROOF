#!/usr/bin/env python3
"""Bridge auto-updater for the KHATTRI SUPREME V1 laptop kit.

The existing CORE-LIVE V1 watcher observes the single local bound
``KHATTRI SUPREME V1/01-CORE-KIT`` release. Only a pinned match with the
already installed bytes reports up to date. Missing, split, or changed feeds
hold without scanning history, falling back to another folder, or installing.

The shipped CLI only observes. Legacy swap and rollback helpers below remain
for isolated tests; they are not a Windows or CORE-LIVE recovery route. A local
feed match is not approval to run an update or to publish.

Zero remote backdoor: this module makes NO network calls. It reads only files
Drive Desktop has already synced to disk. It never downloads, never uploads,
never talks to any API. If the synced folder is absent, it does nothing.

Legacy fixture update checks (not a live apply contract):

  1. A candidate zip whose version (parsed from its filename) is STRICTLY newer
     than the running kit's VERSION.json. Equal or older is ignored.
  2. The zip is a valid archive, and EVERY file inside it hashes (SHA-256) to
     the exact value recorded in the matching SHA256-KHATTRI-SUPREME-V1.X.txt. One
     mismatch aborts the whole update. This streaming check runs before any
     byte is written to disk.
  3. After extraction, the kit's own VERSION.json agrees with the candidate
     version and kit_version.check_kit() reports the staged kit clean.

Legacy fixture swap (individual renames only, not crash-safe):

  * The current kit is backed up to ``runtime/backup-<version>-<timestamp>/``.
  * New ``app/``, ``*.cmd``, root ``*.py``, ``VERSION.json``, README and the
    SHA index are renamed into place. ``runtime/`` is NEVER touched, and
    ``PAUSE.flag``, ``STOP``, ``KHATTRI-BLIND-OUTPUT/``, ``.secure/``,
    ``config/credentials.json``, token files and any ``*.pem``/``*.key`` are
    preserved across the swap (restored from the backup if they lived in app/).
  * Post-swap self-check (kit_version.check_kit on the live kit). On failure
    the backup is restored automatically (rollback) and no restart is signalled.
  * On success the updater writes ``runtime/AUTO-UPDATE-APPLIED.json``,
    ``runtime/UPDATE-HEALTH-REQUIRED.json`` and
    ``runtime/RESTART-FOR-UPDATE.flag``; the worker sees the flag, clears it and
    exits 2 so the START watchdog restarts it with the new code.

Post-swap health (legacy): the first worker boot on swapped code still
checks ``UPDATE-HEALTH-REQUIRED.json`` and can write ``ROLLBACK-REQUESTED.flag``.
The current Windows runner does not consume that recovery marker or start a
rollback. Per-item atomic renames do not make the whole swap crash-safe.

Exit codes: 0 up-to-date or updated, 1 refused/error, 2 nothing to do yet.

v11.16 zero-manual-signing: the Owner signature bundle
(``KHATTRI-BLIND-OUTPUT/SAFE-UPLOAD-TO-DRIVE/``: owner-pub.pem,
owner-attestation.json, owner-attestation.sig, blind-manifest.json) is hashed
before every swap/rollback, copied into the backup, verified byte-identical
afterwards (restored from the backup if a file ever goes missing), and
receipted in ``runtime/SIGNATURE-PRESERVED.json``. ``owner_signature_bound``
therefore stays true across verified auto-updates with no Owner re-run.
The bundle never leaves the laptop (local copies only; the mirror still
refuses every ``.pem``/``.key`` — RULE 10).

v11.16 clean archiving: after a VERIFIED update the updater moves older
``runtime/backup-*`` folders (newest 2 kept live) into ``runtime/archive/``
— renamed, never deleted — and receipts the move in
``runtime/ARCHIVE-OLD-VERSIONS.json``. ``failed-*`` parks are left for the
Owner. Mirrors the Drive ``ARCHIVE/OLD_VERSIONS`` layout (latest 2 at root).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

SCHEMA = "KHATTRI_AUTO_UPDATER_V1"

CANONICAL_FOLDER_NAME = "KHATTRI SUPREME V1"
LEGACY_FOLDER_NAME = "00-KHATTRI-LAPTOP-24X7-CORE-V11"
KIT_FOLDER_NAMES = (CANONICAL_FOLDER_NAME, LEGACY_FOLDER_NAME)
KIT_FOLDER_NAME = CANONICAL_FOLDER_NAME  # backward-compatible alias for older callers
CANONICAL_WRAPPER = "KHATTRI-SUPREME-V1"
LEGACY_WRAPPER = "Khattri-Sovereign-Core-v11"
WRAPPER_NAMES = (CANONICAL_WRAPPER, LEGACY_WRAPPER)
ZIP_RE = re.compile(
    r"^(?:KHATTRI-SUPREME-V1|Khattri-Sovereign-Core-v11)\.(\d+)-Laptop-Kit\.zip$")
SHA_RE = re.compile(r"^(?:SHA256-KHATTRI-SUPREME-V1|SHA256-KIT-V11)\.(\d+)\.txt$")
VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

# Kit-root entries the updater must never delete or overwrite.
PRESERVE_ROOT = frozenset({
    "runtime", "PAUSE.flag", "STOP", "KHATTRI-BLIND-OUTPUT", ".secure",
})
# Secret-bearing suffixes: never taken from a new kit, never deleted.
PRESERVE_SUFFIXES = (".pem", ".key", ".kdbx", ".pfx", ".p12")
# App-relative paths that carry local secrets and survive every update.
PRESERVE_APP = frozenset({
    "config/credentials.json", "config/tokens.json",
})
PRESERVE_APP_PREFIXES = ("config/tokens-", ".secure/")

# Owner signature bundle (v11.16): verified once by the Owner, preserved
# across every verified update/rollback so no manual re-signing is needed.
SIGNATURE_BUNDLE_DIR = Path("KHATTRI-BLIND-OUTPUT") / "SAFE-UPLOAD-TO-DRIVE"
SIGNATURE_BUNDLE_FILES = (
    "owner-pub.pem",
    "owner-attestation.json",
    "owner-attestation.sig",
    "blind-manifest.json",
)
SIGNATURE_RECEIPT_NAME = "SIGNATURE-PRESERVED.json"
SIGNATURE_RECEIPT_SCHEMA = "KHATTRI_SIGNATURE_PRESERVED_V1"
MAX_SIGNATURE_FILE_BYTES = 1024 * 1024

# Local version archive (v11.16): newest N backups stay live, older ones move
# to runtime/archive/. Nothing is ever deleted by the archiver.
ARCHIVE_DIRNAME = "archive"
ARCHIVE_KEEP_LIVE = 2
ARCHIVE_RECEIPT_NAME = "ARCHIVE-OLD-VERSIONS.json"
ARCHIVE_RECEIPT_SCHEMA = "KHATTRI_ARCHIVE_OLD_VERSIONS_V1"

# Top-level kit entries a new kit replaces (everything else is left alone).
REPLACE_ROOT_FILES = (
    "VERSION.json", "README-START-HERE-V11.txt", "SHA256-KIT-V11.txt",
    "README-KHATTRI-SUPREME-V1.txt", "SHA256-KHATTRI-SUPREME-V1.txt",
    "1-TAP-START-HERE.md",
)
REPLACE_ROOT_SUFFIXES = (".cmd", ".py")


def clean_path_arg(raw: object) -> str:
    """Tolerate the Windows cmd backslash-quote artifact (see kit_version.py)."""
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


def _sha256_stream(fh) -> str:
    h = hashlib.sha256()
    for chunk in iter(lambda: fh.read(65536), b""):
        h.update(chunk)
    return h.hexdigest()


def _sha256_file(path: Path) -> str:
    with path.open("rb") as fh:
        return _sha256_stream(fh)


def _parse_version(text: object) -> tuple[int, int, int] | None:
    if not isinstance(text, str):
        return None
    m = re.fullmatch(VERSION_RE, text.strip())
    if not m:
        return None
    return tuple(int(g) for g in m.groups())  # type: ignore[return-value]


def _cmp(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return (a > b) - (a < b)


def _read_json(path: Path) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Sync-root detection (mirrors laptop_runtime_mirror.py; kept local so this
# module stays standalone if the mirror is ever removed from a kit).
# --------------------------------------------------------------------------- #
def _sync_root_candidates() -> list[Path]:
    out: list[Path] = []
    if os.name == "nt":
        try:
            import winreg
            for key_path in (r"Software\Google\DriveFS", r"Software\Google\Drive"):
                for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                    try:
                        with winreg.OpenKey(hive, key_path) as key:
                            for value_name in ("PerUserDbLocation", "MountPoint",
                                               "DriveFSRoot", "SyncRoot"):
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
        except Exception:
            pass
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA")
    if home:
        out.append(Path(home) / "My Drive")
        out.append(Path(home) / "Google Drive" / "My Drive")
    if local:
        out.append(Path(local) / "Google" / "DriveFS" / "My Drive")
    if os.name == "nt":
        import string
        # Probe every mounted drive letter without walking whole volumes; only
        # conventional Google Drive Desktop roots are considered.
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:\\")
            try:
                if root.exists():
                    out.append(root / "My Drive")
            except OSError:
                continue
    # Deduplicate, existing first.
    seen: set[str] = set()
    existing: list[Path] = []
    missing: list[Path] = []
    for cand in out:
        key = str(cand).casefold()
        if key in seen:
            continue
        seen.add(key)
        try:
            (existing if cand.is_dir() else missing).append(cand)
        except OSError:
            missing.append(cand)
    return existing + missing


def detect_sync_dir(explicit: Path | None) -> tuple[Path | None, str]:
    """Return (kit sync folder, reason). Explicit --sync-dir always wins.

    v11.12+: a candidate root only counts when a canonical or legacy kit folder actually
    exists under it. Pre-11.12 code returned the FIRST existing root even
    when the kit folder was absent there (e.g. the DriveFS database dir),
    so --watch idled forever on a nonexistent path. Roots without the kit
    folder are now skipped; when no root carries the kit folder the first
    existing root is still reported (reason ``kit_folder_absent``) so the
    status file shows exactly where the watcher looked.
    """
    if explicit is not None:
        return explicit, "explicit"
    fallback: Path | None = None
    for cand in _sync_root_candidates():
        try:
            if not cand.is_dir():
                continue
        except OSError:
            continue
        kit_dir = cand / KIT_FOLDER_NAME
        found = None
        for name in KIT_FOLDER_NAMES:
            candidate_dir = cand / name
            try:
                if candidate_dir.is_dir():
                    found = candidate_dir
                    break
            except OSError:
                continue
        if found is not None:
            return found, "detected"
        if fallback is None:
            fallback = kit_dir
    if fallback is not None:
        return fallback, "kit_folder_absent"
    return None, "no_drive_sync_root_found"


# --------------------------------------------------------------------------- #
# Candidate discovery + verification
# --------------------------------------------------------------------------- #
MAX_CANDIDATE_SCAN_DEPTH = 6
MAX_CANDIDATE_SCAN_DIRS = 4096
_SKIP_CANDIDATE_DIRS = {
    "archive", "archives", "scratch", "09-version-history", "version-history",
    "old-versions",
}


def find_candidates(sync_dir: Path) -> list[tuple[tuple[int, int, int], Path, Path]]:
    """Find paired kit archives in a bounded Drive-sync subtree, newest first.

    Releases may be in the sync folder itself or in a nested ``runtime``
    directory. Do not follow symlinks/reparse-like links or inspect updater
    backups/staging; hitting the directory bound raises rather than claiming
    ``up_to_date`` from a partial scan.
    """
    out: list[tuple[tuple[int, int, int], Path, Path]] = []
    if not sync_dir.is_dir() or sync_dir.is_symlink():
        return out
    stack: list[tuple[Path, int]] = [(sync_dir, 0)]
    visited = 0
    while stack:
        folder, depth = stack.pop()
        visited += 1
        if visited > MAX_CANDIDATE_SCAN_DIRS:
            raise ValueError("candidate_scan_directory_limit")
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            # A partial traversal cannot establish that the selected version
            # is the newest, so fail closed rather than reporting up_to_date.
            raise OSError("candidate_scan_unreadable_directory")
        by_minor: dict[int, Path] = {}
        sha_by_minor: dict[int, Path] = {}
        child_dirs: list[Path] = []
        for path in entries:
            try:
                if path.is_symlink():
                    continue
                if path.is_dir():
                    if (depth < MAX_CANDIDATE_SCAN_DEPTH
                            and path.name.casefold() not in _SKIP_CANDIDATE_DIRS
                            and not path.name.casefold().startswith(("backup-", "failed-", ".update-staging-"))):
                        child_dirs.append(path)
                    continue
                if not path.is_file():
                    continue
            except OSError:
                raise OSError("candidate_scan_unreadable_entry")
            m = ZIP_RE.match(path.name)
            if m:
                by_minor[int(m.group(1))] = path
                continue
            match = SHA_RE.match(path.name)
            if match:
                sha_by_minor[int(match.group(1))] = path
        for minor, zpath in by_minor.items():
            spath = sha_by_minor.get(minor)
            if spath is not None:
                out.append(((11, minor, 0), zpath, spath))
        # Reverse push makes traversal order deterministic; final sort below
        # is also stable across filesystem enumeration orders.
        stack.extend((child, depth + 1) for child in reversed(child_dirs))
    out.sort(key=lambda t: (-t[0][0], -t[0][1], -t[0][2],
                            str(t[1]).casefold(), str(t[2]).casefold()))
    return out


MAX_SHA_INDEX_BYTES = 2_000_000


def parse_sha_index(path: Path) -> dict[str, str]:
    """Bounded sha256sum index; reject the entire ambiguous/invalid input."""
    entries: dict[str, str] = {}
    identities: set[str] = set()
    try:
        path = path.absolute()
        def route_identity():
            result = []
            for parent in reversed(path.parents):
                info = parent.lstat()
                if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise OSError('unsafe index route')
                result.append((info.st_dev, info.st_ino, info.st_mode))
            return tuple(result)
        def fingerprint(info):
            return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                    info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        route = route_identity()
        named = path.lstat()
        if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                or getattr(named, 'st_file_attributes', 0) & 0x400
                or not 0 < named.st_size <= MAX_SHA_INDEX_BYTES):
            return {}
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            info = os.fstat(stream.fileno())
            # Compare shared path/fd fields; Windows ctime can differ across
            # observation domains, so compare it only within each domain.
            if fingerprint(info)[:6] != fingerprint(named)[:6]:
                return {}
            raw = stream.read(MAX_SHA_INDEX_BYTES + 1)
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(info):
                return {}
        if (len(raw) != named.st_size or len(raw) > MAX_SHA_INDEX_BYTES
                or fingerprint(path.lstat()) != fingerprint(named) or route_identity() != route):
            return {}
        text = raw.decode('utf-8')
    except (OSError, UnicodeError):
        return {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = re.fullmatch(r'([0-9a-fA-F]{64}) [ *](.+)', line)
        if match is None:
            return {}
        digest, name = match.groups()
        name = name.replace('\\', '/')
        parts = name.split('/')
        if (any(not part or part in ('.', '..') or part.rstrip(' .') != part
                or ':' in part or any(ord(ch) < 32 or ord(ch) == 127 for ch in part)
                for part in parts) or name.casefold() in identities):
            return {}
        identities.add(name.casefold())
        entries[name] = digest.lower()
    return entries


MAX_UPDATE_ZIP_BYTES = 128 * 1024 * 1024
MAX_UPDATE_MEMBERS = 4096
MAX_UPDATE_MEMBER_BYTES = 32 * 1024 * 1024
MAX_UPDATE_EXPANDED_BYTES = 256 * 1024 * 1024


def verify_zip_against_index(zpath: Path, index: dict[str, str],
                             index_name: str = "SHA256-KHATTRI-SUPREME-V1.txt") -> tuple[bool, str]:
    """Stream every member of the zip and SHA-256 it against the index.

    Runs entirely in memory: nothing is written to disk until every member
    matches. Returns (ok, reason). The index file's own entry is skipped: a
    file cannot hash itself, so that one recorded digest is always stale.
    """
    if not index:
        return False, "sha_index_empty"
    # Normalise member names to the kit-root-relative form the index uses.
    def _rel(name: str) -> str:
        parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
        # The zip wraps the kit in one top-level folder; strip it if present.
        if len(parts) > 1 and parts[0] in WRAPPER_NAMES:
            parts = parts[1:]
        return "/".join(parts)

    try:
        if zpath.stat().st_size > MAX_UPDATE_ZIP_BYTES:
            return False, "zip_resource_limit"
        zf = zipfile.ZipFile(zpath)
    except (OSError, zipfile.BadZipFile):
        return False, "zip_unreadable"
    with zf:
        try:
            inventory = zf.infolist()
            if (len(inventory) > MAX_UPDATE_MEMBERS
                    or any(i.file_size > MAX_UPDATE_MEMBER_BYTES for i in inventory)
                    or sum(i.file_size for i in inventory) > MAX_UPDATE_EXPANDED_BYTES):
                return False, "zip_resource_limit"
            members = [i for i in inventory if not i.is_dir()]
        except Exception:
            return False, "zip_unreadable"
        if not members:
            return False, "zip_empty"
        # Validate all file identities before reading any payload. Hash equality
        # does not disambiguate duplicate entries or Windows extraction aliases,
        # including the skipped self-index member.
        identities: set[str] = set()
        for info in members:
            raw = info.filename.replace("\\", "/")
            parts = raw.split("/")
            name = _rel(raw)
            if (not name or raw.startswith("/") or ".." in parts
                    or any(":" in part or "\0" in part or part.rstrip(" .") != part
                           for part in parts if part not in ("", "."))):
                return False, "zip_member_identity_unsafe"
            identity = name.casefold()
            if identity in identities:
                return False, "zip_member_identity_duplicate"
            identities.add(identity)
        seen: set[str] = set()
        for info in members:
            raw_name = info.filename.replace("\\", "/")
            # Zip-slip guard: never let a member escape the staging tree.
            if raw_name.startswith("/") or ".." in Path(raw_name).parts:
                return False, f"zip_member_unsafe name={raw_name}"
            name = _rel(raw_name)
            if name == index_name:
                seen.add(name)  # self-entry: present, but its digest is stale
                continue
            want = index.get(name)
            if want is None:
                return False, f"zip_member_not_in_index name={name}"
            try:
                with zf.open(info) as fh:
                    got = _sha256_stream(fh)
            except (OSError, zipfile.BadZipFile, RuntimeError):
                return False, f"zip_member_unreadable name={name}"
            if got != want:
                return False, f"zip_member_hash_mismatch name={name}"
            seen.add(name)
        # The index must not promise files the zip does not carry.
        missing = [n for n in index if n not in seen and n != index_name]
        if missing:
            return False, f"zip_missing_indexed_files count={len(missing)}"
    return True, "all_members_verified"


def extract_zip(zpath: Path, dest: Path) -> tuple[bool, str]:
    try:
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(dest)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        return False, f"extract_failed err={type(exc).__name__}"
    return True, "extracted"


# --------------------------------------------------------------------------- #
# v11.16: signature-bundle preservation + old-backup archiving
# --------------------------------------------------------------------------- #
def _snapshot_signature_bundle(kit_root: Path) -> dict[str, str]:
    """SHA-256 of each present bundle file. Missing/unsafe files are skipped."""
    out: dict[str, str] = {}
    base = kit_root / SIGNATURE_BUNDLE_DIR
    for name in SIGNATURE_BUNDLE_FILES:
        target = base / name
        try:
            if target.is_symlink() or not target.is_file():
                continue
            if target.stat().st_size > MAX_SIGNATURE_FILE_BYTES:
                continue
            out[name] = _sha256_file(target)
        except OSError:
            continue
    return out


def _copy_signature_bundle_into(src_root: Path, dst_root: Path) -> list[str]:
    """Copy bundle files src_root -> dst_root (same relative path). Local only."""
    copied: list[str] = []
    for name in SIGNATURE_BUNDLE_FILES:
        src = src_root / SIGNATURE_BUNDLE_DIR / name
        try:
            if src.is_symlink() or not src.is_file():
                continue
            if src.stat().st_size > MAX_SIGNATURE_FILE_BYTES:
                continue
            dst = dst_root / SIGNATURE_BUNDLE_DIR / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            copied.append(name)
        except OSError:
            continue
    return copied


def _ensure_signature_bundle_live(kit_root: Path, pre: dict[str, str],
                                 fallback_roots: list[Path]) -> tuple[str, dict[str, str], list[str]]:
    """Verify the live bundle matches the pre-swap snapshot.

    A file that vanished (or changed) is restored from the first fallback
    root carrying the pre-swap bytes (verified by hash before restore).
    Returns (state, post_snapshot, notes). Never raises.
    """
    notes: list[str] = []
    if not pre:
        post = _snapshot_signature_bundle(kit_root)
        return ("absent_noop", post, ["signature_bundle_absent_noop"])
    base = kit_root / SIGNATURE_BUNDLE_DIR
    restored: list[str] = []
    for name, want in pre.items():
        live = base / name
        try:
            live_ok = (not live.is_symlink() and live.is_file()
                       and _sha256_file(live) == want)
        except OSError:
            live_ok = False
        if live_ok:
            continue
        done = False
        for fb in fallback_roots:
            cand = fb / SIGNATURE_BUNDLE_DIR / name
            try:
                if cand.is_symlink() or not cand.is_file():
                    continue
                if _sha256_file(cand) != want:
                    continue
                base.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cand, live)
                restored.append(name)
                done = True
                break
            except OSError:
                continue
        if not done:
            notes.append(f"signature_file_unrestorable:{name}")
    post = _snapshot_signature_bundle(kit_root)
    if notes:
        state = "preserved_partial"
    elif restored:
        state = "restored"
        notes.append(f"signature_restored={sorted(restored)}")
    else:
        state = "preserved"
        notes.append("signature_preserved_byte_identical")
    return (state, post, notes)


def _write_signature_receipt(runtime_dir: Path, *, event: str, version: str,
                             pre: dict[str, str], post: dict[str, str],
                             state: str, notes: list[str]) -> None:
    """Receipt carries hashes only — never key material (RULE 10)."""
    _write_json_atomic(runtime_dir / SIGNATURE_RECEIPT_NAME, {
        "schema": SIGNATURE_RECEIPT_SCHEMA,
        "event": event,
        "version": version,
        "checked_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": state,
        "files": sorted(pre.keys()),
        "pre_sha256": dict(sorted(pre.items())),
        "post_sha256": dict(sorted(post.items())),
        "notes": list(notes[-4:]),
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    })


def archive_old_backups(runtime_dir: Path, keep: int = ARCHIVE_KEEP_LIVE) -> dict:
    """Move older ``backup-*`` dirs into ``runtime/archive/`` (rename only).

    Newest ``keep`` stay live. ``failed-*`` parks, symlinks, files and stray
    dirs are never touched. Nothing is ever deleted. Returns the receipt dict
    (also written to ``runtime/ARCHIVE-OLD-VERSIONS.json``). Never raises.
    """
    receipt: dict = {
        "schema": ARCHIVE_RECEIPT_SCHEMA,
        "archived_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "keep_live": keep,
        "kept": [],
        "archived": [],
        "skipped": [],
        "deleted": [],
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    }
    try:
        backups = sorted((p for p in runtime_dir.iterdir()
                          if p.is_dir() and not p.is_symlink()
                          and p.name.startswith("backup-")),
                         key=lambda p: p.name)
    except OSError:
        receipt["skipped"].append("runtime_unreadable")
        return receipt
    if keep < 1:
        keep = 1
    live = backups[-keep:]
    stale = backups[:-keep] if len(backups) > keep else []
    receipt["kept"] = [p.name for p in live]
    if not stale:
        _write_json_atomic(runtime_dir / ARCHIVE_RECEIPT_NAME, receipt)
        return receipt
    dest_root = runtime_dir / ARCHIVE_DIRNAME
    try:
        dest_root.mkdir(parents=True, exist_ok=True)
    except OSError:
        receipt["skipped"].append("archive_dir_unwritable")
        for p in stale:
            receipt["skipped"].append(p.name)
        _write_json_atomic(runtime_dir / ARCHIVE_RECEIPT_NAME, receipt)
        return receipt
    for src in stale:
        dest = dest_root / src.name
        try:
            if dest.exists() or dest.is_symlink():
                receipt["skipped"].append(src.name + ":exists_in_archive")
                continue
            os.rename(src, dest)
            receipt["archived"].append(src.name)
        except OSError:
            receipt["skipped"].append(src.name + ":rename_failed")
    _write_json_atomic(runtime_dir / ARCHIVE_RECEIPT_NAME, receipt)
    return receipt


# --------------------------------------------------------------------------- #
# Swap + rollback
# --------------------------------------------------------------------------- #
def _is_preserved_app_rel(rel: str) -> bool:
    low = rel.lower()
    if rel in PRESERVE_APP or rel.startswith(PRESERVE_APP_PREFIXES):
        return True
    if any(low.endswith(sfx) for sfx in PRESERVE_SUFFIXES):
        return True
    if low.endswith(".flag"):
        return True
    return False


def _collect_preserved_app_files(app_dir: Path) -> list[Path]:
    """Absolute paths of secret-bearing files currently under app/."""
    out: list[Path] = []
    if not app_dir.is_dir():
        return out
    for path in app_dir.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(app_dir).as_posix()
        if _is_preserved_app_rel(rel):
            out.append(path)
    return out


def _replaceable_root_items(staged_root: Path) -> list[str]:
    """Top-level names in the staged kit that replace the live kit."""
    items: list[str] = []
    if not staged_root.is_dir():
        return items
    for entry in staged_root.iterdir():
        name = entry.name
        if name in PRESERVE_ROOT:
            continue
        if entry.is_dir():
            if name == "app":
                items.append(name)
            continue
        if name in REPLACE_ROOT_FILES or name.endswith(REPLACE_ROOT_SUFFIXES):
            items.append(name)
    return items


def _check_kit(kit_root: Path) -> tuple[int, list[str]]:
    """Run the kit's own version check without importing a possibly-stale copy."""
    script = kit_root / "app" / "scripts" / "kit_version.py"
    if not script.is_file():
        return 1, ["KIT_VERSION_SCRIPT_MISSING"]
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_auto_updater_kit_version", script)
        if spec is None or spec.loader is None:
            return 1, ["KIT_VERSION_SCRIPT_UNLOADABLE"]
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.check_kit(kit_root)
    except Exception as exc:  # noqa: BLE001 - a failed check must roll back, not crash
        return 1, [f"KIT_VERSION_CHECK_FAILED err={type(exc).__name__}"]


_LEGACY_ROLLBACK_INPUTS = ("ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json")
_LEGACY_HALT_NAMES = ("STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
                      "ROLLBACK-REQUESTED", "CUTOVER-JOURNAL.json", "RESTART-FOR-UPDATE.flag", *_LEGACY_ROLLBACK_INPUTS)


def _rollback_input_stamp(path: Path) -> tuple[int, ...] | None:
    """Identity of an optional fixture control; never open or follow it."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("rollback_input_not_plain")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _legacy_route_hold(*routes: Path, require_existing: bool = False) -> str | None:
    try:
        for value in routes:
            path = value.absolute()
            resolved = path.resolve(strict=require_existing)
            if any(_core_live_slot(p) for route in (path, resolved) for p in (route, *route.parents)):
                return "legacy_write_forbidden_in_core_live"
            if path != resolved:
                return "legacy_rehearsal_route_ambiguous"
            if require_existing:
                info = path.lstat()
                if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    return "legacy_rehearsal_route_ambiguous"
    except (OSError, RuntimeError, ValueError):
        return "legacy_rehearsal_route_unconfirmed"
    return None


def _legacy_write_hold(kit_root: Path, runtime_dir: Path, *extra: Path,
                       rollback: bool = False) -> str | None:
    """Block live-slot and halt-state changes even in imported test helpers."""
    if os.name != "posix":
        return "legacy_rehearsal_requires_posix"
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        return "stop_requested"
    if reason := _legacy_route_hold(kit_root, runtime_dir, *extra):
        return reason
    try:
        folders = (kit_root, kit_root / "app", runtime_dir, *(p for root in extra for p in (root, root / "app")))
        for folder in folders:
            try:
                info = folder.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return "legacy_rehearsal_route_ambiguous"
            for name in _LEGACY_HALT_NAMES:
                if rollback and folder == runtime_dir and name in _LEGACY_ROLLBACK_INPUTS:
                    # Only a plain marker in the designated fixture runtime is
                    # an input to the rehearsal. It never conveys authority.
                    _rollback_input_stamp(folder / name)
                    continue
                try:
                    (folder / name).lstat()
                except FileNotFoundError:
                    continue
                return "stop_or_recovery_pending"
    except (OSError, RuntimeError, ValueError):
        return "legacy_rehearsal_route_unconfirmed"
    return None


def apply_update(kit_root: Path, runtime_dir: Path, staged_root: Path,
                 new_version: str) -> tuple[bool, str, Path | None]:
    """Exercise the legacy swap in a disposable fixture, never in CORE-LIVE."""
    if reason := _legacy_write_hold(kit_root, runtime_dir, staged_root):
        return False, reason, None
    backup_dir = runtime_dir / f"backup-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    try:
        backup_dir.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        return False, f"backup_dir_unwritable err={type(exc).__name__}", None

    # v11.16: hash the verified Owner signature bundle BEFORE anything moves.
    sig_pre = _snapshot_signature_bundle(kit_root)

    app_dir = kit_root / "app"
    preserved = _collect_preserved_app_files(app_dir)

    # 1. Move every replaceable live item into the backup (rename = atomic).
    moved: list[str] = []
    try:
        for name in _replaceable_root_items(staged_root):
            src = kit_root / name
            if src.exists() or src.is_symlink():
                os.rename(src, backup_dir / name)
                moved.append(name)
    except OSError as exc:
        # Roll the partial move back before giving up.
        for name in reversed(moved):
            try:
                os.rename(backup_dir / name, kit_root / name)
            except OSError:
                pass
        return False, f"backup_move_failed err={type(exc).__name__}", backup_dir

    # 2. Move the staged items into place.
    placed: list[str] = []
    try:
        for name in _replaceable_root_items(staged_root):
            os.rename(staged_root / name, kit_root / name)
            placed.append(name)
    except OSError as exc:
        # Roll back: remove what was placed, restore the backup.
        for name in reversed(placed):
            try:
                target = kit_root / name
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
            except OSError:
                pass
        for name in reversed(moved):
            try:
                os.rename(backup_dir / name, kit_root / name)
            except OSError:
                pass
        return False, f"swap_failed err={type(exc).__name__}", backup_dir

    # 3. Restore secret-bearing app/ files the new kit does not ship.
    restored = 0
    for old_path in preserved:
        rel = old_path.relative_to(app_dir)
        new_path = app_dir / rel
        backup_path = backup_dir / "app" / rel
        if new_path.exists() or not backup_path.is_file():
            continue
        try:
            new_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(backup_path, new_path)
            restored += 1
        except OSError:
            pass

    # 4. Post-swap self-check on the LIVE kit. Failure => automatic rollback.
    rc, notes = _check_kit(kit_root)
    if rc != 0:
        for name in reversed(placed):
            try:
                target = kit_root / name
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
            except OSError:
                pass
        for name in reversed(moved):
            try:
                os.rename(backup_dir / name, kit_root / name)
            except OSError:
                pass
        return False, f"post_update_self_check_failed notes={notes[:3]}", backup_dir

    # 5. v11.16: the verified Owner signature bundle survives the swap with no
    # re-run. A copy rides in the backup (rollback/disaster fallback); the
    # live bundle is verified byte-identical to the pre-swap snapshot and a
    # hash-only receipt is written. Best effort — never fails the update.
    sig_state, sig_post, sig_notes = ("absent_noop", {}, ["signature_bundle_absent_noop"])
    try:
        if sig_pre:
            _copy_signature_bundle_into(kit_root, backup_dir)
        sig_state, sig_post, sig_notes = _ensure_signature_bundle_live(
            kit_root, sig_pre, [backup_dir])
        _write_signature_receipt(runtime_dir, event="auto_update",
                                 version=new_version, pre=sig_pre,
                                 post=sig_post, state=sig_state,
                                 notes=sig_notes)
    except Exception:  # noqa: BLE001 - preservation must never break updates
        sig_state, sig_notes = "preserved_partial", ["signature_receipt_error"]

    return True, (f"swapped items={placed} preserved_restored={restored} "
                  f"signature={sig_state}"), backup_dir


def _write_json_atomic(path: Path, payload: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _verified_backups_newest_first(runtime_dir: Path) -> list[tuple[Path, str]]:
    try:
        dirs = sorted((p for p in runtime_dir.iterdir()
                       if p.is_dir() and not p.is_symlink() and p.name.startswith("backup-")),
                      reverse=True)
    except OSError:
        return []
    out: list[tuple[Path, str]] = []
    for d in dirs:
        rc, _notes = _check_kit(d)
        if rc != 0:
            continue
        manifest = _read_json(d / "VERSION.json")
        out.append((d, str((manifest or {}).get("version", "?"))))
    return out


_OWNERSHIP_FILES = (
    "1-START-LIVE-24X7-CORE-V11.cmd", "10-KEEPALIVE.cmd", "3-INSTALL-WINDOWS-AUTOSTART.cmd",
    "6-START-KEEP-AWAKE.cmd", "8-MIRROR-RUNTIME-TO-DRIVE.cmd", "9-APPLY-PENDING-UPDATE.cmd",
    "app/scripts/core_supervisor.py", "app/scripts/boot_preflight.py",
)


def _same_owned_boot(live: Path, backup: Path) -> bool:
    try:
        for rel in _OWNERSHIP_FILES:
            a, b = live / rel, backup / rel
            for path in (a, b):
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                        or not 0 < info.st_size <= 128 * 1024):
                    return False
            if _sha256_file(a) != _sha256_file(b):
                return False
        return True
    except OSError:
        return False


def rollback_once(kit_root: Path, runtime_dir: Path, *, require_owned_boot: bool = False) -> tuple[int, list[str]]:
    """Restore the newest verified backup inside a disposable legacy fixture.

    The live code is parked in ``runtime/failed-<ver>-<ts>/`` (renamed, never
    deleted); the backup's items are renamed live; live Owner secrets
    (``.secure/``, tokens, flags, keys) OVERWRITE the backup's older copies
    because the live ones are current. A post-swap self-check gates the
    fixture commit before any such overlay. On a handled failure, compensate
    the renames without deleting or replacing an unexpected entry. A failed
    compensation leaves the copies where they are and requires stopped review.
    This is not recoverable across arbitrary process or power loss.
    Only the original plain runtime rollback inputs may be consumed, on
    fixture success. A stop before the success overlay restores both copies
    when possible, without consuming recovery inputs or signalling restart.
    """
    if reason := _legacy_write_hold(kit_root, runtime_dir, rollback=True):
        return 2, [f"AUTO_ROLLBACK_REFUSED reason={reason}"]

    def recovery_inputs() -> dict[str, tuple[int, ...] | None]:
        return {name: _rollback_input_stamp(runtime_dir / name) for name in _LEGACY_ROLLBACK_INPUTS}

    try:
        original_inputs = recovery_inputs()
    except (OSError, ValueError):
        return 2, ["AUTO_ROLLBACK_REFUSED reason=rollback_inputs_unverified"]

    def recovery_hold(*extra: Path) -> str | None:
        if reason := _legacy_write_hold(kit_root, runtime_dir, *extra, rollback=True):
            return reason
        try:
            if recovery_inputs() != original_inputs:
                return "rollback_inputs_changed"
        except (OSError, ValueError):
            return "rollback_inputs_unverified"
        return None

    notes: list[str] = []
    live_manifest = _read_json(kit_root / "VERSION.json")
    live_ver = str((live_manifest or {}).get("version", "?"))
    candidates = _verified_backups_newest_first(runtime_dir)
    if not candidates:
        return 1, ["AUTO_ROLLBACK_REFUSED reason=no_verified_backup"]
    backup_dir, backup_ver = candidates[0]
    if reason := recovery_hold(backup_dir):
        return 2, [f"AUTO_ROLLBACK_REFUSED reason={reason}"]
    if require_owned_boot and not _same_owned_boot(kit_root, backup_dir):
        # The existing tasks still point to these launchers after a swap.
        # Never put legacy detached-process startup back under a live task.
        return 2, ["AUTO_ROLLBACK_REFUSED reason=backup_ownership_contract_changed"]
    notes.append(f"AUTO_ROLLBACK_SOURCE backup={backup_dir.name} version={backup_ver}")

    live_app = kit_root / "app"
    preserved_live = _collect_preserved_app_files(live_app)
    sig_pre = _snapshot_signature_bundle(kit_root)
    if reason := recovery_hold(backup_dir):
        return 2, notes + [f"AUTO_ROLLBACK_REFUSED reason={reason}"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_version = live_ver if len(live_ver) <= 32 and VERSION_RE.fullmatch(live_ver) else "unknown"
    park_dir = runtime_dir / f"failed-{safe_version}-{stamp}"
    try:
        park_dir.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        return 1, notes + [f"AUTO_ROLLBACK_REFUSED reason=park_dir_unwritable err={type(exc).__name__}"]

    parked: list[str] = []
    placed: list[str] = []

    def move_to_empty(source: Path, target: Path) -> None:
        # Disposable stopped fixture only; this is not atomic no-replace
        # against a foreign writer and cannot implement a live swap.
        try:
            target.lstat()
        except FileNotFoundError:
            os.rename(source, target)
            return
        raise FileExistsError("fixture destination already exists")

    def compensate() -> str:
        # STOP permits preserving the original fixture, not moving a copy
        # through an ambiguous path to make the rehearsal look restored.
        if _legacy_route_hold(kit_root, runtime_dir, backup_dir, park_dir, require_existing=True):
            return "compensation_unverified_keep_stopped"
        incomplete = False
        for names, source, target in ((placed, kit_root, backup_dir), (parked, park_dir, kit_root)):
            for name in reversed(names):
                try:
                    move_to_empty(source / name, target / name)
                except OSError:
                    incomplete = True  # Leave every conflicting copy untouched.
        return "compensation_incomplete_keep_stopped" if incomplete else "fixture_state_restored"

    def stop_after_move() -> tuple[int, list[str]] | None:
        # A stop in app/ can have moved with the parked directory.
        if reason := recovery_hold(backup_dir, park_dir):
            return 2, notes + [f"AUTO_ROLLBACK_REFUSED reason={reason} {compensate()}"]
        return None

    # 1. Park the fixture's existing replaceable files.
    try:
        for name in _replaceable_root_items(kit_root):
            move_to_empty(kit_root / name, park_dir / name)
            parked.append(name)
    except OSError as exc:
        return 1, notes + [f"AUTO_ROLLBACK_FAILED reason=park_move_failed err={type(exc).__name__} {compensate()}"]
    if held := stop_after_move():
        return held

    # 2. Place the backup's items. A failed handoff must put them back, not
    # delete them as if they were expendable staging files.
    try:
        for name in _replaceable_root_items(backup_dir):
            move_to_empty(backup_dir / name, kit_root / name)
            placed.append(name)
    except OSError as exc:
        return 1, notes + [f"AUTO_ROLLBACK_FAILED reason=swap_failed err={type(exc).__name__} {compensate()}"]
    if held := stop_after_move():
        return held

    # 3. Before any legacy copy overlays, validate the candidate code. This
    # check uses the shipped files, not the fixture's local secret material.
    rc, check_notes = _check_kit(kit_root)
    if held := stop_after_move():
        return held
    if rc != 0:
        return 1, notes + [f"AUTO_ROLLBACK_FAILED reason=self_check_failed notes={check_notes[:3]} {compensate()}"]

    # 4. Legacy success-only overlay: current fixture inputs win.
    restored = 0
    for old_path in preserved_live:
        try:
            rel = old_path.relative_to(live_app)
        except ValueError:
            continue
        src = park_dir / "app" / rel
        dst = live_app / rel
        if not src.is_file() or src.is_symlink():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            restored += 1
        except OSError:
            pass

    try:
        if sig_pre:
            _copy_signature_bundle_into(kit_root, park_dir)
        sig_state, sig_post, sig_notes = _ensure_signature_bundle_live(
            kit_root, sig_pre, [park_dir, backup_dir])
        _write_signature_receipt(runtime_dir, event="rollback",
                                 version=backup_ver, pre=sig_pre,
                                 post=sig_post, state=sig_state,
                                 notes=sig_notes)
    except Exception:  # noqa: BLE001 - preservation must never break rollback
        sig_state = "preserved_partial"

    # Once the fixture overlay has run, don't move the altered candidate back
    # over the verified backup. Keep both copies stopped if a new hold appears.
    if reason := recovery_hold(backup_dir, park_dir):
        return 2, notes + [f"AUTO_ROLLBACK_REFUSED reason={reason} after_overlay_keep_stopped"]
    try:
        with (runtime_dir / "RESTART-FOR-UPDATE.flag").open("x", encoding="utf-8") as stream:
            stream.write(f"rollback {live_ver} -> {backup_ver}\n")
    except OSError:
        return 2, notes + ["AUTO_ROLLBACK_REFUSED reason=restart_signal_unverified_keep_stopped"]
    try:
        if recovery_inputs() != original_inputs:
            return 2, notes + ["AUTO_ROLLBACK_REFUSED reason=rollback_inputs_changed_keep_stopped"]
        for name, original in original_inputs.items():
            if original is None:
                continue
            marker = runtime_dir / name
            if _rollback_input_stamp(marker) != original:
                return 2, notes + ["AUTO_ROLLBACK_REFUSED reason=rollback_inputs_changed_keep_stopped"]
            marker.unlink()  # Only the unchanged input to this disposable fixture.
    except (OSError, ValueError):
        return 2, notes + ["AUTO_ROLLBACK_REFUSED reason=rollback_inputs_unverified_keep_stopped"]

    rolled_utc = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    _write_json_atomic(runtime_dir / "ROLLBACK-APPLIED.json", {
        "schema": "KHATTRI_ROLLBACK_APPLIED_V1",
        "from_version": live_ver,
        "to_version": backup_ver,
        "applied_utc": rolled_utc,
        "backup_dir": str(backup_dir),
        "parked_dir": str(park_dir),
        "preserved_restored": restored,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    })
    notes.append(f"AUTO_ROLLBACK_APPLIED from={live_ver} to={backup_ver} "
                 f"parked={park_dir.name} preserved_restored={restored} "
                 f"signature={sig_state}")
    return 0, notes


def check_once(kit_root: Path, runtime_dir: Path, sync_dir: Path | None,
               *, dry_run: bool = False) -> tuple[int, list[str]]:
    """Exercise one legacy pass in a disposable test fixture."""
    if not dry_run and (reason := _legacy_write_hold(kit_root, runtime_dir)):
        return 2, [f"AUTO_UPDATE_REFUSED reason={reason}"]
    notes: list[str] = []
    manifest = _read_json(kit_root / "VERSION.json")
    current = _parse_version(manifest.get("version")) if manifest else None
    if current is None:
        return 1, ["AUTO_UPDATE_REFUSED reason=current_version_unreadable"]
    current_str = str(manifest.get("version"))
    notes.append(f"AUTO_UPDATE_CURRENT version={current_str}")

    if sync_dir is None or not sync_dir.is_dir():
        return 2, notes + [f"AUTO_UPDATE_NO_SYNC_DIR path={_diag_path(sync_dir)}"]

    candidates = find_candidates(sync_dir)
    if not candidates:
        return 2, notes + ["AUTO_UPDATE_NO_CANDIDATE"]

    newer = [item for item in candidates if _cmp(item[0], current) > 0]
    if newer:
        newest_version = newer[0][0]
        same_version = [item for item in newer if item[0] == newest_version]
        try:
            identities = {
                (_sha256_file(zip_path), _sha256_file(index_path))
                for _, zip_path, index_path in same_version
            }
        except OSError:
            return 1, notes + ["AUTO_UPDATE_REFUSED reason=candidate_identity_unreadable"]
        if len(identities) != 1:
            locations = [str(zip_path) for _, zip_path, _ in same_version]
            return 1, notes + [
                "AUTO_UPDATE_REFUSED reason=conflicting_same_version_candidates "
                f"version={newest_version} locations={json.dumps(locations, ensure_ascii=True)}"
            ]

    # Newest candidate strictly newer than the running kit. Zero-byte zips
    # (Drive placeholders mid-sync) are skipped, never chosen, so a newer
    # but not-yet-downloaded zip cannot shadow an older ready one.
    chosen = None
    for version, zpath, spath in candidates:
        if _cmp(version, current) <= 0:
            continue
        try:
            if zpath.stat().st_size == 0:
                notes.append(f"AUTO_UPDATE_SKIPPED_ZERO_BYTE zip={zpath.name}")
                continue
        except OSError:
            notes.append(f"AUTO_UPDATE_SKIPPED_UNREADABLE zip={zpath.name}")
            continue
        chosen = (version, zpath, spath)
        break
    if chosen is None:
        newest = candidates[0][0]
        return 2, notes + [f"AUTO_UPDATE_UP_TO_DATE newest={newest} current={current_str}"]

    version, zpath, spath = chosen
    notes.append(f"AUTO_UPDATE_CANDIDATE zip={_diag_path(zpath)} version={version}")

    index = parse_sha_index(spath)
    ok, reason = verify_zip_against_index(zpath, index)
    if not ok:
        return 1, notes + [f"AUTO_UPDATE_REFUSED reason=zip_verification_failed detail={reason}"]
    notes.append("AUTO_UPDATE_ZIP_VERIFIED all_members_sha256_match")

    if dry_run:
        return 0, notes + ["AUTO_UPDATE_DRY_RUN would_update"]

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    staging = runtime_dir / f".update-staging-{stamp}"
    ok, reason = extract_zip(zpath, staging)
    if not ok:
        return 1, notes + [f"AUTO_UPDATE_REFUSED reason={reason}"]

    # The zip wraps the kit in one top-level folder; find VERSION.json inside.
    staged_root = staging
    if not (staged_root / "VERSION.json").is_file():
        inner = [p for p in staging.iterdir() if p.is_dir()]
        if len(inner) == 1 and (inner[0] / "VERSION.json").is_file():
            staged_root = inner[0]
        else:
            shutil.rmtree(staging, ignore_errors=True)
            return 1, notes + ["AUTO_UPDATE_REFUSED reason=staged_version_json_missing"]

    staged_manifest = _read_json(staged_root / "VERSION.json")
    staged_version = _parse_version(staged_manifest.get("version")) if staged_manifest else None
    if staged_version is None or _cmp(staged_version, current) <= 0:
        shutil.rmtree(staging, ignore_errors=True)
        return 1, notes + [
            f"AUTO_UPDATE_REFUSED reason=staged_not_newer staged={staged_manifest.get('version') if staged_manifest else None} current={current_str}"]

    rc, check_notes = _check_kit(staged_root)
    if rc != 0:
        shutil.rmtree(staging, ignore_errors=True)
        return 1, notes + [f"AUTO_UPDATE_REFUSED reason=staged_self_check_failed notes={check_notes[:3]}"]
    notes.append(f"AUTO_UPDATE_STAGED_OK version={staged_manifest.get('version')}")

    ok, reason, backup_dir = apply_update(kit_root, runtime_dir, staged_root,
                                          str(staged_manifest.get("version")))
    shutil.rmtree(staging, ignore_errors=True)
    if not ok:
        return 1, notes + [f"AUTO_UPDATE_FAILED reason={reason} backup={_diag_path(backup_dir)}"]

    new_version = str(staged_manifest.get("version"))
    applied_utc = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    _write_json_atomic(runtime_dir / "AUTO-UPDATE-APPLIED.json", {
        "schema": SCHEMA,
        "from_version": current_str,
        "to_version": new_version,
        "applied_utc": applied_utc,
        "backup_dir": str(backup_dir),
        "zip": zpath.name,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    })
    # Legacy fixture boot marker. It does not make the swap crash-safe.
    _write_json_atomic(runtime_dir / "UPDATE-HEALTH-REQUIRED.json", {
        "schema": "KHATTRI_UPDATE_HEALTH_REQUIRED_V1",
        "to_version": new_version,
        "from_version": current_str,
        "backup_dir": str(backup_dir),
        "applied_utc": applied_utc,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    })
    # Watchdog hook: the worker polls for this flag and restarts with new code.
    try:
        (runtime_dir / "RESTART-FOR-UPDATE.flag").write_text(
            f"auto_update {current_str} -> {new_version}\n", encoding="utf-8")
    except OSError:
        pass
    notes.append(f"AUTO_UPDATE_APPLIED from={current_str} to={new_version} backup={_diag_path(backup_dir)}")
    try:
        archive_receipt = archive_old_backups(runtime_dir)
        notes.append(f"AUTO_UPDATE_ARCHIVED kept={len(archive_receipt.get('kept', []))} "
                     f"archived={len(archive_receipt.get('archived', []))}")
    except Exception:  # noqa: BLE001 - archiving never fails an applied update
        notes.append("AUTO_UPDATE_ARCHIVED skipped=archiver_error")
    return 0, notes


STATUS_NAME = "auto-updater-status.json"
STATUS_SCHEMA = "KHATTRI_AUTO_UPDATER_STATUS_V1"


def _read_status(runtime_dir: Path) -> dict | None:
    return _read_json(runtime_dir / STATUS_NAME)


def _decision_from_notes(rc: int, notes: list[str]) -> str:
    joined = " ".join(notes)
    if "AUTO_UPDATE_APPLIED" in joined:
        return "applied"
    if "AUTO_ROLLBACK_APPLIED" in joined:
        return "rolled_back"
    if "AUTO_UPDATE_DRY_RUN" in joined:
        return "dry_run_would_update"
    if "AUTO_UPDATE_UP_TO_DATE" in joined:
        return "up_to_date"
    if "AUTO_UPDATE_NO_SYNC_DIR" in joined:
        return "no_sync_dir"
    if "AUTO_UPDATE_NO_CANDIDATE" in joined:
        return "no_candidate"
    if "AUTO_UPDATE_FAILED" in joined:
        return "apply_failed"
    if "AUTO_UPDATE_REFUSED" in joined or "AUTO_ROLLBACK_REFUSED" in joined:
        return "refused"
    if "AUTO_UPDATE_WATCH_PASS_CRASHED" in joined:
        return "pass_crashed"
    return "error" if rc == 1 else "idle"


def _build_status(*, mode: str, kit_root: Path, runtime_dir: Path,
                  sync_dir: Path | None, detect_reason: str,
                  rc: int, notes: list[str]) -> dict:
    manifest = _read_json(kit_root / "VERSION.json")
    current = str((manifest or {}).get("version", "?"))
    prev = _read_status(runtime_dir) or {}
    try:
        prev_failures = int(prev.get("consecutive_failures", 0))
    except (TypeError, ValueError):
        prev_failures = 0
    decision = _decision_from_notes(rc, notes)
    failures = prev_failures + 1 if decision in (
        "refused", "apply_failed", "pass_crashed") else 0
    applied = _read_json(runtime_dir / "AUTO-UPDATE-APPLIED.json") or {}
    return {
        "schema": STATUS_SCHEMA,
        "updated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "mode": mode,
        "current_version": current,
        "sync_dir": str(sync_dir) if sync_dir is not None else None,
        "detect_reason": detect_reason,
        "decision": decision,
        "consecutive_failures": failures,
        "candidates_seen": [],
        "notes_tail": notes[-6:],
        "last_applied": {
            "from_version": applied.get("from_version"),
            "to_version": applied.get("to_version"),
            "applied_utc": applied.get("applied_utc"),
        } if applied else None,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bridge auto-updater for the v11 laptop kit.")
    parser.add_argument("--kit-root", default=".",
                        help="Kit root (contains VERSION.json and app/)")
    parser.add_argument("--runtime", default="runtime",
                        help="Runtime folder (backups, markers, staging)")
    parser.add_argument("--sync-dir", default=None,
                        help="Optional exact match against the already-bound V1 core feed")
    parser.add_argument("--once", action="store_true", help="Reserved apply flag; cutover is on HOLD")
    parser.add_argument("--dry-run", action="store_true",
                        help="Reserved legacy flag; use kit_version --review-v1-home for a pinned review")
    parser.add_argument("--watch", action="store_true", help="Loop forever")
    parser.add_argument("--interval", type=int, default=300,
                        help="Seconds between passes in --watch mode")
    parser.add_argument("--rollback", action="store_true",
                        help="Reserved legacy flag; rollback is on HOLD")
    return parser.parse_args(argv)


def _core_live_slot(root: Path) -> bool:
    parts = tuple(p.casefold() for p in root.parts)
    return (root.is_absolute() and not root.drive.startswith("\\\\") and ".." not in parts
            and parts[-3:-1] == ("khattri-supreme-v1", "core-live")
            and parts[-1] in {name.casefold() for name in WRAPPER_NAMES})


def _load_v1_watch_observer(kit_root: Path):
    # A source directory, ZIP or saved status can't select Python to execute.
    # Only the already-running installed updater's own plain local sibling.
    script = kit_root / "app" / "scripts" / "auto_updater.py"
    if Path(__file__).resolve(strict=True) != script:
        raise ValueError("watch_observer_source_mismatch")

    def plain(info, kind):
        return kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400

    def identity(info, *, cross_view=False):
        if not plain(info, stat.S_ISREG) or info.st_nlink != 1:
            raise ValueError("watch_observer_file_invalid")
        stamp = info.st_ctime_ns
        if cross_view and hasattr(info, "st_file_attributes"):
            stamp = getattr(info, "st_birthtime_ns", stamp)
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, stamp

    if not all(plain(p.lstat(), stat.S_ISDIR) for p in reversed(script.parents)):
        raise ValueError("watch_observer_route_invalid")
    path = script.with_name("laptop_runtime_mirror.py")
    info = path.lstat()
    before = identity(info)
    limit = 256 * 1024
    if not 0 < info.st_size <= limit:
        raise ValueError("watch_observer_file_invalid")
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if identity(opened, cross_view=True) != identity(info, cross_view=True):
            raise ValueError("watch_observer_file_changed")
        raw = stream.read(limit + 1)
        if identity(os.fstat(stream.fileno())) != identity(opened):
            raise ValueError("watch_observer_file_changed")
    if len(raw) != info.st_size or before != identity(path.lstat()):
        raise ValueError("watch_observer_file_changed")
    module = ModuleType("_installed_v1_watch_observer")
    module.__file__ = str(path)
    exec(compile(raw, str(path), "exec"), module.__dict__)
    return module


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.rollback:
        print("AUTO_ROLLBACK_REFUSED reason=crash_safe_stopped_recovery_required", flush=True)
        return 2
    if not args.watch or args.once:
        print("AUTO_UPDATE_REFUSED reason=separately_reviewed_v1_cutover_required", flush=True)
        return 2
    if os.name == "nt":
        from runpy import run_path

        try:
            allowed = run_path(str(Path(__file__).resolve().with_name("boot_preflight.py")))["in_owned_job"]("KHATTRI-AUTO-UPDATER")
        except (OSError, KeyError, RuntimeError, SyntaxError):
            allowed = False
        if not allowed:
            return 2

    for label, raw in (("kit-root", args.kit_root), ("runtime", args.runtime),
                       ("sync-dir", args.sync_dir)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"AUTO_UPDATE_REFUSED reason={problem} arg={label}", flush=True)
                return 2

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    requested_root = kit_root.absolute()
    # Resolve only the existing physical CORE-LIVE route. Watch mode must
    # not fall back to the legacy scanner or swap on any platform.
    runtime_dir = Path(clean_path_arg(args.runtime)).expanduser()
    explicit = Path(clean_path_arg(args.sync_dir)).expanduser() if args.sync_dir else None
    try:
        if not _core_live_slot(requested_root):
            raise ValueError("unreviewed_watch_root")
        kit_root = requested_root.resolve(strict=True)
        if not _core_live_slot(kit_root) or kit_root.parent != requested_root.parent:
            raise ValueError("unreviewed_watch_root")
        requested_runtime = runtime_dir if runtime_dir.is_absolute() else requested_root / runtime_dir
        if requested_runtime not in (requested_root / "runtime", kit_root / "runtime"):
            raise ValueError("unreviewed_watch_runtime")
        runtime_dir = kit_root / "runtime"
        observer = _load_v1_watch_observer(kit_root)
    except (OSError, ValueError, RuntimeError, SyntaxError):
        print("AUTO_UPDATE_REFUSED reason=v1_watch_route_unconfirmed", flush=True)
        return 2

    def v1_route_current() -> bool:
        try:
            return (observer._physical_kit_root(requested_root) == kit_root
                    and observer._plain_local_info(runtime_dir.lstat(), stat.S_ISDIR))
        except OSError:
            return False

    print(f"AUTO_UPDATE_WATCH_ACTIVE schema={SCHEMA} interval={args.interval}s", flush=True)
    while True:
        if not v1_route_current():
            print("AUTO_UPDATE_REFUSED reason=v1_watch_route_unconfirmed", flush=True)
            return 2
        # Retry a refused observation, never an apply. A torn sync or missing
        # release pin cannot lead to discovery outside the bound route.
        try:
            sync_dir, reason = observer.observe_bound_v1_update_feed(runtime_dir, explicit)
            rc = 2
            notes = (["AUTO_UPDATE_UP_TO_DATE pinned_current_release_observed_only"] if sync_dir is not None
                     else [f"AUTO_UPDATE_REFUSED reason={reason}"])
        except Exception as exc:  # noqa: BLE001 - a watch pass must not kill the watcher
            rc, notes = 1, [f"AUTO_UPDATE_WATCH_PASS_CRASHED err={type(exc).__name__}"]
            reason = "pass_crashed"
            sync_dir = None
        print(f"AUTO_UPDATE_SYNC_DIR path={_diag_path(sync_dir)} reason={reason}", flush=True)
        for line in notes:
            print(line, flush=True)
        status = _build_status(mode="watch", kit_root=kit_root, runtime_dir=runtime_dir,
                               sync_dir=sync_dir, detect_reason=reason, rc=rc, notes=notes)
        if v1_route_current():
            try:
                observer._replace_bridge_report(runtime_dir, STATUS_NAME, status)
            except OSError:
                # Keep retrying in this same owned watcher, but never make a
                # stale report look like a silently successful observation.
                print("AUTO_UPDATE_WATCH_HOLD reason=status_write_failed", flush=True)
        try:
            time.sleep(max(30, args.interval))
        except KeyboardInterrupt:
            print("AUTO_UPDATE_WATCH_STOPPED reason=interrupt", flush=True)
            return 0




CRASH_LOG_NAME = "auto-updater-crash.log"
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
        print(f"AUTO_UPDATE_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
