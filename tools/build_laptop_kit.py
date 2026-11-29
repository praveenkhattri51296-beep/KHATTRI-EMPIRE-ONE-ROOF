#!/usr/bin/env python3
"""Deterministic builder for the KHATTRI SUPREME V1 laptop kit.

Builds ``KHATTRI-SUPREME-V1.<minor>-Laptop-Kit.zip`` +
``SHA256-KHATTRI-SUPREME-V1.<minor>.txt`` (+ release README) from versioned sources only:

  * kit source tree   = ``kit-source-v11.<minor>/`` in this repo
  * worker bytes      = ``deployment/ch1_ch2_worker/worker.py`` in this repo
    (laid down at BOTH ``app/deployment/ch1_ch2_worker/worker.py`` and
    ``app/scripts/laptop_24x7_worker.py``, exactly like v11.13 shipped)
  * phone status      = root ``live-status.html`` and ``manifest.json``,
    staged once under ``app/pwa/`` so they move with the app on update

Zero manual Drive-zip downloads, zero hand edits. Same inputs + same
``--timestamp`` = byte-identical zip (sorted members, fixed ZipInfo
timestamps, fixed unix attributes, fixed VERSION ``built_utc``).

Pipeline (fails closed at every step):

  1. Assemble a staging tree (kit source minus ``.gitkeep`` + worker and phone overlays).
     ``--require-clean-pin`` stages only regular files listed on the exact
     source commit, checking their raw bytes against the Git blob IDs.
     Release builds also require the bundled policy mirrors to match
     the root policy blobs on the same commit.
  2. Rebuild ``VERSION.json`` with the kit's OWN ``kit_version.build_manifest``
     (previous version carried over, ``main_commit`` recorded).
  3. Regenerate ``SHA256-KHATTRI-SUPREME-V1.txt`` over every staged file (sorted).
  4. ``kit_version.check_kit`` on the staged tree must be rc 0.
  5. Write the deterministic zip (members wrapped in ``KHATTRI-SUPREME-V1/``).
  6. Self-verify with the kit's OWN ``auto_updater.verify_zip_against_index``
     against the companion index (the exact gate the laptop runs).
  7. Create the verified trio at fresh output paths only, with the ZIP last.
     Existing same-version artifacts and aliases are never replaced.

Usage:
    python3 tools/build_laptop_kit.py --version 11.14.0
    python3 tools/build_laptop_kit.py --version 11.14.0 --timestamp 2026-11-21T12:00:00+00:00

Exit 0 on success (prints KIT_BUILD_OK + trio paths); 1 on any failure.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER_REPO_REL = Path("deployment/ch1_ch2_worker/worker.py")
MIRRORED_POLICY_RELS = (
    "config/ch1-youtube-launch-schedule.json",
    "config/operator-command-contract.json",
    "config/laptop-owner-approval-bridge-contract.json",
    "config/owner-intervention-budget.json",
    "config/owner-operator-charter.json",
    "config/retention-policy.json",
)
WORKER_KIT_TARGETS = (
    Path("app/deployment/ch1_ch2_worker/worker.py"),
    Path("app/scripts/laptop_24x7_worker.py"),
)
PHONE_ASSET_NAMES = ("live-status.html", "manifest.json")
PHONE_ASSET_LIMIT_BYTES = 262_144
ZIP_WRAPPER = "KHATTRI-SUPREME-V1"
INDEX_NAME = "SHA256-KHATTRI-SUPREME-V1.txt"
MANIFEST_NAME = "VERSION.json"


def _load(path: Path, tag: str):
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"builder module missing: {tag} ({path})")
    spec = importlib.util.spec_from_file_location(f"_kitbuild_{tag}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"builder module unloadable: {tag}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _reject_phone_override(relative: str) -> None:
    # The staging overlay owns app/pwa. Also refuse older paths for the pair,
    # including case/trailing-dot-or-space aliases on Windows.
    parts = tuple(part.rstrip(" .").casefold() for part in relative.split("/"))
    if parts[0] in PHONE_ASSET_NAMES or (
        len(parts) > 1 and parts[0] == "app" and parts[1] in (*PHONE_ASSET_NAMES, "pwa")
    ):
        raise RuntimeError("build_phone_asset_collision")


def _reject_symlink_tree(root: Path, *, kit_input: bool = False) -> None:
    """Refuse symlinked kit inputs; never let staging dereference them."""
    # The root itself may be plain while an ancestor redirects the whole tree.
    _reject_symlink_path(root)
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError(f"kit_source_not_plain_directory path={root}")
    for directory, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        for name in (*dirnames, *filenames):
            candidate = Path(directory) / name
            if kit_input:
                _reject_phone_override(candidate.relative_to(root).as_posix())
            if candidate.is_symlink():
                raise RuntimeError(f"kit_source_symlink_refused path={candidate}")


def _reject_symlink_path(path: Path) -> None:
    """Refuse existing symlink components, including dangling leaf links."""
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise RuntimeError(f"output_symlink_refused path={current}")


def _read_phone_input(path: Path) -> bytes:
    _reject_symlink_path(path)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not 0 < info.st_size <= PHONE_ASSET_LIMIT_BYTES):
        raise RuntimeError("build_phone_asset_not_plain_or_outside_size_limit")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    def identity(item):
        return (item.st_dev, item.st_ino, item.st_mode, item.st_nlink,
                item.st_size, item.st_mtime_ns, item.st_ctime_ns,
                getattr(item, 'st_file_attributes', 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        # Windows path/fd ctime representations may differ; preserve the
        # existing path-to-fd identity test and compare each observation domain.
        if not os.path.samestat(info, opened) or identity(info)[:6] != identity(opened)[:6]:
            raise RuntimeError("build_phone_asset_changed")
        raw = stream.read(PHONE_ASSET_LIMIT_BYTES + 1)
        if identity(os.fstat(stream.fileno())) != identity(opened):
            raise RuntimeError("build_phone_asset_changed")
    _reject_symlink_path(path)
    if len(raw) != info.st_size or identity(path.lstat()) != identity(info):
        raise RuntimeError("build_phone_asset_changed")
    return raw


def _stage_phone_assets(staging: Path, assets: dict[str, bytes]) -> None:
    destination = staging / "app/pwa"
    destination.mkdir(parents=True)  # The overlay is the only owner of this path.
    for name in PHONE_ASSET_NAMES:
        with (destination / name).open("xb") as stream:
            stream.write(assets[name])


def _reject_existing_release_outputs(out_dir: Path, names: tuple[str, ...]) -> None:
    _reject_symlink_path(out_dir)
    blocked = {name.casefold() for name in names}
    try:
        # Include case variants and trailing-dot/space aliases that Windows
        # treats as the same name. Never open an existing destination file.
        for entry in out_dir.iterdir():
            if entry.name.rstrip(" .").casefold() in blocked:
                raise FileExistsError(f"release_output_already_exists name={entry.name!r}")
    except FileNotFoundError:
        pass  # The output directory has not been created yet.


def _copy_new_artifact(source: Path, destination: Path) -> None:
    """Publish complete bytes with atomic no-clobber link, never a partial final ZIP.

    Filesystems lacking hard-link support fail closed; never fall back to an
    overwrite-capable rename or direct copy into a discoverable final name.
    """
    source, destination = source.absolute(), destination.absolute()
    def directories(path):
        result = []
        for parent in reversed(path.parents):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise RuntimeError("artifact_directory_unsafe")
            result.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(result)
    source_route, target_route = directories(source), directories(destination)
    before = source.lstat()
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or getattr(before, "st_file_attributes", 0) & 0x400):
        raise RuntimeError("artifact_source_unsafe")
    fingerprint = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_nlink, st.st_mtime_ns)
    def digest_plain(path, required_id):
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400
                or (info.st_dev, info.st_ino) != required_id):
            raise RuntimeError("artifact_digest_input_replaced")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        digest = hashlib.sha256()
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(info):
                raise RuntimeError("artifact_digest_input_changed")
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(info):
                raise RuntimeError("artifact_digest_input_changed")
        if fingerprint(path.lstat()) != fingerprint(info):
            raise RuntimeError("artifact_digest_input_changed")
        return digest.hexdigest(), fingerprint(info)
    fd, name = tempfile.mkstemp(prefix=".khattri-artifact-", suffix=".tmp", dir=destination.parent)
    scratch = Path(name)
    scratch_id = os.fstat(fd).st_dev, os.fstat(fd).st_ino
    try:
        # The initial read needs the same no-follow/nonblocking discipline as
        # digest verification: a swapped FIFO must not hang packaging before
        # its descriptor identity can be rejected. Never retry with Path.open.
        source_flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
                        | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "wb") as dst, os.fdopen(os.open(source, source_flags), "rb") as src:
            opened = os.fstat(src.fileno())
            if (not stat.S_ISREG(opened.st_mode)
                    or getattr(opened, "st_file_attributes", 0) & 0x400
                    or fingerprint(opened) != fingerprint(before)):
                raise RuntimeError("artifact_source_changed")
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
            if fingerprint(os.fstat(src.fileno())) != fingerprint(before):
                raise RuntimeError("artifact_source_changed")
        copied_digest, copied_identity = digest_plain(scratch, scratch_id)
        source_digest, source_identity = digest_plain(source, (before.st_dev, before.st_ino))
        if (source_identity != fingerprint(before)
                or fingerprint(source.lstat()) != fingerprint(before)
                or directories(source) != source_route or directories(destination) != target_route
                or copied_digest != source_digest or fingerprint(scratch.lstat()) != copied_identity):
            raise RuntimeError("artifact_copy_or_route_changed")
        # Creating a link is atomic and refuses an existing destination. Both
        # names temporarily reference complete fsync'd bytes, not a live copy.
        os.link(scratch, destination, follow_symlinks=False)
        published = destination.lstat()
        if (not stat.S_ISREG(published.st_mode) or published.st_nlink != 2
                or getattr(published, "st_file_attributes", 0) & 0x400
                or (published.st_dev, published.st_ino) != scratch_id
                or published.st_size != copied_identity[2] or published.st_mtime_ns != copied_identity[4]
                or directories(destination) != target_route):
            raise RuntimeError("artifact_identity_changed_after_publish")
        if os.name == "posix":
            directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(directory)
                if (info.st_dev, info.st_ino, info.st_mode) != target_route[-1]:
                    raise RuntimeError("artifact_directory_changed_after_publish")
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        # Only remove the temporary inode this call created, never any final
        # artifact or a scratch name replaced by another process/sync client.
        try:
            info = scratch.lstat()
            if (info.st_dev, info.st_ino) == scratch_id:
                scratch.unlink()
        except FileNotFoundError:
            pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_head() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                             text=True, cwd=REPO_ROOT, timeout=30, check=False)
        head = (out.stdout or "").strip()
        return head if out.returncode == 0 and head else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def _git_dirty() -> bool:
    try:
        out = subprocess.run(["git", "status", "--porcelain"], capture_output=True,
                             text=True, cwd=REPO_ROOT, timeout=30, check=False)
        # A failed status query is not evidence of a clean source tree.
        return out.returncode != 0 or bool((out.stdout or "").strip())
    except (OSError, subprocess.TimeoutExpired):
        return True


def _stage_pinned_inputs(source_path: Path, staging: Path, pin: str) -> bytes:
    """Stage only exact current-tree inputs; do not read ignored local files."""
    source_rel = source_path.relative_to(REPO_ROOT).as_posix()
    worker_rel = WORKER_REPO_REL.as_posix()
    try:
        tree = subprocess.run(
            ["git", "--no-replace-objects", "--literal-pathspecs", "ls-tree", "-rz", "--full-tree",
             pin, "--", source_rel, worker_rel, *MIRRORED_POLICY_RELS, *PHONE_ASSET_NAMES],
            cwd=REPO_ROOT, timeout=30, check=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("build_pinned_input_tree_unavailable") from None

    kit_entries: dict[str, bytes] = {}
    policy_oids: dict[str, bytes] = {}
    phone_oids: dict[str, bytes] = {}
    worker_oid = None
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        metadata, separator, encoded_name = entry.partition(b"\t")
        match = re.fullmatch(rb"100(?:644|755) blob ([0-9a-f]{40})", metadata)
        if not separator or match is None:
            raise RuntimeError("build_pinned_input_not_regular_blob")
        name = os.fsdecode(encoded_name)
        oid = match[1]
        if name == worker_rel and worker_oid is None:
            worker_oid = oid
            continue
        if name in MIRRORED_POLICY_RELS:
            if name in policy_oids:
                raise RuntimeError("build_pinned_input_path_invalid")
            policy_oids[name] = oid
            continue
        if name in PHONE_ASSET_NAMES:
            if name in phone_oids:
                raise RuntimeError("build_pinned_input_path_invalid")
            phone_oids[name] = oid
            continue
        if not name.startswith(source_rel + "/"):
            raise RuntimeError("build_pinned_input_path_invalid")
        relative = name[len(source_rel) + 1:]
        if (relative in kit_entries or "\\" in relative or ":" in relative
                or any(part in ("", ".", "..") or part.casefold() == ".git" for part in relative.split("/"))):
            raise RuntimeError("build_pinned_input_path_invalid")
        _reject_phone_override(relative)
        kit_entries[relative] = oid
    if set(phone_oids) != set(PHONE_ASSET_NAMES):
        raise RuntimeError("build_pinned_phone_assets_missing")
    if worker_oid is None or not kit_entries:
        raise RuntimeError("build_pinned_inputs_missing")

    # Match fixed policy blob IDs before opening any inputs. The root policies
    # are references only; do not copy them over the bundle or read extra files.
    for relative in MIRRORED_POLICY_RELS:
        expected = policy_oids.get(relative)
        if expected is None or kit_entries.get(f"app/{relative}") != expected:
            raise RuntimeError(f"build_pinned_policy_mirror_mismatch path={relative}")

    def exact_bytes(path: Path, expected_oid: bytes, *, phone: bool = False) -> bytes:
        if phone:
            raw = _read_phone_input(path)
        else:
            _reject_symlink_path(path)
            if not path.is_file():
                raise RuntimeError("build_pinned_input_missing")
            raw = path.read_bytes()
        header = f"blob {len(raw)}\0".encode("ascii")
        h = hashlib.sha1(header, usedforsecurity=False)  # Git SHA-1 object format, not a release digest.
        h.update(raw)
        if h.hexdigest().encode("ascii") != expected_oid:
            raise RuntimeError("build_pinned_input_bytes_mismatch")
        return raw

    assets = {name: exact_bytes(REPO_ROOT / name, phone_oids[name], phone=True) for name in PHONE_ASSET_NAMES}
    worker = exact_bytes(REPO_ROOT / WORKER_REPO_REL, worker_oid)
    for relative, oid in kit_entries.items():
        raw = exact_bytes(source_path / relative, oid)
        if Path(relative).name == ".gitkeep":
            continue
        destination = staging / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(raw)
    _stage_phone_assets(staging, assets)
    return worker


def _kit_files(staging: Path) -> list[Path]:
    def _wanted(p: Path) -> bool:
        if not p.is_file() or p.is_symlink() or p.name == ".gitkeep":
            return False
        rel = p.relative_to(staging).as_posix()
        if rel in (INDEX_NAME, "SHA256-KIT-V11.txt"):
            return False
        # Never ship interpreter caches or editor droppings.
        if "__pycache__" in p.relative_to(staging).parts:
            return False
        if p.suffix.lower() in (".pyc", ".pyo"):
            return False
        return True
    return sorted((p for p in staging.rglob("*") if _wanted(p)),
                  key=lambda p: p.relative_to(staging).as_posix())


def _build_minor(version: str) -> str:
    # Same canonical version domain as the installed kit's reviewed release
    # validator: no aliases, path separators, stream suffixes or patch variants.
    match = re.fullmatch(r"11\.(0|[1-9][0-9]{0,3})\.0", version) if isinstance(version, str) else None
    if match is None:
        raise RuntimeError("build_version_invalid")
    return match.group(1)


def build(*, kit_source: Path, version: str, main_commit: str, notes: str,
          timestamp: datetime, out_dir: Path, require_clean_pin: bool = False) -> dict:
    minor = _build_minor(version)
    if (not isinstance(timestamp, datetime) or timestamp.tzinfo is None
            or timestamp.utcoffset() is None):
        raise RuntimeError("build_timestamp_invalid")
    try:
        zip_timestamp = timestamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise RuntimeError("build_timestamp_invalid") from None
    # ZIP's DOS date field can represent only UTC years 1980 through 2107.
    # Refuse before source/staging/output access; never clamp or retimestamp.
    if not 1980 <= zip_timestamp.year <= 2107:
        raise RuntimeError("build_timestamp_invalid")
    zip_name = f"KHATTRI-SUPREME-V1.{minor}-Laptop-Kit.zip"
    companion_name = f"SHA256-KHATTRI-SUPREME-V1.{minor}.txt"
    readme_name = f"README-KHATTRI-SUPREME-V1.{minor}.txt"
    reserved_names = (zip_name, companion_name, readme_name,
                      f"Khattri-Sovereign-Core-v11.{minor}-Laptop-Kit.zip", f"SHA256-KIT-V11.{minor}.txt")

    _reject_existing_release_outputs(out_dir, reserved_names)
    source_head = _git_head()
    source_path = kit_source.absolute()
    source_matches_pin = (re.fullmatch(r"[0-9a-f]{40}", source_head) is not None
                          and main_commit == source_head
                          and source_path.is_relative_to(REPO_ROOT) and ".." not in source_path.parts)
    if require_clean_pin and (not source_matches_pin or source_path.parent != REPO_ROOT
                              or not re.fullmatch(r"kit-source-v11\.[0-9]+", source_path.name)):
        raise RuntimeError("build_source_commit_or_path_mismatch")
    source_was_dirty = _git_dirty()
    if require_clean_pin and source_was_dirty:
        raise RuntimeError("build_source_tree_not_clean")

    tmp = Path(tempfile.mkdtemp(prefix="kitbuild-"))
    try:
        staging = tmp / "kit"
        if require_clean_pin:
            worker_bytes = _stage_pinned_inputs(source_path, staging, source_head)
        else:
            _reject_symlink_tree(kit_source, kit_input=True)
            assets = {name: _read_phone_input(REPO_ROOT / name) for name in PHONE_ASSET_NAMES}
            worker_src = REPO_ROOT / WORKER_REPO_REL
            worker_bytes = worker_src.read_bytes()
            # Preserve links during copy and reject them before loading kit code.
            shutil.copytree(kit_source, staging, symlinks=True,
                            ignore=shutil.ignore_patterns(".gitkeep"))
            _reject_symlink_tree(staging, kit_input=True)
            _stage_phone_assets(staging, assets)
        worker_sha = hashlib.sha256(worker_bytes).hexdigest()
        for target in WORKER_KIT_TARGETS:
            dest = staging / target
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(worker_bytes)

        kit_version = _load(staging / "app/scripts/kit_version.py", "kit_version")
        previous = None
        old_manifest = staging / MANIFEST_NAME
        if old_manifest.is_file():
            try:
                previous = json.loads(old_manifest.read_text(encoding="utf-8")).get("version")
            except (OSError, ValueError):
                previous = None
        manifest = kit_version.build_manifest(
            staging, version=version, main_commit=main_commit,
            previous=previous, notes=notes)
        # An older kit inventory which does not bind the packaged assets
        # cannot pass merely because its own legacy check did not expect them.
        for name in PHONE_ASSET_NAMES:
            rel = f"app/pwa/{name}"
            if rel not in manifest["expected_files"] or manifest["files"].get(rel, {}).get("present") is not True:
                raise RuntimeError("build_phone_asset_not_in_kit_inventory")
        # Deterministic build stamp (same timestamp => same bytes).
        manifest["built_utc"] = timestamp.replace(microsecond=0).isoformat()
        manifest["builder"] = "tools/build_laptop_kit.py"
        manifest["worker_sha256"] = worker_sha
        manifest["tree_dirty"] = (not source_matches_pin or source_was_dirty
                                  or _git_dirty() or _git_head() != source_head)
        if require_clean_pin and manifest["tree_dirty"]:
            raise RuntimeError("build_source_changed_during_staging")
        kit_version.write_manifest(staging, manifest)

        files = _kit_files(staging)
        for p in files:
            rel = p.relative_to(staging).as_posix()
            if "__pycache__" in rel or rel.endswith((".pyc", ".pyo")):
                raise RuntimeError(f"cache_leak_refused rel={rel}")
        index_lines = [f"{_sha256(p)}  {p.relative_to(staging).as_posix()}"
                       for p in files]
        (staging / INDEX_NAME).write_text("\n".join(index_lines) + "\n", encoding="utf-8")

        rc, check_notes = kit_version.check_kit(staging)
        if rc != 0:
            raise RuntimeError(f"staged check_kit failed rc={rc} notes={check_notes[:5]}")

        artifacts = tmp / "verified-output"
        artifacts.mkdir()
        zip_path = artifacts / zip_name
        companion_path = artifacts / companion_name
        dt = zip_timestamp.timetuple()[:6]
        with zipfile.ZipFile(zip_path, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for p in sorted(files + [staging / INDEX_NAME],
                            key=lambda q: q.relative_to(staging).as_posix()):
                rel = p.relative_to(staging).as_posix()
                info = zipfile.ZipInfo(f"{ZIP_WRAPPER}/{rel}", date_time=dt)
                info.create_system = 0
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, p.read_bytes())

        companion_path.write_bytes((staging / INDEX_NAME).read_bytes())

        auto_updater = _load(staging / "app/scripts/auto_updater.py", "auto_updater")
        index = auto_updater.parse_sha_index(companion_path)
        ok, reason = auto_updater.verify_zip_against_index(zip_path, index)
        if not ok:
            raise RuntimeError(f"self-verify failed: {reason}")

        zip_sha = _sha256(zip_path)
        readme_body = (
            f"KHATTRI SUPREME V1 — LAPTOP KIT RELEASE TRIO\n"
            f"technical_line: v11.{minor} (canonical public name: KHATTRI SUPREME V1)\n"
            f"version: {version} (previous: {previous})\n"
            f"built_utc: {manifest['built_utc']}\n"
            f"main_commit: {main_commit}\n"
            f"builder: tools/build_laptop_kit.py (deterministic)\n"
            f"tree_dirty_at_build: {manifest['tree_dirty']}\n"
            f"files_in_kit: {len(files)} (+ {INDEX_NAME})\n"
            f"kit_version_files: {len(manifest['expected_files'])} (check_kit rc=0)\n"
            f"worker_sha256: {worker_sha}\n"
            f"zip: {zip_name}\n"
            f"zip_bytes: {zip_path.stat().st_size}\n"
            f"zip_sha256: {zip_sha}\n"
            f"companion_index: {companion_name} ({len(index_lines)} entries, self-verified)\n"
            f"notes: {notes}\n"
            f"publish_authorized: False | uploads_performed: 0 | network_calls: 0\n"
        )
        readme_path = artifacts / readme_name
        readme_path.write_text(readme_body, encoding="utf-8")

        # Do not expose a candidate that failed self-verification. Copy the ZIP
        # last so a verifier cannot discover it before its companions exist.
        # A late failure may leave fresh files; never roll back by deleting an
        # output in a shared folder. Report failure and use a new scratch path.
        if require_clean_pin and (_git_head() != source_head or _git_dirty()):
            raise RuntimeError("build_source_changed_before_output")
        out_dir.mkdir(parents=True, exist_ok=True)
        _reject_existing_release_outputs(out_dir, reserved_names)
        for artifact in (companion_path, readme_path, zip_path):
            _copy_new_artifact(artifact, out_dir / artifact.name)
        return {
            "version": version, "previous": previous,
            "zip": str(out_dir / zip_name), "zip_bytes": zip_path.stat().st_size,
            "zip_sha256": zip_sha, "companion": str(out_dir / companion_name),
            "readme": str(out_dir / readme_name), "files": len(files),
            "check_notes": check_notes[:3],
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_offline_demo(*, kit_source: Path, version: str, out_dir: Path) -> dict:
    """Portable source-layout monitor; never an auto-updater release or installer."""
    name = "KHATTRI-V1-OFFLINE-MONITOR.zip"
    out_dir = Path(out_dir)
    _reject_existing_release_outputs(out_dir, [name])
    with tempfile.TemporaryDirectory(prefix="khattri-offline-build-") as temporary:
        temp = Path(temporary)
        candidate = build(kit_source=kit_source, version=version,
                          main_commit=_git_head(), notes="Offline monitor input only",
                          timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
                          out_dir=temp / "verified-input", require_clean_pin=False)
        payload = {}
        prefix = "KHATTRI-SUPREME-V1/app/"
        with zipfile.ZipFile(candidate["zip"]) as source:
            for member in source.namelist():
                if not member.startswith(prefix):
                    continue
                relative = member[len(prefix):]
                if relative.startswith(("config/", "toonbaazi/", "autopilot/")):
                    payload[relative] = source.read(member)
                elif relative in ("scripts/alert_hook.py", "scripts/ctr_doctor.py"):
                    payload["app/" + relative] = source.read(member)
                elif relative == "deployment/ch1_ch2_worker/worker.py":
                    payload[relative] = source.read(member)
                elif relative.startswith("pwa/"):
                    payload[relative[4:]] = source.read(member)
        if "deployment/ch1_ch2_worker/worker.py" not in payload:
            raise RuntimeError("offline_worker_missing")
        launcher = r'''@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
if not defined LOCALAPPDATA goto missing_runtime
set "DEMO_RUNTIME=%LOCALAPPDATA%\Khattri-V1-Offline-Monitor"
set "DEMO_PY="
py -3 -I -c "import sys;sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "DEMO_PY=py -3"
if defined DEMO_PY goto run_monitor
python -I -c "import sys;sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "DEMO_PY=python"
if defined DEMO_PY goto run_monitor
echo Cannot start: existing Python 3.10+ was not found. Nothing was installed or changed.
pause
exit /b 1
:missing_runtime
echo Cannot start: LOCALAPPDATA is unavailable. Nothing was started.
pause
exit /b 1
:run_monitor
echo OFFLINE MONITOR ONLY - uploads OFF. Keep this window open. Ctrl+C stops.
echo Dashboard: http://127.0.0.1:8091/phone
%DEMO_PY% -I -B "%~dp0deployment\ch1_ch2_worker\worker.py" --root "%~dp0." --runtime-dir "%DEMO_RUNTIME%" --live-dir "%DEMO_RUNTIME%\live" --health-host 127.0.0.1 --health-port 8091 --interval 60 --open-browser --summary-only
set "DEMO_RC=%ERRORLEVEL%"
echo Monitor stopped, exit code %DEMO_RC%. Python 3.10+ must already be installed.
pause
exit /b %DEMO_RC%
'''
        payload["0-ONE-TAP-V1.cmd"] = launcher.replace("\n", "\r\n").encode("ascii")
        payload["README.txt"] = (
            "OFFLINE READINESS MONITOR - NOT A CONTENT GENERATOR OR INSTALLER.\n"
            "Extract All, then double-click 0-ONE-TAP-V1.cmd. Requires existing Python 3.10+.\n"
            "No pip, admin, updater, scheduled tasks, external binding, or online promotion.\n"
            "Dashboard: http://127.0.0.1:8091/phone . Leave console open; Ctrl+C stops.\n"
            "Runs existing source-layout worker every 60 seconds; publishing remains locked.\n"
            "Closing console, sleep, shutdown stops monitoring. No reboot persistence.\n"
            "Missing device/bridge/pool warnings are not proof your installed system is offline.\n"
            "Does not exercise installed bridge, real render/upload, Windows rollback, or 24h uptime.\n"
        ).encode("utf-8")
        payload["SHA256.txt"] = "".join(
            hashlib.sha256(data).hexdigest() + "  " + rel + "\n"
            for rel, data in sorted(payload.items())).encode("ascii")
        archive = temp / name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for rel, data in sorted(payload.items()):
                target.writestr("KHATTRI-V1-OFFLINE-MONITOR/" + rel, data)
        out_dir.mkdir(parents=True, exist_ok=True)
        _copy_new_artifact(archive, out_dir / name)
    return {"zip": str(out_dir / name), "sha256": _sha256(out_dir / name),
            "files": len(payload), "mode": "offline_monitor_not_installer"}



def validate_staged_package(package: Path, companion: Path, *, expected_sha256: str,
                            expected_commit: str, expected_version: str) -> dict:
    """Read-only handoff check. Integrity is NOT approval or cutover authority.

    Pins must come from an independently reviewed release, not this ZIP itself.
    Never imports package code, extracts members, reads the live install or starts jobs.
    """
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256 or ""):
        raise RuntimeError("handoff_digest_invalid")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_commit or ""):
        raise RuntimeError("handoff_commit_invalid")
    _build_minor(expected_version)
    package, companion = package.absolute(), companion.absolute()
    fingerprint = lambda st: (st.st_dev, st.st_ino, st.st_mode, st.st_nlink,
                              st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    input_ids, routes = {}, {}
    for path in (package, companion):
        route = []
        for ancestor in reversed(path.parents):
            info = ancestor.lstat()
            if (not stat.S_ISDIR(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & 0x400):
                raise RuntimeError("handoff_input_not_plain")
            route.append((ancestor, (info.st_dev, info.st_ino, info.st_mode)))
        routes[path] = tuple(route)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise RuntimeError("handoff_input_not_plain")
        input_ids[path] = fingerprint(info)

    def recheck_inputs():
        for path, original in input_ids.items():
            for parent, identity in routes[path]:
                info = parent.lstat()
                if (info.st_dev, info.st_ino, info.st_mode) != identity:
                    raise RuntimeError("handoff_input_route_changed")
            if fingerprint(path.lstat()) != original:
                raise RuntimeError("handoff_input_changed")

    # Use only this checkout's trusted verifier, never scripts from the ZIP.
    trusted = REPO_ROOT / "kit-source-v11.23" / "app/scripts"
    updater = _load(trusted / "auto_updater.py", "handoff_verifier")
    version = _load(trusted / "kit_version.py", "handoff_inventory")
    if package.stat().st_size > updater.MAX_UPDATE_ZIP_BYTES or companion.stat().st_size > 1_048_576:
        raise RuntimeError("handoff_resource_limit")
    if _sha256(package) != expected_sha256:
        raise RuntimeError("handoff_digest_mismatch")
    index = updater.parse_sha_index(companion)
    ok, reason = updater.verify_zip_against_index(package, index)
    if not ok:
        raise RuntimeError("handoff_zip_invalid:" + reason)
    with zipfile.ZipFile(package) as archive:
        for member in archive.infolist():
            kind = stat.S_IFMT(member.external_attr >> 16)
            if (kind not in (0, stat.S_IFREG) or member.flag_bits & 1
                    or member.external_attr & 0x10):
                raise RuntimeError("handoff_member_not_regular")
        # Require builder's exact canonical layout; no mixed/legacy wrappers.
        if any(not i.filename.startswith(ZIP_WRAPPER + "/") or i.is_dir()
               for i in archive.infolist()):
            raise RuntimeError("handoff_layout_invalid")
        if archive.read(ZIP_WRAPPER + "/" + INDEX_NAME) != companion.read_bytes():
            raise RuntimeError("handoff_embedded_index_mismatch")
        raw = archive.read(ZIP_WRAPPER + "/" + MANIFEST_NAME)
        if len(raw) > 262_144:
            raise RuntimeError("handoff_manifest_oversize")
        manifest = json.loads(raw, object_pairs_hook=version._review_manifest_fields)
        if not isinstance(manifest, dict) or manifest.get("schema") != version.SCHEMA:
            raise RuntimeError("handoff_manifest_invalid")
        if manifest.get("main_commit") != expected_commit or manifest.get("version") != expected_version:
            raise RuntimeError("handoff_identity_mismatch")
        if (manifest.get("tree_dirty") is not False or manifest.get("publish_authorized") is not False
                or type(manifest.get("uploads_performed")) is not int or manifest["uploads_performed"] != 0):
            raise RuntimeError("handoff_clean_locked_manifest_required")
        expected, entries = manifest.get("expected_files"), manifest.get("files")
        if (not isinstance(expected, list) or expected != list(version.APP_FILES)
                or not isinstance(entries, dict) or set(entries) != set(expected)):
            raise RuntimeError("handoff_inventory_mismatch")
        for rel in expected:
            entry = entries[rel]
            payload = archive.read(ZIP_WRAPPER + "/" + rel)
            if (not isinstance(entry, dict) or entry.get("present") is not True
                    or type(entry.get("bytes")) is not int or entry["bytes"] != len(payload)
                    or entry.get("sha256") != hashlib.sha256(payload).hexdigest()):
                raise RuntimeError("handoff_manifest_hash_mismatch")
    # Recheck BOTH inputs and their routes around the final digest. A stable
    # ZIP digest alone cannot validate a changed companion or replaced parent.
    recheck_inputs()
    if _sha256(package) != expected_sha256:
        raise RuntimeError("handoff_input_changed")
    recheck_inputs()
    return {"schema": "KHATTRI_STAGED_HANDOFF_CHECK_V1", "integrity": "verified",
            "main_commit": expected_commit, "version": expected_version,
            "zip_sha256": expected_sha256, "cutover_allowed": False,
            "publish_authorized": False, "live_install_touched": False,
            "remaining": ["independent_release_approval", "native_owner_lease_and_stop_checks",
                          "crash_recoverable_cutover_journal", "verified_backup_and_rollback",
                          "native_health_and_restart_acceptance"]}





def verify_cutover_approval(payload: bytes, signature: bytes, public_key_der: bytes, *,
                             trusted_key_sha256: str, expected: dict, now: datetime) -> dict:
    """Authenticate exact cutover pins; caller's external trust root is mandatory.

    No private-key access. A valid signature is not a process lease, native host
    check, permission to publish, or an implemented filesystem executor.
    """
    pins = {"transaction_id", "main_commit", "zip_sha256", "old_inventory_sha256",
            "new_inventory_sha256", "target"}
    if (type(expected) is not dict or set(expected) != pins
            or not isinstance(payload, bytes) or not 0 < len(payload) <= 16384
            or not isinstance(signature, bytes) or len(signature) != 64
            or not isinstance(public_key_der, bytes) or len(public_key_der) != 44
            or public_key_der[:12] != bytes.fromhex("302a300506032b6570032100")
            or not isinstance(trusted_key_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", trusted_key_sha256)
            or hashlib.sha256(public_key_der).hexdigest() != trusted_key_sha256):
        raise RuntimeError("approval_trust_or_input_invalid")
    if (not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None
            or any(not isinstance(expected[k], str) for k in pins)
            or not re.fullmatch(r"[0-9a-f]{32}", expected["transaction_id"])
            or not re.fullmatch(r"[0-9a-f]{40}", expected["main_commit"])
            or any(not re.fullmatch(r"[0-9a-f]{64}", expected[k]) for k in
                   ("zip_sha256", "old_inventory_sha256", "new_inventory_sha256"))
            or expected["old_inventory_sha256"] == expected["new_inventory_sha256"]
            or expected["target"] not in (
                r"D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11",
                r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1")):
        raise RuntimeError("approval_expected_pins_invalid")
    def unique(pairs):
        doc = {}
        for key, value in pairs:
            if key in doc:
                raise ValueError("duplicate approval field")
            doc[key] = value
        return doc
    doc = json.loads(payload, object_pairs_hook=unique)
    if (type(doc) is not dict or set(doc) != pins | {
            "schema", "scope", "issued_utc", "expires_utc", "publish_authorized"}
            or doc.get("schema") != "KHATTRI_CUTOVER_APPROVAL_V1"
            or doc.get("scope") != "packaged_generation_cutover_only"
            or doc.get("publish_authorized") is not False
            or any(doc.get(k) != value for k, value in expected.items())
            or json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() != payload):
        raise RuntimeError("approval_binding_invalid")
    def stamp(raw):
        if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", raw):
            raise RuntimeError("approval_time_invalid")
        return datetime.fromisoformat(raw[:-1] + "+00:00")
    issued, expires = stamp(doc["issued_utc"]), stamp(doc["expires_utc"])
    if not issued <= now < expires or not 0 < (expires-issued).total_seconds() <= 3600:
        raise RuntimeError("approval_window_invalid")
    verifier = _load(REPO_ROOT / "kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py", "cutover_signature")
    ok, _reason = verifier._openssl_ed25519_verify(REPO_ROOT, public_key_der, payload, signature)
    if not ok:
        raise RuntimeError("approval_signature_invalid_or_verifier_unavailable")
    return dict(schema="KHATTRI_CUTOVER_BINDING_CHECK_V1", binding_verified=True,
                approval_sha256=hashlib.sha256(payload).hexdigest(),
                trusted_key_sha256=trusted_key_sha256, pins=dict(expected),
                expires_utc=doc["expires_utc"], activation_allowed=False, publish_authorized=False)


def advance_cutover_transaction(state: dict, event: str, *, binding: dict, checks: dict) -> dict:
    """Pure fail-closed transaction reducer; never performs filesystem operations.

    The caller must freshly verify the signed binding before each attempted
    transition and persist intent BEFORE corresponding IO. Boolean observations
    here are not a native host attestation or a durable journal writer.
    """
    if (type(state) is not dict or set(state) != {"schema", "phase", "transaction_id", "approval_sha256"}
            or state.get("schema") != "KHATTRI_CUTOVER_TRANSACTION_V1"
            or type(binding) is not dict or binding.get("schema") != "KHATTRI_CUTOVER_BINDING_CHECK_V1"
            or binding.get("binding_verified") is not True
            or binding.get("activation_allowed") is not False
            or type(binding.get("pins")) is not dict
            or state.get("transaction_id") != binding["pins"].get("transaction_id")
            or not isinstance(state.get("approval_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", state["approval_sha256"])
            or state["approval_sha256"] != binding.get("approval_sha256")
            or type(checks) is not dict):
        raise RuntimeError("transaction_binding_invalid")
    if any(checks.get(k) is not True for k in ("lease_owned", "route_verified", "quiescent", "halt_scope_clear")):
        raise RuntimeError("transaction_preconditions_unconfirmed")
    transitions = {
        ("prepared", "park_old"): ("old_parked", ("backup_payload_verified", "same_volume")),
        ("old_parked", "activate"): ("new_active", ("backup_payload_verified", "new_payload_verified", "same_volume")),
        ("new_active", "accept_health"): ("health_confirmed", ("backup_payload_verified", "new_payload_verified", "native_health_verified")),
        ("health_confirmed", "commit"): ("committed", ("independent_acceptance_verified", "new_payload_verified", "backup_payload_verified")),
        ("old_parked", "request_rollback"): ("rollback_pending", ("backup_payload_verified",)),
        ("new_active", "request_rollback"): ("rollback_pending", ("backup_payload_verified",)),
        ("health_confirmed", "request_rollback"): ("rollback_pending", ("backup_payload_verified",)),
        ("rollback_pending", "restore_old"): ("rolled_back", ("backup_payload_verified", "old_payload_restored_verified", "same_volume")),
    }
    phase = state.get("phase")
    if not isinstance(phase, str) or not isinstance(event, str) or (phase, event) not in transitions:
        raise RuntimeError("transaction_transition_invalid")
    target, required = transitions[phase, event]
    if any(checks.get(k) is not True for k in required):
        raise RuntimeError("transaction_generation_or_health_unconfirmed")
    return {**state, "phase": target}


def verify_and_advance_cutover_transaction(state: dict, event: str, *, checks: dict,
                                           payload: bytes, signature: bytes,
                                           public_key_der: bytes, trusted_key_sha256: str,
                                           expected: dict, now: datetime) -> dict:
    """Reverify signature, external pins and time on every reducer transition."""
    binding = verify_cutover_approval(payload, signature, public_key_der,
        trusted_key_sha256=trusted_key_sha256, expected=expected, now=now)
    return advance_cutover_transaction(state, event, binding=binding, checks=checks)




def _cutover_canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def _cutover_unique(pairs):
    doc = {}
    for key, value in pairs:
        if key in doc:
            raise ValueError("duplicate cutover field")
        doc[key] = value
    return doc


def _decode_cutover_log(raw: bytes, binding: dict) -> dict:
    canonical, unique, expected = _cutover_canonical, _cutover_unique, binding["pins"]
    if len(raw) > 1048576:
        raise RuntimeError("journal_resource_limit")
    if raw and not raw.endswith(b"\n"):
        raise RuntimeError("journal_torn_tail")
    lines = raw.splitlines()
    if len(lines) > 1000:
        raise RuntimeError("journal_resource_limit")
    sequence, head, previous = 0, "0" * 64, None
    heads = [head]
    initial = dict(schema="KHATTRI_CUTOVER_TRANSACTION_V1", phase="prepared",
                   transaction_id=expected["transaction_id"], approval_sha256=binding["approval_sha256"])
    for line in lines:
        record = json.loads(line, object_pairs_hook=unique)
        fields = {"schema", "sequence", "previous_sha256", "event", "checks", "state", "record_sha256"}
        if type(record) is not dict or set(record) != fields:
            raise RuntimeError("journal_record_invalid")
        digest = record["record_sha256"]
        body = {k:v for k,v in record.items() if k != "record_sha256"}
        if (canonical(record) != line or record["schema"] != "KHATTRI_CUTOVER_LOG_V1"
                or type(record["sequence"]) is not int or record["sequence"] != sequence + 1
                or record["previous_sha256"] != head
                or hashlib.sha256(canonical(body)).hexdigest() != digest
                or type(record["checks"]) is not dict
                or any(type(v) is not bool for v in record["checks"].values())):
            raise RuntimeError("journal_chain_invalid")
        if previous is None:
            if (record["event"] != "prepare" or record["state"] != initial
                    or any(record["checks"].get(k) is not True for k in
                           ("lease_owned", "route_verified", "quiescent", "halt_scope_clear"))):
                raise RuntimeError("journal_initial_state_invalid")
        else:
            result = advance_cutover_transaction(previous, record["event"], binding=binding, checks=record["checks"])
            if result != record["state"]:
                raise RuntimeError("journal_state_invalid")
        previous, sequence, head = record["state"], record["sequence"], digest
        heads.append(head)
    return dict(sequence=sequence, head=head, state=previous, initial=initial, heads=heads)

def _decode_cutover_anchor(raw: bytes, binding: dict) -> dict:
    canonical, unique, expected = _cutover_canonical, _cutover_unique, binding["pins"]
    if len(raw) > 1048576 or len(raw.splitlines()) > 1000:
        raise RuntimeError("anchor_resource_limit")
    if raw and not raw.endswith(b"\n"):
        raise RuntimeError("anchor_torn_tail")
    sequence, journal_head, anchor_head = 0, "0"*64, "0"*64
    heads = [journal_head]
    for line in raw.splitlines():
        record = json.loads(line, object_pairs_hook=unique)
        fields = {"schema", "sequence", "journal_head_sha256", "previous_anchor_sha256",
                  "transaction_id", "approval_sha256", "anchor_sha256"}
        if type(record) is not dict or set(record) != fields:
            raise RuntimeError("anchor_record_invalid")
        body = {k:v for k,v in record.items() if k != "anchor_sha256"}
        if (canonical(record) != line or record["schema"] != "KHATTRI_CUTOVER_ANCHOR_V1"
                or type(record["sequence"]) is not int or record["sequence"] != sequence+1
                or record["previous_anchor_sha256"] != anchor_head
                or record["transaction_id"] != expected["transaction_id"]
                or record["approval_sha256"] != binding["approval_sha256"]
                or not isinstance(record["journal_head_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", record["journal_head_sha256"])
                or hashlib.sha256(canonical(body)).hexdigest() != record["anchor_sha256"]):
            raise RuntimeError("anchor_chain_invalid")
        sequence, journal_head, anchor_head = record["sequence"], record["journal_head_sha256"], record["anchor_sha256"]
        heads.append(journal_head)
    return dict(sequence=sequence, journal_head=journal_head, anchor_head=anchor_head, heads=heads)


def persist_cutover_step(journal: Path, event: str, *, expected_sequence: int,
                          expected_head_sha256: str, checks: dict, payload: bytes,
                          expected_history: tuple[str, ...] | None = None, signature: bytes, public_key_der: bytes, trusted_key_sha256: str,
                          expected: dict, now: datetime) -> dict:
    """Locked, append-only, fsync'd transaction journal; NOT a filesystem executor.

    Caller must retain the returned sequence/head independently. Hash chains alone
    cannot detect rollback of BOTH store and external anchor by a privileged actor.
    A torn tail fails closed; never truncates/repairs a journal to obtain success.
    Native Windows directory durability is unimplemented: refuse before any IO.
    """
    if os.name != "posix":
        raise RuntimeError("journal_native_durability_adapter_required")
    if (type(expected_sequence) is not int or not 0 <= expected_sequence <= 1000
            or not isinstance(expected_head_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_head_sha256)
            or (expected_sequence == 0 and expected_head_sha256 != "0" * 64)):
        raise RuntimeError("journal_anchor_invalid")
    binding = verify_cutover_approval(payload, signature, public_key_der,
        trusted_key_sha256=trusted_key_sha256, expected=expected, now=now)
    if type(checks) is not dict or any(type(v) is not bool for v in checks.values()):
        raise RuntimeError("journal_checks_invalid")
    import fcntl
    journal = journal.absolute()
    inventory = _load(REPO_ROOT / "kit-source-v11.23/app/scripts/kit_version.py", "journal_paths")
    route = tuple(reversed(journal.parent.parents)) + (journal.parent,)
    identities = tuple(inventory._install_dir_identity(p) for p in route)
    directory = os.open(journal.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    fd = None
    def stable():
        if tuple(inventory._install_dir_identity(p) for p in route) != identities:
            raise RuntimeError("journal_route_changed")
        named, opened = os.stat(journal.name, dir_fd=directory, follow_symlinks=False), os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or getattr(named, "st_file_attributes", 0) & 0x400
                or (named.st_dev, named.st_ino) != (opened.st_dev, opened.st_ino)):
            raise RuntimeError("journal_identity_unsafe")
    canonical = _cutover_canonical
    try:
        stable_route = tuple(inventory._install_dir_identity(p) for p in route)
        opened_dir = os.fstat(directory)
        if (stable_route != identities
                or (opened_dir.st_dev, opened_dir.st_ino, opened_dir.st_mode) != identities[-1]):
            raise RuntimeError("journal_route_changed")
        fd = os.open(journal.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stable()
        before = os.fstat(fd)
        if before.st_size > 1048576:
            raise RuntimeError("journal_resource_limit")
        fingerprint = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        chunks, total = [], 0
        while total <= 1048576:
            chunk = os.read(fd, min(65536, 1048577-total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        raw = b"".join(chunks)
        if len(raw) != before.st_size or fingerprint(os.fstat(fd)) != fingerprint(before):
            raise RuntimeError("journal_changed_while_reading")
        decoded = _decode_cutover_log(raw, binding)
        sequence, head, previous, initial = (decoded[k] for k in ("sequence", "head", "state", "initial"))
        if (sequence, head) != (expected_sequence, expected_head_sha256):
            raise RuntimeError("journal_replay_or_stale_anchor")
        if expected_history is not None and tuple(decoded["heads"]) != tuple(expected_history):
            raise RuntimeError("journal_anchor_history_fork")
        if sequence >= 1000:
            raise RuntimeError("journal_resource_limit")
        if previous is None:
            if event != "prepare" or any(checks.get(k) is not True for k in
                    ("lease_owned", "route_verified", "quiescent", "halt_scope_clear")):
                raise RuntimeError("journal_prepare_preconditions_unconfirmed")
            state = initial
        else:
            state = advance_cutover_transaction(previous, event, binding=binding, checks=checks)
        body = dict(schema="KHATTRI_CUTOVER_LOG_V1", sequence=sequence+1,
                    previous_sha256=head, event=event, checks=dict(checks), state=state)
        digest = hashlib.sha256(canonical(body)).hexdigest()
        encoded = canonical({**body, "record_sha256": digest}) + b"\n"
        if len(raw) + len(encoded) > 1048576:
            raise RuntimeError("journal_resource_limit")
        stable()
        if fingerprint(os.fstat(fd)) != fingerprint(before):
            raise RuntimeError("journal_changed_before_append")
        os.fsync(directory)  # Persist file creation before acknowledging any step.
        os.lseek(fd, 0, os.SEEK_END)
        remaining = memoryview(encoded)
        while remaining:
            written = os.write(fd, remaining)
            if written <= 0:
                raise OSError("journal_short_write")
            remaining = remaining[written:]
        os.fsync(fd)
        stable()
        os.fsync(directory)
        return dict(sequence=sequence+1, head_sha256=digest, state=state,
                    filesystem_activation_performed=False, native_windows_ready=False)
    finally:
        if fd is not None:
            os.close(fd)  # OS lock is released even on failure; no stale lock file.
        os.close(directory)



def persist_anchored_cutover_step(journal: Path, anchor: Path, event: str, *,
                                   checks: dict, payload: bytes, signature: bytes,
                                   public_key_der: bytes, trusted_key_sha256: str,
                                   expected: dict, now: datetime) -> dict:
    """Persist journal then separately stored anchor, under an anchor OS lock.

    Separate directories/identities, not hardware anti-rollback or two-phase
    commit. Journal-ahead/anchor-ahead/torn writes HOLD without reanchoring.
    Windows fails closed. No live generation operations are performed.
    """
    if os.name != "posix":
        raise RuntimeError("anchor_native_durability_adapter_required")
    binding = verify_cutover_approval(payload, signature, public_key_der,
        trusted_key_sha256=trusted_key_sha256, expected=expected, now=now)
    journal, anchor = journal.absolute(), anchor.absolute()
    # Caller provisions an independent directory; never create/reconstruct a
    # missing anchor for an existing journal, even if that journal looks valid.
    if (journal.parent == anchor.parent or journal.parent in anchor.parents
            or anchor.parent in journal.parents):
        raise RuntimeError("anchor_storage_not_separate")
    inventory = _load(REPO_ROOT / "kit-source-v11.23/app/scripts/kit_version.py", "anchor_paths")
    route = tuple(reversed(anchor.parent.parents)) + (anchor.parent,)
    identities = tuple(inventory._install_dir_identity(p) for p in route)
    journal_route = tuple(reversed(journal.parent.parents)) + (journal.parent,)
    journal_ids = tuple(inventory._install_dir_identity(p) for p in journal_route)
    if identities[-1][:2] == journal_ids[-1][:2]:
        raise RuntimeError("anchor_storage_not_separate")
    directory = os.open(anchor.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    fd = None
    import fcntl
    canonical = _cutover_canonical
    def stable():
        if (tuple(inventory._install_dir_identity(p) for p in route) != identities
                or tuple(inventory._install_dir_identity(p) for p in journal_route) != journal_ids):
            raise RuntimeError("anchor_route_changed")
        opened, named = os.fstat(fd), os.stat(anchor.name, dir_fd=directory, follow_symlinks=False)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino)):
            raise RuntimeError("anchor_file_unsafe")
    fingerprint = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    try:
        opened = os.fstat(directory)
        if ((opened.st_dev, opened.st_ino, opened.st_mode) != identities[-1]
                or tuple(inventory._install_dir_identity(p) for p in route) != identities):
            raise RuntimeError("anchor_route_changed")
        try:
            anchor.lstat()
        except FileNotFoundError:
            try:
                journal.lstat()
            except FileNotFoundError:
                pass
            else:
                raise RuntimeError("anchor_missing_for_existing_journal")
        fd = os.open(anchor.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stable()
        before = os.fstat(fd)
        if before.st_size > 1048576:
            raise RuntimeError("anchor_resource_limit")
        raw, chunks = b"", []
        while len(raw) <= 1048576:
            chunk = os.read(fd, min(65536, 1048577-len(raw)))
            if not chunk:
                break
            chunks.append(chunk)
            raw = b"".join(chunks)
        if len(raw) != before.st_size or fingerprint(os.fstat(fd)) != fingerprint(before):
            raise RuntimeError("anchor_changed")
        decoded = _decode_cutover_anchor(raw, binding)
        sequence, journal_head, anchor_head = (decoded[k] for k in ("sequence", "journal_head", "anchor_head"))
        if sequence >= 1000 or len(raw) > 1048576-4096:
            raise RuntimeError("anchor_resource_limit")
        # Persist anchor creation before the journal; any later split-store
        # failure is detectable and never repaired by assuming successful IO.
        stable()
        os.fsync(directory)
        result = persist_cutover_step(journal, event, expected_sequence=sequence,
            expected_head_sha256=journal_head, expected_history=tuple(decoded["heads"]), checks=checks, payload=payload,
            signature=signature, public_key_der=public_key_der,
            trusted_key_sha256=trusted_key_sha256, expected=expected, now=now)
        stable()
        if fingerprint(os.fstat(fd)) != fingerprint(before):
            raise RuntimeError("anchor_changed")
        body = dict(schema="KHATTRI_CUTOVER_ANCHOR_V1", sequence=result["sequence"],
            journal_head_sha256=result["head_sha256"], previous_anchor_sha256=anchor_head,
            transaction_id=expected["transaction_id"], approval_sha256=binding["approval_sha256"])
        digest = hashlib.sha256(canonical(body)).hexdigest()
        encoded = canonical({**body, "anchor_sha256":digest}) + b"\n"
        os.lseek(fd, 0, os.SEEK_END)
        remaining = memoryview(encoded)
        while remaining:
            written = os.write(fd, remaining)
            if written <= 0:
                raise OSError("anchor_short_write")
            remaining = remaining[written:]
        os.fsync(fd)
        stable()
        os.fsync(directory)
        return {**result, "anchor_sha256":digest, "independent_directory_anchor_persisted":True,
                "hardware_rollback_protected":False}
    finally:
        if fd is not None:
            os.close(fd)
        os.close(directory)



def inspect_cutover_stores(journal: Path, anchor: Path, *, payload: bytes, signature: bytes,
                            public_key_der: bytes, trusted_key_sha256: str,
                            expected: dict, now: datetime) -> dict:
    """Read-only locked split-store diagnosis, never repair or reanchor.

    Fresh independently pinned approval required. Valid-but-divergent histories
    return a HOLD disposition; malformed/unsafe/busy inputs raise and stay intact.
    """
    if os.name != "posix":
        raise RuntimeError("recovery_native_storage_adapter_required")
    binding = verify_cutover_approval(payload, signature, public_key_der,
        trusted_key_sha256=trusted_key_sha256, expected=expected, now=now)
    journal, anchor = journal.absolute(), anchor.absolute()
    if (journal.parent == anchor.parent or journal.parent in anchor.parents
            or anchor.parent in journal.parents):
        raise RuntimeError("recovery_storage_not_separate")
    import fcntl
    inventory = _load(REPO_ROOT / "kit-source-v11.23/app/scripts/kit_version.py", "recovery_store_paths")
    routes = {p:tuple(reversed(p.parent.parents))+(p.parent,) for p in (anchor,journal)}
    ids = {p:tuple(inventory._install_dir_identity(a) for a in route) for p,route in routes.items()}
    if ids[anchor][-1][:2] == ids[journal][-1][:2]:
        raise RuntimeError("recovery_storage_not_separate")
    handles, snapshots = {}, {}
    fingerprint = lambda st: (st.st_dev,st.st_ino,st.st_mode,st.st_nlink,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    def stable():
        for path, route in routes.items():
            if tuple(inventory._install_dir_identity(a) for a in route) != ids[path]:
                raise RuntimeError("recovery_store_route_changed")
            if handles.get(path) is None:
                try:path.lstat()
                except FileNotFoundError:continue
                raise RuntimeError("recovery_store_appeared")
            if (fingerprint(path.lstat()) != snapshots[path]
                    or fingerprint(os.fstat(handles[path])) != snapshots[path]):
                raise RuntimeError("recovery_store_changed")
    try:
        raw = {}
        # Same lock order as writer: anchor, then journal. No lock files/creation.
        for path in (anchor,journal):
            try:
                fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            except FileNotFoundError:
                handles[path]=None;raw[path]=None;continue
            handles[path]=fd
            fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1048576:
                raise RuntimeError("recovery_store_unsafe")
            snapshots[path]=fingerprint(info)
            if fingerprint(path.lstat()) != snapshots[path]:
                raise RuntimeError("recovery_store_changed")
            chunks,total=[],0
            while total<=1048576:
                chunk=os.read(fd,min(65536,1048577-total))
                if not chunk:break
                chunks.append(chunk);total+=len(chunk)
            raw[path]=b"".join(chunks)
            if len(raw[path])!=info.st_size:
                raise RuntimeError("recovery_store_changed")
        stable()
        j = _decode_cutover_log(raw[journal],binding) if raw[journal] is not None else None
        a = _decode_cutover_anchor(raw[anchor],binding) if raw[anchor] is not None else None
        if j is None and a is None: disposition="not_started"
        elif j is None: disposition="hold_journal_missing"
        elif a is None: disposition="hold_anchor_missing"
        elif any(j["heads"][i] != head for i,head in enumerate(a["heads"]) if i<len(j["heads"])):
            disposition="hold_history_fork"
        elif a["sequence"] > j["sequence"]: disposition="hold_journal_behind_anchor"
        elif j["sequence"] == a["sequence"]:
            disposition="synchronized" if j["sequence"] else "uninitialized"
        elif j["sequence"] == a["sequence"]+1: disposition="hold_journal_ahead_one_step"
        else: disposition="hold_journal_ahead_multiple_steps"
        stable()
        return dict(schema="KHATTRI_SPLIT_STORE_INSPECTION_V1", disposition=disposition,
            journal_sequence=j["sequence"] if j else None, anchor_sequence=a["sequence"] if a else None,
            phase=j["state"]["phase"] if j and j["state"] else None,
            stores_synchronized=disposition=="synchronized", recovery_authorized=False,
            activation_allowed=False, rollback_allowed=False, stores_modified=False,
            hardware_rollback_protected=False)
    finally:
        for fd in handles.values():
            if fd is not None:os.close(fd)


def _generation_scope() -> tuple[str, ...]:
    """Trusted checkout inventory, never filesystem paths taken from a ZIP/index."""
    source = REPO_ROOT / "kit-source-v11.23"
    names = {p.relative_to(source).as_posix() for p in _kit_files(source)}
    names.update((MANIFEST_NAME, INDEX_NAME, *(p.as_posix() for p in WORKER_KIT_TARGETS),
                  *("app/pwa/" + name for name in PHONE_ASSET_NAMES)))
    for rel in names:
        parts = rel.split("/")
        if (any(p in ("", ".", "..") or p.casefold() in
                ("runtime", ".git", "secrets", "vault", "google_drive") for p in parts)
                or "\\" in rel or ":" in rel
                or any(p.casefold().startswith(".env") for p in parts)
                or Path(rel).suffix.lower() in (".pem", ".key", ".enc", ".dpapi", ".pfx", ".p12")):
            raise RuntimeError("generation_scope_not_public_payload")
    return tuple(sorted(names))


def verify_packaged_generation(package: Path, companion: Path, generation: Path, *,
                                expected_sha256: str, expected_commit: str,
                                expected_version: str, role: str = "staged") -> dict:
    """Verify all shipped bytes for backup/activation review, never mutable state.

    Fixed checkout inventory must equal the package inventory. No ZIP-selected
    path is opened on disk. No manifest-only or partial-generation success.
    """
    if role not in ("staged", "backup", "active"):
        raise RuntimeError("generation_role_invalid")
    validate_staged_package(package, companion, expected_sha256=expected_sha256,
                            expected_commit=expected_commit, expected_version=expected_version)
    scope = _generation_scope()
    members = {}
    with zipfile.ZipFile(package) as archive:
        prefix = ZIP_WRAPPER + "/"
        if {i.filename[len(prefix):] for i in archive.infolist()} != set(scope):
            raise RuntimeError("generation_package_scope_mismatch")
        for rel in scope:
            raw = archive.read(prefix + rel)
            members[rel] = hashlib.sha256(raw).hexdigest(), len(raw)
    inventory = _load(REPO_ROOT / "kit-source-v11.23/app/scripts/kit_version.py", "generation_inventory")
    count, recheck = inventory._compare_fixed_files(generation.absolute(), scope, members)
    if _sha256(package) != expected_sha256:
        raise RuntimeError("generation_package_changed")
    recheck()
    # An immutable digest for exactly the verified packaged generation, including
    # the manifest/index and all shipped files (not just the 47 manifest rows).
    inventory_sha = hashlib.sha256(json.dumps(members, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return dict(schema="KHATTRI_PACKAGED_GENERATION_CHECK_V1", role=role,
                packaged_generation_verified=True, checked_files=count,
                payload_inventory_sha256=inventory_sha, zip_sha256=expected_sha256,
                main_commit=expected_commit, version=expected_version,
                unpackaged_state_verified=False, extra_files_verified=False,
                activation_allowed=False, rollback_allowed=False, live_install_modified=False)


def inspect_cutover_recovery(journal: Path, active_manifest: Path, backup_manifest: Path, *,
                             old_sha256: str, new_sha256: str, expected_version: str) -> dict:
    """Inspect crash state without executing a transaction or trusting journal paths.

    Manifest locations and digests are supplied independently of the journal.
    Hashes identify manifests only, NOT the integrity/approval of whole generations.
    No recommended disposition grants authority to rename, start or clear a halt.
    """
    _build_minor(expected_version)
    if (not all(re.fullmatch(r"[0-9a-f]{64}", p or "") for p in (old_sha256, new_sha256))
            or old_sha256 == new_sha256):
        raise RuntimeError("recovery_independent_pins_required")

    def read(path, *, optional=False):
        path = path.absolute()
        for ancestor in reversed(path.parents):
            info = ancestor.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise RuntimeError("recovery_path_unsafe")
        try:
            before = path.lstat()
        except FileNotFoundError:
            if optional:
                return None
            raise
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_size > 262144 or getattr(before, "st_file_attributes", 0) & 0x400):
            raise RuntimeError("recovery_input_unsafe")
        fields = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_nlink)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if fields(os.fstat(stream.fileno())) != fields(before):
                raise RuntimeError("recovery_input_changed")
            raw = stream.read(262145)
            after = os.fstat(stream.fileno())
        if len(raw) != before.st_size or fields(before) != fields(after) or fields(path.lstat()) != fields(before):
            raise RuntimeError("recovery_input_changed")
        return raw

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate recovery field")
            result[key] = value
        return result

    raw = read(journal)
    doc = json.loads(raw, object_pairs_hook=unique)
    fields = {"schema", "transaction_id", "phase", "old_manifest_sha256", "new_manifest_sha256", "version"}
    phases = {"prepared", "old_parked", "new_active", "health_confirmed", "committed", "rollback_pending", "rolled_back"}
    if (not isinstance(doc, dict) or set(doc) != fields
            or doc.get("schema") != "KHATTRI_CUTOVER_JOURNAL_V1"
            or not isinstance(doc.get("transaction_id"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", doc["transaction_id"])
            or not isinstance(doc.get("phase"), str) or doc["phase"] not in phases
            or doc.get("version") != expected_version
            or doc.get("old_manifest_sha256") != old_sha256
            or doc.get("new_manifest_sha256") != new_sha256):
        raise RuntimeError("recovery_journal_invalid")
    active, backup = read(active_manifest, optional=True), read(backup_manifest, optional=True)
    digest = lambda raw: hashlib.sha256(raw).hexdigest() if raw is not None else None
    a, b, phase = digest(active), digest(backup), doc["phase"]
    disposition = "hold_inconsistent_state"
    if phase == "prepared" and a == old_sha256 and b in (None, old_sha256):
        disposition = "old_generation_manifest_present"
    elif phase in ("old_parked", "rollback_pending") and a in (None, new_sha256) and b == old_sha256:
        disposition = "backup_manifest_available_for_reviewed_restore"
    elif phase in ("new_active", "health_confirmed", "committed") and a == new_sha256 and b == old_sha256:
        disposition = {"new_active": "health_acceptance_required", "health_confirmed": "independent_acceptance_required",
                       "committed": "committed_manifest_pair_observed"}[phase]
    elif phase == "rolled_back" and a == old_sha256 and b in (None, old_sha256):
        disposition = "rollback_manifest_observed"
    # Re-observe all inputs before reporting; no receipt is a lease for later writes.
    if read(journal) != raw or read(active_manifest, optional=True) != active or read(backup_manifest, optional=True) != backup:
        raise RuntimeError("recovery_input_changed")
    return dict(schema="KHATTRI_CUTOVER_RECOVERY_INSPECTION_V1", phase=phase,
                disposition=disposition, cutover_allowed=False, rollback_allowed=False,
                whole_generation_verified=False, live_install_modified=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministically build a v11 laptop kit.")
    ap.add_argument("--inspect-cutover-stores", type=Path, help="Read-only signed JSONL journal/anchor diagnosis; never repairs")
    ap.add_argument("--anchor-store", type=Path)
    ap.add_argument("--approval-json", help="Canonical public cutover approval JSON, not a credential")
    ap.add_argument("--approval-signature-hex", help="Public detached Ed25519 signature")
    ap.add_argument("--approval-public-key-hex", help="Public Ed25519 SPKI DER bytes, never a private key")
    ap.add_argument("--trusted-key-sha256", help="Independently trusted public-key fingerprint")
    ap.add_argument("--expected-cutover-pins", help="Independent JSON transaction/commit/ZIP/inventory/target pins")
    ap.add_argument("--inspect-cutover-journal", type=Path, help="Read-only crash journal/manifest observation")
    ap.add_argument("--active-manifest", type=Path)
    ap.add_argument("--backup-manifest", type=Path)
    ap.add_argument("--old-manifest-sha256")
    ap.add_argument("--new-manifest-sha256")
    ap.add_argument("--generation-root", type=Path, help="Compare all shipped bytes, never writes")
    ap.add_argument("--generation-role", choices=("staged", "backup", "active"), default="staged")
    ap.add_argument("--check-package", type=Path, help="Read-only staged ZIP handoff check; never applies")
    ap.add_argument("--companion", type=Path, help="Staged SHA256 companion index")
    ap.add_argument("--expected-sha256", help="Independently reviewed ZIP digest")
    ap.add_argument("--offline-demo", action="store_true", help="Build separate portable offline monitor, never an update release")
    ap.add_argument("--version", required=True, help="Full version, e.g. 11.14.0")
    ap.add_argument("--kit-source", default=None, help="Kit source dir (default kit-source-v11.<minor>/)")
    ap.add_argument("--main-commit", default=None, help="Requested build source commit (default: git HEAD)")
    ap.add_argument("--require-clean-pin", action="store_true",
                    help="Refuse before output unless the explicit full commit matches a clean source checkout")
    ap.add_argument("--notes", default="", help="Release notes for VERSION.json")
    ap.add_argument("--timestamp", default=None, help="Build stamp ISO (default: now UTC)")
    ap.add_argument("--out-dir", default="dist", help="Output dir (default dist/)")
    args = ap.parse_args(argv)

    recovery_args = (args.active_manifest, args.backup_manifest, args.old_manifest_sha256, args.new_manifest_sha256)
    store_args = (args.anchor_store, args.approval_json, args.approval_signature_hex,
                  args.approval_public_key_hex, args.trusted_key_sha256, args.expected_cutover_pins)
    if args.inspect_cutover_stores is not None:
        if (not all(store_args) or args.inspect_cutover_journal is not None
                or any(value is not None for value in recovery_args)
                or args.check_package or args.offline_demo or args.require_clean_pin
                or args.companion or args.expected_sha256 or args.generation_root
                or args.generation_role != "staged" or args.main_commit or args.kit_source
                or args.timestamp or args.notes or args.out_dir != "dist"):
            ap.error("store inspection requires public approval and independent pins; no build/check modes")
        try:
            _build_minor(args.version)
            if (len(args.approval_json) > 16384 or len(args.expected_cutover_pins) > 16384
                    or not re.fullmatch(r"[0-9a-f]{128}", args.approval_signature_hex)
                    or not re.fullmatch(r"[0-9a-f]{88}", args.approval_public_key_hex)):
                raise RuntimeError("inspection_public_inputs_invalid")
            report = inspect_cutover_stores(args.inspect_cutover_stores, args.anchor_store,
                payload=args.approval_json.encode("utf-8"),
                signature=bytes.fromhex(args.approval_signature_hex),
                public_key_der=bytes.fromhex(args.approval_public_key_hex),
                trusted_key_sha256=args.trusted_key_sha256,
                expected=json.loads(args.expected_cutover_pins, object_pairs_hook=_cutover_unique),
                now=datetime.now(timezone.utc))
        except (OSError, ValueError, RuntimeError, RecursionError):
            print("KIT_RECOVERY_HOLD reason=invalid_or_unavailable_stores")
            return 1
        print(json.dumps(report, sort_keys=True))
        return 0 if report["disposition"] in ("not_started", "uninitialized", "synchronized") else 1
    if any(value is not None for value in store_args):
        ap.error("store approval arguments require inspect-cutover-stores")
    if args.inspect_cutover_journal is not None:
        if (not all(recovery_args) or args.check_package or args.offline_demo or args.require_clean_pin
                or args.companion or args.expected_sha256 or args.generation_root):
            ap.error("journal inspection requires independent manifest paths and pins; no build/check modes")
        try:
            report = inspect_cutover_recovery(args.inspect_cutover_journal, args.active_manifest,
                args.backup_manifest, old_sha256=args.old_manifest_sha256,
                new_sha256=args.new_manifest_sha256, expected_version=args.version)
        except (OSError, ValueError, RuntimeError, RecursionError):
            print("KIT_RECOVERY_HOLD reason=invalid_or_unavailable_state")
            return 1
        print(json.dumps(report, sort_keys=True))
        return 0 if report["disposition"] != "hold_inconsistent_state" else 1
    if any(value is not None for value in recovery_args):
        ap.error("recovery arguments require inspect-cutover-journal")
    if args.check_package is not None:
        if (args.companion is None or args.expected_sha256 is None or args.main_commit is None
                or args.offline_demo or args.require_clean_pin):
            ap.error("check-package requires companion, expected-sha256, main-commit and version; no build modes")
        try:
            if args.generation_root is not None:
                report = verify_packaged_generation(args.check_package, args.companion, args.generation_root,
                    expected_sha256=args.expected_sha256, expected_commit=args.main_commit,
                    expected_version=args.version, role=args.generation_role)
            else:
                report = validate_staged_package(args.check_package, args.companion,
                    expected_sha256=args.expected_sha256, expected_commit=args.main_commit,
                    expected_version=args.version)
        except (OSError, RuntimeError, ValueError, KeyError, zipfile.BadZipFile):
            print("KIT_HANDOFF_HOLD reason=package_validation_failed cutover_allowed=false")
            return 1
        print(json.dumps(report, sort_keys=True))
        return 0
    if args.companion is not None or args.expected_sha256 is not None or args.generation_root is not None or args.generation_role != "staged":
        ap.error("handoff pins require check-package")
    version = args.version.strip()
    try:
        minor = _build_minor(version)
    except RuntimeError:
        print(f"KIT_BUILD_REFUSED reason=version_invalid value={version!r}")
        return 1
    kit_source = Path(args.kit_source) if args.kit_source else REPO_ROOT / f"kit-source-v11.{minor}"
    if not kit_source.is_dir():
        print(f"KIT_BUILD_REFUSED reason=kit_source_missing path={kit_source}")
        return 1
    try:
        # fromisoformat normalizes invalid offset minutes/seconds. Check raw
        # components first so the stored build label cannot conceal bad input.
        offset = (re.search(r'[+-]([0-9]{2})(?::?([0-9]{2}))?(?::?([0-9]{2})(?:\.[0-9]{1,6})?)?$',
                            args.timestamp) if args.timestamp else None)
        if offset and (int(offset[1]) > 23 or int(offset[2] or '0') > 59
                       or int(offset[3] or '0') > 59):
            raise ValueError("invalid_build_timezone_components")
        timestamp = (datetime.fromisoformat(args.timestamp) if args.timestamp
                     else datetime.now(timezone.utc))
        if (timestamp.tzinfo is None or timestamp.utcoffset() is None
                or (args.timestamp and args.timestamp.endswith(('-00:00', '-0000', '-00')))):
            raise ValueError("explicit_known_build_timezone_required")
    except ValueError:
        print(f"KIT_BUILD_REFUSED reason=timestamp_invalid value={args.timestamp!r}")
        return 1
    if args.require_clean_pin and not args.main_commit:
        print("KIT_BUILD_REFUSED reason=explicit_main_commit_required")
        return 1
    if args.offline_demo:
        if args.require_clean_pin or args.main_commit:
            ap.error("offline demo is not a pinned release")
        result = build_offline_demo(kit_source=kit_source, version=version, out_dir=Path(args.out_dir))
        print(json.dumps(result, sort_keys=True))
        return 0
    try:
        result = build(kit_source=kit_source, version=version,
                       main_commit=args.main_commit or _git_head(),
                       notes=args.notes, timestamp=timestamp,
                       out_dir=Path(args.out_dir), require_clean_pin=args.require_clean_pin)
    except (OSError, RuntimeError) as exc:
        print(f"KIT_BUILD_FAILED err={type(exc).__name__} detail={str(exc)[:300]}")
        return 1
    print(f"KIT_BUILD_OK version={result['version']} previous={result['previous']} "
          f"files={result['files']} zip_bytes={result['zip_bytes']} "
          f"zip_sha256={result['zip_sha256']}")
    print(f"KIT_BUILD_TRIO zip={result['zip']} companion={result['companion']} readme={result['readme']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
