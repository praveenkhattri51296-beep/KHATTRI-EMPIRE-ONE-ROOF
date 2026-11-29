"""Kit version manifest and auto-version progression for the v11 laptop kit.

A kit is only trustworthy if it can say, offline and without guessing, exactly
which build it is and whether it is behind. This module is the machine-readable
half of that promise; `SHA256-KHATTRI-SUPREME-V1.txt` is the byte half.

Design rules that matter for correctness:

* `VERSION.json` is the single source of truth for this kit's identity.
* `expected_files` is derived from an `APP_FILES` inventory that IS in this repo,
  so a stale kit is detected by comparing the files it actually carries against
  the files main says it should carry. A kit cannot certify itself.
* A hash mismatch on the kit's own `VERSION.json` manifest entry is a hard fail.
* No network, registry, or runtime access. Explicit V1 reviews read only the
  selected local feed and the defined manifest or kit-file paths.

Exit codes for the CLI: 0 current and consistent, 1 stale or inconsistent,
2 manifest missing/unreadable.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import sys
import zipfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

SCHEMA = "KHATTRI_KIT_VERSION_MANIFEST_V1"

MANIFEST_NAME = "VERSION.json"
SHA_INDEX_NAME = "SHA256-KHATTRI-SUPREME-V1.txt"
LEGACY_SHA_INDEX_NAME = "SHA256-KIT-V11.txt"

# Semver-ish: MAJOR.MINOR.PATCH, tolerant of a leading "v".
VERSION_RE = r"^v?(\d+)\.(\d+)\.(\d+)$"


def clean_path_arg(raw: object) -> str:
    """Tolerate the quoting artifacts Windows hands us on the command line.

    The classic failure: cmd.exe expands ``--kit-root "%KIT_DIR%"`` where
    ``%KIT_DIR%`` ends with a backslash, and the Windows C runtime then parses
    the trailing ``\\"`` as a literal quote character. Python receives
    ``D:\\kit"`` instead of ``D:\\kit``; every manifest probe fails and the
    error line prints an extra quote that was never part of any real path.
    Leading/trailing whitespace and quote pairs are stripped, orphan trailing
    quotes are removed, and anything left that cannot exist on Windows
    (embedded quotes or control characters) is rejected by the caller via
    ``path_problem`` so we fail closed instead of mis-statting the disk.
    """
    text = "" if raw is None else str(raw)
    p = text.strip()
    # Strip repeated matched surrounding quote pairs (""D:\kit"" -> D:\kit).
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    # Strip orphan trailing quotes left by backslash-quote escaping (D:\kit" -> D:\kit).
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def path_problem(raw: object) -> str | None:
    """Return a fixed reason token when a path string cannot be valid on Windows."""
    text = "" if raw is None else str(raw)
    for ch in text:
        if ch == '"' or ch == "'":
            return "embedded_quote"
        if ord(ch) < 32:
            return "control_character"
    if "\x7f" in text:
        return "control_character"
    return None


def _diag_path(path: object) -> str:
    """JSON-encode a path for logs: quotes/spaces/backslashes stay unambiguous."""
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'

# Built once from the tracked root phone files, never from a runtime mirror.
_PHONE_STATUS_FILES = ("app/pwa/live-status.html", "app/pwa/manifest.json")
_PHONE_ASSET_LIMIT_BYTES = 262_144

# Files main expects a new laptop kit to carry, relative to the kit root.
# Keep this list honest: if main stops shipping one of these, remove it here in
# the same PR, or stale-detection will fire forever.
APP_FILES = (
    "0-ONE-TAP-V1.cmd",
    "1-TAP-START-HERE.md",
    "1-START-LIVE-24X7-CORE-V11.cmd",
    "2-RUN-BLIND-INSPECTOR-AND-SIGN.cmd",
    "3-INSTALL-WINDOWS-AUTOSTART.cmd",
    "4-REMOVE-WINDOWS-AUTOSTART.cmd",
    "5-RUN-BRIDGE-DEVICE-AGENT.cmd",
    "6-START-KEEP-AWAKE.cmd",
    "7-SAFE-CLEANUP-DRYRUN.cmd",
    "8-MIRROR-RUNTIME-TO-DRIVE.cmd",
    "9-APPLY-PENDING-UPDATE.cmd",
    "10-KEEPALIVE.cmd",
    "README-START-HERE-V11.txt",
    "blind_inspector.py",
    "bridge_device_agent.py",
    "keep_awake.py",
    "heartbeat_watchdog.py",
    "safe_cleanup.py",
    "app/deployment/ch1_ch2_worker/worker.py",
    *_PHONE_STATUS_FILES,
    "app/scripts/audit_receipts.py",
    "app/scripts/auto_updater.py",
    "app/scripts/backup_verify.py",
    "app/scripts/ch1_launch_schedule_gate.py",
    "app/scripts/boot_preflight.py",
    "app/scripts/core_supervisor.py",
    "app/scripts/ch2_prep.py",
    "app/scripts/health_doctor.py",
    "app/scripts/integrity_guard.py",
    "app/scripts/ctr_doctor.py",
    "app/scripts/e4d_probe.py",
    "app/scripts/exif_scrubber.py",
    "app/scripts/igfb_prep.py",
    "app/scripts/laptop_runtime_mirror.py",
    "app/scripts/legal_uploader_executor.py",
    "app/scripts/legal_uploader_hook.py",
    "app/scripts/nightly_status.py",
    "app/scripts/pillar_package.py",
    "app/scripts/secret_firewall.py",
    "app/scripts/sovereign_scheduler.py",
    "app/scripts/stage1_suite.py",
    "app/scripts/storage_pool.py",
    "app/scripts/system_suite.py",
    "app/scripts/tax_reserve.py",
    "app/scripts/thermal_guard.py",
    "app/scripts/tpm_readiness.py",
)


# Fixed build-time policy, not private device settings or data. The strict
# builder also requires these shipped mirrors to match the root blobs.
_SHIPPED_POLICY_FILES = (
    "app/config/ch1-youtube-launch-schedule.json",
    "app/config/operator-command-contract.json",
    "app/config/laptop-owner-approval-bridge-contract.json",
    "app/config/owner-intervention-budget.json",
    "app/config/owner-operator-charter.json",
    "app/config/retention-policy.json",
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(kit_root: Path, *, version: str, main_commit: str,
                   previous: str | None = None, notes: str = "") -> dict:
    """Produce a manifest describing the kit as it exists on disk right now."""
    entries = {}
    for rel in APP_FILES:
        p = kit_root / rel
        if p.is_file():
            entries[rel] = {"sha256": _sha256(p), "bytes": p.stat().st_size, "present": True}
        else:
            entries[rel] = {"sha256": None, "bytes": None, "present": False}
    return {
        "schema": SCHEMA,
        "version": version,
        "previous_version": previous,
        "main_commit": main_commit,
        "built_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "notes": notes,
        "expected_files": list(APP_FILES),
        "files": entries,
        # Stated so no reader can mistake this file for a permission.
        "publish_authorized": False,
        "uploads_performed": 0,
        "network_calls": 0,
    }


def write_manifest(kit_root: Path, manifest: dict) -> Path:
    target = kit_root / MANIFEST_NAME
    tmp = kit_root / f".{MANIFEST_NAME}.tmp"
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def _parse_version(text: object) -> tuple[int, int, int] | None:
    import re
    if not isinstance(text, str):
        return None
    m = re.fullmatch(VERSION_RE, text.strip())
    if not m:
        return None
    return tuple(int(g) for g in m.groups())  # type: ignore[return-value]


def compare_versions(a: object, b: object) -> int | None:
    """-1 if a<b, 0 if equal, 1 if a>b, None when either is unparseable."""
    pa, pb = _parse_version(a), _parse_version(b)
    if pa is None or pb is None:
        return None
    return (pa > pb) - (pa < pb)


def _phone_status_members(manifest: dict) -> dict[str, tuple[str, int]]:
    rows = manifest.get("files")
    expected = manifest.get("expected_files")
    if (not isinstance(rows, dict) or not isinstance(expected, list)
            or any(rel not in expected for rel in _PHONE_STATUS_FILES)):
        raise ValueError("phone_asset_manifest_invalid")
    members = {}
    for rel in _PHONE_STATUS_FILES:
        row = rows.get(rel)
        if not isinstance(row, dict) or row.get("present") is not True:
            raise ValueError("phone_asset_manifest_invalid")
        digest, size = row.get("sha256"), row.get("bytes")
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or type(size) is not int or not 0 < size <= _PHONE_ASSET_LIMIT_BYTES):
            raise ValueError("phone_asset_manifest_invalid")
        members[rel] = digest, size
    return members


def check_kit(kit_root: Path, *, expected_version: str | None = None,
              main_manifest: dict | None = None) -> tuple[int, list[str]]:
    """Audit one kit on disk. Returns (rc, notes). rc 0 clean, 1 problem, 2 missing."""
    notes: list[str] = []
    kit_root = Path(clean_path_arg(str(kit_root))).expanduser()
    problem = path_problem(str(kit_root))
    if problem is not None:
        return 2, [f"KIT_PATH_INVALID reason={problem} path={_diag_path(kit_root)}"]
    path = kit_root / MANIFEST_NAME
    if not path.is_file():
        return 2, [f"KIT_MANIFEST_MISSING path={_diag_path(path)}"]
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_review_manifest_fields)
        if not isinstance(manifest, dict):
            raise ValueError("manifest_not_object")
    except (OSError, ValueError) as exc:
        return 2, [f"KIT_MANIFEST_UNREADABLE err={type(exc).__name__}"]
    if manifest.get("schema") != SCHEMA:
        notes.append(f"KIT_MANIFEST_SCHEMA_DRIFT got={manifest.get('schema')}")
    version = manifest.get("version")
    if _parse_version(version) is None:
        notes.append(f"KIT_MANIFEST_VERSION_INVALID value={version!r}")

    if expected_version is not None:
        cmp = compare_versions(version, expected_version)
        if cmp is None:
            notes.append(f"KIT_VERSION_UNCOMPARABLE have={version} want={expected_version}")
        elif cmp < 0:
            notes.append(f"KIT_STALE have={version} want={expected_version}")
        elif cmp > 0:
            notes.append(f"KIT_AHEAD_OF_REPO have={version} want={expected_version}")

    # Every file main expects must be present in this kit.
    for rel in APP_FILES:
        if rel not in _PHONE_STATUS_FILES and not (kit_root / rel).is_file():
            notes.append(f"KIT_FILE_MISSING rel={rel}")

    # The manifest's own recorded hashes must match what is on disk.
    recorded = manifest.get("files")
    if not isinstance(recorded, dict):
        notes.append("KIT_MANIFEST_FILES_INVALID")
    else:
        for rel, entry in recorded.items():
            if rel in _PHONE_STATUS_FILES:
                continue  # Verified from fixed, bounded paths below.
            p = kit_root / rel
            if not p.is_file():
                continue
            want = entry.get("sha256") if isinstance(entry, dict) else None
            if want is None:
                continue
            got = _sha256(p)
            if got != want:
                notes.append(f"KIT_FILE_HASH_DRIFT rel={rel} want={want[:12]} got={got[:12]}")

    try:
        _compare_fixed_files(kit_root.absolute(), _PHONE_STATUS_FILES, _phone_status_members(manifest))
    except OSError:
        notes.append("KIT_PHONE_ASSETS_INVALID reason=phone_asset_unavailable")
    except ValueError as exc:
        notes.append(f"KIT_PHONE_ASSETS_INVALID reason={exc}")

    # Compare against main's own manifest when one is supplied.
    if main_manifest is not None:
        main_files = main_manifest.get("files")
        if isinstance(main_files, dict) and isinstance(recorded, dict):
            for rel, entry in main_files.items():
                mine = recorded.get(rel)
                if not isinstance(mine, dict) or not isinstance(entry, dict):
                    continue
                if mine.get("sha256") != entry.get("sha256"):
                    notes.append(f"KIT_FILE_DIFFERS_FROM_MAIN rel={rel}")

    if manifest.get("publish_authorized") is not False:
        notes.append("KIT_MANIFEST_CLAIMS_PUBLISH_AUTHORITY")

    bad = [n for n in notes if not n.startswith("KIT_STALE")]
    stale = [n for n in notes if n.startswith("KIT_STALE")]
    if bad:
        return 1, notes
    if stale:
        # Stale is a warning that still needs the Owner's eye, not a silent pass.
        return 1, notes
    return 0, [f"KIT_CURRENT version={version} files={len(APP_FILES)}"] + notes


MAX_RELEASE_BYTES = 16 * 1024 * 1024
MAX_INDEX_BYTES = 256 * 1024
MAX_EXPANDED_BYTES = 32 * 1024 * 1024


def _name_redirects(info: os.stat_result) -> bool:
    # Windows name-surrogate reparse points redirect lookup (for example,
    # symlinks and junctions). Ordinary sync metadata need not do so.
    tag = getattr(info, "st_reparse_tag", 0) or 0
    return bool(tag & 0x20000000) if tag else _install_reparse_point(info)


def _release_file_identity(info: os.stat_result, *, cross_view: bool = False) -> tuple[int, ...]:
    if not stat.S_ISREG(info.st_mode) or _name_redirects(info) or info.st_nlink != 1 or info.st_ino <= 0:
        raise ValueError("linked_or_invalid_release_entry")
    # Reuse the Windows path/descriptor timestamp rules. Ignore non-redirecting
    # sync metadata, not the actual file identity, size or time.
    return _install_file_identity(info, cross_view=cross_view)[:-1]


def _read_review_input(path: Path, limit: int) -> bytes:
    # Fixed release paths only; no links, devices, or unlimited reads.
    info = path.lstat()
    before = _release_file_identity(info)
    if not 0 < info.st_size <= limit:
        raise ValueError("missing_or_oversize_input")
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(path, flags), "rb") as handle:
        opened = os.fstat(handle.fileno())
        if _release_file_identity(opened, cross_view=True) != _release_file_identity(info, cross_view=True):
            raise ValueError("release_view_changed")
        data = handle.read(limit + 1)
        if (_release_file_identity(os.fstat(handle.fileno())) != _release_file_identity(opened)
                or _release_file_identity(path.lstat()) != before or len(data) != info.st_size):
            raise ValueError("release_view_changed")
    return data


def _review_release_index(data: bytes) -> dict[str, str]:
    members: dict[str, str] = {}
    folded: set[str] = set()
    for line in data.decode("utf-8").splitlines():
        digest, sep, name = line.partition("  ")
        path = PurePosixPath(name)
        if (not sep or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not name or path.is_absolute() or path.as_posix() != name
                or ".." in path.parts or any(c in name for c in "\\:\0")
                or name.casefold() in folded or name.casefold() == SHA_INDEX_NAME.casefold()):
            raise ValueError("index_entry_invalid_or_duplicate")
        members[name] = digest
        folded.add(name.casefold())
    return members


def _review_release_readme(path: Path, expected: dict[str, str]) -> None:
    """Match the builder's identity fields; notes are never an authority."""
    fields = {}
    for line in _read_review_input(path, MAX_INDEX_BYTES).decode("utf-8").splitlines():
        label, sep, value = line.partition(":")
        key = label.strip().casefold()
        if not sep or key not in expected:
            continue
        if key in fields:
            raise ValueError("release_readme_duplicate_field")
        value = value.strip()
        if key in ("version", "companion_index"):
            value = value.split(" (", 1)[0]
        fields[key] = value
    if fields != expected:
        raise ValueError("release_readme_mismatch")


def _full_commit_sha(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def _release_pin_error(version: str, zip_sha256: str, expected_main_commit: str | None) -> str | None:
    if not isinstance(version, str) or not re.fullmatch(r"11\.(?:0|[1-9][0-9]{0,3})\.0", version):
        return "version_invalid"
    if not isinstance(zip_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", zip_sha256):
        return "zip_sha256_required"
    if expected_main_commit is not None and not _full_commit_sha(expected_main_commit):
        return "main_commit_pin_required"
    return None


def _review_manifest_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """A matching hash does not disambiguate a manifest with repeated fields."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("candidate_manifest_duplicate_field")
        result[key] = value
    return result


def _review_release_members(
    sync_dir: Path, *, version: str, zip_sha256: str,
    verify_readme: bool, expected_main_commit: str | None,
) -> tuple[str, dict[str, tuple[str, int]]]:
    """Read the pinned trio without extracting bytes to disk or running kit code."""
    minor = version.split(".")[1]
    zip_name = f"KHATTRI-SUPREME-V1.{minor}-Laptop-Kit.zip"
    index_name = f"SHA256-KHATTRI-SUPREME-V1.{minor}.txt"
    legacy_names = {f"Khattri-Sovereign-Core-v11.{minor}-Laptop-Kit.zip".casefold(),
                    f"SHA256-KIT-V11.{minor}.txt".casefold()}
    if sync_dir.is_symlink() or not sync_dir.is_dir():
        raise ValueError("sync_folder_missing_or_linked")
    # No search of other drives or archive folders. Reject aliases of the
    # same release at the top level instead of choosing one by sort order.
    allowed = {zip_name.casefold(): zip_name, index_name.casefold(): index_name}
    for count, entry in enumerate(sync_dir.iterdir(), 1):
        if count > 4096:
            raise ValueError("sync_folder_entry_limit")
        name = entry.name.casefold()
        if name in legacy_names or (name in allowed and entry.name != allowed[name]):
            raise ValueError("same_version_alias")
    raw_zip = _read_review_input(sync_dir / zip_name, MAX_RELEASE_BYTES)
    if hashlib.sha256(raw_zip).hexdigest() != zip_sha256:
        raise ValueError("zip_hash_mismatch")
    index_data = _read_review_input(sync_dir / index_name, MAX_INDEX_BYTES)
    index = _review_release_index(index_data)
    prefix = "KHATTRI-SUPREME-V1/"
    verified = {}
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
        rows = archive.infolist()
        expected = {prefix + name for name in (*index, SHA_INDEX_NAME)}
        if (len(rows) != len(expected) or {row.filename for row in rows} != expected
                or sum(row.file_size for row in rows) > MAX_EXPANDED_BYTES):
            raise ValueError("zip_member_set_mismatch")
        if archive.read(prefix + SHA_INDEX_NAME) != index_data:
            raise ValueError("embedded_index_mismatch")
        for name, digest in index.items():
            data = archive.read(prefix + name)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("member_hash_mismatch")
            verified[name] = digest, len(data)
        if not {MANIFEST_NAME, *APP_FILES} <= index.keys():
            raise ValueError("required_member_missing")
        if not set(_SHIPPED_POLICY_FILES) <= index.keys():
            raise ValueError("required_policy_member_missing")
        manifest = json.loads(archive.read(prefix + MANIFEST_NAME), object_pairs_hook=_review_manifest_fields)
    if (not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA
            or manifest.get("version") != version or manifest.get("tree_dirty") is not False
            or manifest.get("publish_authorized") is not False
            or not _full_commit_sha(manifest.get("main_commit"))):
        raise ValueError("candidate_manifest_not_clean_or_version_mismatch")
    commit = manifest["main_commit"]
    if expected_main_commit is not None and commit != expected_main_commit:
        raise ValueError("candidate_main_commit_mismatch")
    if any(verified[rel] != member for rel, member in _phone_status_members(manifest).items()):
        raise ValueError("phone_asset_manifest_mismatch")
    if verify_readme:
        _review_release_readme(sync_dir / f"README-KHATTRI-SUPREME-V1.{minor}.txt", {
            "version": version,
            "main_commit": commit,
            "zip": zip_name,
            "zip_bytes": str(len(raw_zip)),
            "zip_sha256": zip_sha256,
            "companion_index": index_name,
        })
    return commit, verified


_REVIEW_READ_ERRORS = (OSError, UnicodeError, json.JSONDecodeError, zipfile.BadZipFile,
                       RuntimeError, NotImplementedError)


def review_update_source(kit_root: Path, sync_dir: Path, *, version: str,
                         zip_sha256: str, verify_readme: bool = False,
                         expected_main_commit: str | None = None) -> tuple[int, list[str]]:
    """Review one pinned update; use pins from outside the candidate folder.

    The commit pin checks the build's claim, not its authenticity. No kit code
    is run. This path checks version progression, not installed file bytes.
    """
    reason = _release_pin_error(version, zip_sha256, expected_main_commit)
    if reason is not None:
        return 1, [f"KIT_UPDATE_REVIEW_REFUSED reason={reason}"]
    try:
        installed = json.loads(_read_review_input(kit_root / MANIFEST_NAME, MAX_INDEX_BYTES))
        if not isinstance(installed, dict) or installed.get("schema") != SCHEMA:
            raise ValueError("installed_manifest_invalid")
        if compare_versions(installed.get("version"), version) != -1:
            raise ValueError("candidate_not_newer")
        commit, members = _review_release_members(
            sync_dir, version=version, zip_sha256=zip_sha256, verify_readme=verify_readme,
            expected_main_commit=expected_main_commit)
    except _REVIEW_READ_ERRORS:
        return 1, ["KIT_UPDATE_REVIEW_REFUSED reason=unreadable_release_input"]
    except ValueError as exc:
        return 1, [f"KIT_UPDATE_REVIEW_REFUSED reason={exc}"]
    return 0, [
        f"KIT_UPDATE_SOURCE_VERIFIED candidate={version} commit={commit} files={len(members)}",
        "REVIEW_ONLY no_files_changed=true live_bridge_verified=false publish_authorized=false",
    ]


V1_HOME_NAME = "KHATTRI SUPREME V1"
V1_CORE_FEED = "01-CORE-KIT"
V1_PROOF_FOLDER = "03-RUNTIME-PROOF"
V1_HISTORY_FOLDER = "09-VERSION-HISTORY"
V1_MAX_ROUTE_ENTRIES = 256
_V1_MINOR = r"0|[1-9][0-9]{0,3}"
_V1_VERSION = re.compile(rf"11\.({_V1_MINOR})\.0")
_V1_ZIP_NAME = re.compile(rf"KHATTRI-SUPREME-V1\.({_V1_MINOR})-Laptop-Kit\.zip")
_V1_RELEASE_PREFIXES = (
    "khattri-supreme-v1", "sha256-khattri-supreme-v1", "readme-khattri-supreme-v1",
    "khattri-sovereign-core-v11", "sha256-kit-v11", "readme-kit-v11", "readme-khattri-sovereign-core-v11",
)


def _v1_route_entries(directory: Path) -> set[str]:
    names: set[str] = set()
    seen: set[str] = set()
    for count, path in enumerate(directory.iterdir(), 1):
        if count > V1_MAX_ROUTE_ENTRIES:
            raise ValueError("route_entry_limit")
        folded = path.name.casefold()
        if folded in seen:
            raise ValueError("case_colliding_entries")
        seen.add(folded)
        names.add(path.name)
    return names


def _v1_directory_identity(directory: Path) -> tuple[int, ...]:
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or _name_redirects(info) or info.st_ino <= 0:
        raise ValueError("linked_or_invalid_route")
    return info.st_dev, info.st_ino, info.st_mode


def _v1_home_view(home: Path, version: str | None) -> tuple[str | None, tuple | None]:
    private = {".secure", "personal_encrypted_vault", "00-token-security-vault", "runtime", "trading",
               V1_HISTORY_FOLDER.casefold()}
    if (not home.is_absolute() or home.name.casefold() != V1_HOME_NAME.casefold()
            or home.parent.name.casefold() != "my drive" or ".." in home.parts
            or home.drive.casefold() == "d:" or home.drive.startswith("\\\\")
            or any(part in private or "do not touch" in part for part in map(str.casefold, home.parts))):
        return "not_canonical_home", None
    pinned = _V1_VERSION.fullmatch(version) if isinstance(version, str) else None
    if version is not None and pinned is None:
        return "version_invalid", None
    core = home / V1_CORE_FEED
    try:
        route = (*reversed(home.parents), home, core, home / V1_PROOF_FOLDER, home / V1_HISTORY_FOLDER)
        folders = tuple(_v1_directory_identity(path) for path in route)
        if any(path.resolve(strict=True) != path for path in route[-4:]):
            return "linked_or_invalid_route", None
        if any(name.casefold().startswith(_V1_RELEASE_PREFIXES) for name in _v1_route_entries(home)):
            return "release_outside_core_feed", None
        active = _v1_route_entries(core)
        if pinned is None:
            zip_names = [match for name in active if (match := _V1_ZIP_NAME.fullmatch(name))]
            if len(zip_names) != 1:
                return "core_feed_zip_missing_or_ambiguous", None
            minor = zip_names[0].group(1)
        else:
            minor = pinned.group(1)
        expected = {f"KHATTRI-SUPREME-V1.{minor}-Laptop-Kit.zip",
                    f"SHA256-KHATTRI-SUPREME-V1.{minor}.txt",
                    f"README-KHATTRI-SUPREME-V1.{minor}.txt"}
        if active - expected:
            return "unexpected_core_feed_entries", None
        if active != expected:
            return "release_trio_incomplete", None
        members = tuple((name, _release_file_identity((core / name).lstat())) for name in sorted(expected))
    except (OSError, RuntimeError):
        return "route_unavailable", None
    except ValueError as exc:
        reason = str(exc)
        return (reason if reason in {"route_entry_limit", "case_colliding_entries", "linked_or_invalid_route",
                                     "linked_or_invalid_release_entry"} else "route_unavailable"), None
    return None, (folders, members)


def audit_v1_home_layout(home: Path, *, version: str | None = None) -> str | None:
    """Check only the immediate layout and metadata, not release bytes or history."""
    reason, _view = _v1_home_view(home, version)
    return reason


def _v1_release_changed(home: Path, version: str, reviewed: tuple | None) -> str | None:
    reason, latest = _v1_home_view(home, version)
    return reason or ("release_view_changed" if latest != reviewed else None)


def review_v1_home(kit_root: Path, home: Path, *, version: str, zip_sha256: str,
                   expected_main_commit: str | None = None) -> tuple[int, list[str]]:
    """Read-only preflight of one reviewed local V1 home, never a live/device scan."""
    if not _full_commit_sha(expected_main_commit):
        return 1, ["V1_HOME_REVIEW_REFUSED reason=main_commit_pin_required"]
    reason, reviewed = _v1_home_view(home, version)
    if reason is not None:
        return 1, [f"V1_HOME_REVIEW_REFUSED reason={reason}"]
    rc, notes = review_update_source(kit_root, home / V1_CORE_FEED, version=version,
                                     zip_sha256=zip_sha256, verify_readme=True,
                                     expected_main_commit=expected_main_commit)
    if rc == 0:
        if reason := _v1_release_changed(home, version, reviewed):
            return 1, [f"V1_HOME_REVIEW_REFUSED reason={reason}"]
        notes.append(f"V1_HOME_REVIEW_ONLY feed={V1_CORE_FEED} proof={V1_PROOF_FOLDER} "
                     f"history={V1_HISTORY_FOLDER} history_contents_verified=false "
                     "release_commit_matches_pin=true installed_bytes_verified=false "
                     "updater_changed=false provider_delivery_verified=false")
    return rc, notes


# The supervisor loads the packaged worker alias before the deployment path.
# Comparing only the manifest-listed worker would miss drift in that alias.
_INSTALLED_REVIEW_FILES = (MANIFEST_NAME, "app/scripts/kit_version.py",
                           "app/scripts/laptop_24x7_worker.py", *APP_FILES,
                           *_SHIPPED_POLICY_FILES)
_INSTALLED_REVIEW_OPTIONAL = ("app/scripts/telegram_status_notifier.py",)


def _install_slot_shape(root: Path, home: Path) -> bool:
    # Require the known physical CORE-LIVE slot, not an autodetected path,
    # staging tree, remote share, vault or a directory in the Drive feed.
    parts = tuple(part.casefold() for part in root.parts)
    private = {".secure", "personal_encrypted_vault", "00-token-security-vault", "my drive",
               "runtime", "trading", V1_HISTORY_FOLDER.casefold()}
    return (root.is_absolute() and path_problem(root) is None and 4 <= len(parts) <= 24 and ".." not in parts
            and not root.drive.startswith("\\\\")
            and parts[-3:-1] == ("khattri-supreme-v1", "core-live")
            and parts[-1] in {"khattri-supreme-v1", "khattri-sovereign-core-v11"}
            and not any(p in private or "do not touch" in p for p in parts)
            and root != home and home not in root.parents and root not in home.parents)


def _install_reparse_point(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _install_file_identity(info: os.stat_result, *, cross_view: bool = False) -> tuple[int, ...]:
    mode, timestamp = info.st_mode, info.st_ctime_ns
    if cross_view and hasattr(info, "st_file_attributes"):
        # Windows path stats synthesize execute bits by extension (.cmd and
        # others); fstat has no filename. In CPython 3.12+, the path view's
        # ctime is creation time, the handle view's ctime is change time.
        # Compare common fields across views, retaining the full checks
        # between samples made with the same API.
        mode &= ~0o111
        timestamp = getattr(info, "st_birthtime_ns", timestamp)
    return (info.st_dev, info.st_ino, mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, timestamp, int(_install_reparse_point(info)))


def _install_dir_identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or _install_reparse_point(info) or info.st_ino <= 0:
        raise ValueError("installed_directory_unsafe")
    # Unrelated runtime or temp-directory writes do not change route identity.
    # Detect path replacement here and selected file changes separately.
    return info.st_dev, info.st_ino, info.st_mode


def _compare_installed_files(root: Path, members: dict[str, tuple[str, int]]) -> tuple[int, Callable[[], None]]:
    # Never convert ZIP or installed manifest paths into disk lookups. Only
    # fixed kit code and shipped policies are read; other configs, vaults and
    # runtime data stay out.
    if not set(_INSTALLED_REVIEW_FILES) <= members.keys():
        raise ValueError("required_installed_review_member_missing")
    scope = (*_INSTALLED_REVIEW_FILES, *(rel for rel in _INSTALLED_REVIEW_OPTIONAL if rel in members))
    return _compare_fixed_files(root, scope, members)


def _compare_fixed_files(root: Path, scope: tuple[str, ...],
                         members: dict[str, tuple[str, int]]) -> tuple[int, Callable[[], None]]:
    # Callers define scope from installed code, never from unchecked data.
    dirs = {}
    files = {}
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    for rel in scope:
        path = root / rel
        for parent in reversed(path.parents):
            identity = _install_dir_identity(parent)
            if dirs.setdefault(parent, identity) != identity:
                raise ValueError("installed_directory_changed")
        info = path.lstat()
        fingerprint = _install_file_identity(info)
        if (not stat.S_ISREG(info.st_mode) or _install_reparse_point(info)
                or info.st_nlink != 1 or info.st_ino <= 0):
            raise ValueError(f"installed_file_unsafe file={rel}")
        digest, size = members[rel]
        if info.st_size != size:
            raise ValueError(f"installed_file_mismatch file={rel}")
        with os.fdopen(os.open(path, flags), "rb") as handle:
            # Check the opened object before reading; detect replacements and
            # writes during the comparison rather than reporting a stale match.
            opened = os.fstat(handle.fileno())
            if _install_file_identity(opened, cross_view=True) != _install_file_identity(info, cross_view=True):
                raise ValueError(f"installed_file_changed file={rel}")
            payload = handle.read(size + 1)
            if _install_file_identity(os.fstat(handle.fileno())) != _install_file_identity(opened):
                raise ValueError(f"installed_file_changed file={rel}")
        if len(payload) != size or hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError(f"installed_file_mismatch file={rel}")
        files[path] = rel, fingerprint
    def recheck() -> None:
        for parent, identity in dirs.items():
            if _install_dir_identity(parent) != identity:
                raise ValueError("installed_directory_changed")
        for path, (rel, fingerprint) in files.items():
            if _install_file_identity(path.lstat()) != fingerprint:
                raise ValueError(f"installed_file_changed file={rel}")

    recheck()
    return len(scope), recheck


def _read_local_backup_manifest(root: Path) -> tuple[bytes, dict]:
    route = (*reversed(root.parents), root)
    before = tuple(_install_dir_identity(path) for path in route)
    raw = _read_review_input(root / MANIFEST_NAME, MAX_INDEX_BYTES)
    if tuple(_install_dir_identity(path) for path in route) != before:
        raise ValueError("backup_route_changed")
    doc = json.loads(raw, object_pairs_hook=_review_manifest_fields)
    if (type(doc) is not dict or doc.get("schema") != SCHEMA
            or doc.get("publish_authorized") is not False
            or not isinstance(doc.get("version"), str)
            or not re.fullmatch(r"11\.[0-9]{1,4}\.[0-9]{1,4}", doc["version"])):
        raise ValueError("backup_manifest_unconfirmed")
    return raw, doc


def compare_local_backup(backup: Path, *, observed_version: str) -> tuple[int, bool]:
    """Check local manifest consistency, not authenticity or ability to restore."""
    raw, manifest = _read_local_backup_manifest(backup)
    if manifest["version"] != observed_version:
        raise ValueError("backup_manifest_changed")
    expected, rows = manifest.get("expected_files"), manifest.get("files")
    if (type(expected) is not list or not 0 < len(expected) <= len(APP_FILES)
            or type(rows) is not dict or not all(isinstance(rel, str) and rel in APP_FILES for rel in expected)
            or len(set(expected)) != len(expected) or set(expected) != rows.keys()):
        raise ValueError("backup_inventory_outside_reviewed_scope")
    scope = tuple(rel for rel in APP_FILES if rel in rows)
    members = {MANIFEST_NAME: (hashlib.sha256(raw).hexdigest(), len(raw))}
    for rel in scope:
        entry = rows[rel]
        if type(entry) is not dict or entry.get("present") is not True:
            raise ValueError("backup_member_unconfirmed")
        digest, size = entry.get("sha256"), entry.get("bytes")
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or type(size) is not int or not 0 <= size <= MAX_RELEASE_BYTES):
            raise ValueError("backup_member_unconfirmed")
        members[rel] = digest, size
    if sum(size for _, size in members.values()) > MAX_EXPANDED_BYTES:
        raise ValueError("backup_read_limit")
    _compare_fixed_files(backup, (MANIFEST_NAME, *scope), members)
    return len(scope), scope == APP_FILES


def verify_installed_v1_home(kit_root: Path, home: Path, *, version: str, zip_sha256: str,
                             expected_main_commit: str | None = None) -> tuple[int, list[str]]:
    """Compare the fixed local kit files, not a deployment or live bridge proof."""
    prefix = "V1_INSTALLED_REVIEW_REFUSED"
    if not _full_commit_sha(expected_main_commit):
        return 1, [f"{prefix} reason=main_commit_pin_required"]
    reason = _release_pin_error(version, zip_sha256, expected_main_commit)
    if reason is not None:
        return 1, [f"{prefix} reason={reason}"]
    if not _install_slot_shape(kit_root, home):
        return 1, [f"{prefix} reason=installed_root_not_reviewable"]
    reason, reviewed = _v1_home_view(home, version)
    if reason is not None:
        return 1, [f"{prefix} reason={reason}"]
    try:
        commit, members = _review_release_members(home / V1_CORE_FEED, version=version,
                                                   zip_sha256=zip_sha256, verify_readme=True,
                                                   expected_main_commit=expected_main_commit)
    except _REVIEW_READ_ERRORS:
        return 1, [f"{prefix} reason=unreadable_release_input"]
    except ValueError as exc:
        return 1, [f"{prefix} reason={exc}"]
    try:
        count, recheck_installed = _compare_installed_files(kit_root, members)
        if reason := _v1_release_changed(home, version, reviewed):
            return 1, [f"{prefix} reason={reason}"]
        # The kit can change while the feed is being rechecked. Reuse the
        # same file and directory identities; do not open any more files.
        # This is still a bounded comparison, not a lock on either tree.
        recheck_installed()
    except OSError:
        return 1, [f"{prefix} reason=installed_input_unavailable"]
    except ValueError as exc:
        return 1, [f"{prefix} reason={exc}"]
    checked = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return 0, [
        f"V1_INSTALLED_FILES_MATCH version={version} commit={commit} files={count} checked_utc={checked}",
        "LOCAL_COMPARISON_ONLY scope=fixed_kit_files no_files_changed=true updater_changed=false "
        "live_runtime_verified=false device_identity_verified=false provider_delivery_verified=false "
        "publish_authorized=false",
    ]


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Check a v11 laptop kit's version manifest.")
    ap.add_argument("--kit-root", default=".", help="Kit root containing VERSION.json")
    ap.add_argument("--expect-version", default=None, help="Version main says is current")
    ap.add_argument("--json", action="store_true", help="Emit the manifest as JSON")
    review_modes = ap.add_mutually_exclusive_group()
    review_modes.add_argument("--review-update", metavar="SYNC_FOLDER",
                              help="Check one canonical release in an explicit folder; never apply it")
    review_modes.add_argument("--review-v1-home", metavar="V1_SYNC_HOME",
                              help="Check a newer release in the single V1 feed; no apply")
    review_modes.add_argument("--verify-installed-v1-home", metavar="V1_SYNC_HOME",
                              help="Compare fixed installed files against the exact V1 release; read-only")
    ap.add_argument("--release-sha256", help="Whole-ZIP hash from the trusted release record")
    ap.add_argument("--expect-main-commit", metavar="COMMIT",
                    help="Full independently reviewed GitHub main commit (required for V1 home modes)")
    ap.add_argument("--bump", metavar="VERSION", default=None,
                    help="Rewrite VERSION.json for a new release (auto-version progression)")
    ap.add_argument("--main-commit", default=None, help="Repo commit the kit is built from (with --bump)")
    ap.add_argument("--notes", default="", help="Release notes recorded in VERSION.json (with --bump)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    raw_root = clean_path_arg(args.kit_root)
    problem = path_problem(raw_root)
    if problem is not None:
        print(f"KIT_PATH_INVALID reason={problem} path={_diag_path(raw_root)}")
        return 2
    root = Path(raw_root).expanduser()

    if args.verify_installed_v1_home is not None:
        review_path, review = args.verify_installed_v1_home, verify_installed_v1_home
    elif args.review_v1_home is not None:
        review_path, review = args.review_v1_home, review_v1_home
    else:
        review_path, review = args.review_update, review_update_source
    if review_path is not None:
        if args.bump is not None or args.json or not args.expect_version or not args.release_sha256:
            ap.error("review requires --expect-version and --release-sha256; no --bump or --json")
        raw_sync = clean_path_arg(review_path)
        if not review_path.strip() or path_problem(raw_sync):
            print("KIT_UPDATE_REVIEW_REFUSED reason=sync_folder_invalid")
            return 1
        rc, notes = review(root, Path(raw_sync).expanduser(), version=args.expect_version,
                           zip_sha256=args.release_sha256, expected_main_commit=args.expect_main_commit)
        for line in notes:
            print(line)
        return rc
    if args.release_sha256 is not None:
        ap.error("--release-sha256 requires a review mode")
    if args.expect_main_commit is not None:
        ap.error("--expect-main-commit requires a review mode")

    if args.bump is not None:
        version = args.bump.strip()
        if _parse_version(version) is None:
            print(f"KIT_BUMP_REFUSED reason=version_invalid value={version!r}")
            return 2
        main_commit = (args.main_commit or "").strip()
        if not main_commit:
            print("KIT_BUMP_REFUSED reason=main_commit_required")
            return 2
        previous = None
        current = root / MANIFEST_NAME
        if current.is_file():
            try:
                previous = json.loads(current.read_text(encoding="utf-8")).get("version")
            except (OSError, ValueError):
                previous = None
        cmp = compare_versions(version, previous)
        if cmp is not None and cmp <= 0:
            print(f"KIT_BUMP_REFUSED reason=not_an_increase have={previous} want={version}")
            return 1
        manifest = build_manifest(root, version=version, main_commit=main_commit,
                                  previous=previous, notes=args.notes)
        target = write_manifest(root, manifest)
        print(f"KIT_BUMP_OK version={version} previous={previous} "
              f"files={len(manifest['expected_files'])} path={_diag_path(target)}")
        return 0

    if args.json:
        p = root / MANIFEST_NAME
        if not p.is_file():
            print(f"KIT_MANIFEST_MISSING path={_diag_path(p)}")
            return 2
        print(p.read_text(encoding="utf-8"))
        return 0

    try:
        rc, notes = check_kit(root, expected_version=args.expect_version)
    except Exception as exc:  # noqa: BLE001 - kit check must never crash the boot
        print(f"KIT_CHECK_ERROR err={type(exc).__name__} path={_diag_path(root)}")
        return 1
    for n in notes:
        print(n)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
