#!/usr/bin/env python3
"""Deterministic builder for the KHATTRI SUPREME V1 laptop kit.

Builds ``KHATTRI-SUPREME-V1.<minor>-Laptop-Kit.zip`` +
``SHA256-KHATTRI-SUPREME-V1.<minor>.txt`` (+ release README) from versioned sources only:

  * kit source tree   = ``kit-source-v11.<minor>/`` in this repo
  * worker bytes      = ``deployment/ch1_ch2_worker/worker.py`` in this repo
    (laid down at BOTH ``app/deployment/ch1_ch2_worker/worker.py`` and
    ``app/scripts/laptop_24x7_worker.py``, exactly like v11.13 shipped)

Zero manual Drive-zip downloads, zero hand edits. Same inputs + same
``--timestamp`` = byte-identical zip (sorted members, fixed ZipInfo
timestamps, fixed unix attributes, fixed VERSION ``built_utc``).

Pipeline (fails closed at every step):

  1. Assemble a staging tree (kit source minus ``.gitkeep`` + worker overlay).
  2. Rebuild ``VERSION.json`` with the kit's OWN ``kit_version.build_manifest``
     (previous version carried over, ``main_commit`` recorded).
  3. Regenerate ``SHA256-KHATTRI-SUPREME-V1.txt`` over every staged file (sorted).
  4. ``kit_version.check_kit`` on the staged tree must be rc 0.
  5. Write the deterministic zip (members wrapped in ``KHATTRI-SUPREME-V1/``).
  6. Self-verify with the kit's OWN ``auto_updater.verify_zip_against_index``
     against the companion index (the exact gate the laptop runs).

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
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER_REPO_REL = Path("deployment/ch1_ch2_worker/worker.py")
WORKER_KIT_TARGETS = (
    Path("app/deployment/ch1_ch2_worker/worker.py"),
    Path("app/scripts/laptop_24x7_worker.py"),
)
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


def _reject_symlink_tree(root: Path) -> None:
    """Refuse symlinked kit inputs; never let staging dereference them."""
    # The root itself may be plain while an ancestor redirects the whole tree.
    _reject_symlink_path(root)
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError(f"kit_source_not_plain_directory path={root}")
    for directory, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        for name in (*dirnames, *filenames):
            candidate = Path(directory) / name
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
        return head if head else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def _git_dirty() -> bool:
    try:
        out = subprocess.run(["git", "status", "--porcelain"], capture_output=True,
                             text=True, cwd=REPO_ROOT, timeout=30, check=False)
        return bool((out.stdout or "").strip())
    except (OSError, subprocess.TimeoutExpired):
        return True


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


def build(*, kit_source: Path, version: str, main_commit: str, notes: str,
          timestamp: datetime, out_dir: Path) -> dict:
    minor = version.strip().lstrip("v").split(".")[1]
    zip_name = f"KHATTRI-SUPREME-V1.{minor}-Laptop-Kit.zip"
    companion_name = f"SHA256-KHATTRI-SUPREME-V1.{minor}.txt"
    readme_name = f"README-KHATTRI-SUPREME-V1.{minor}.txt"

    _reject_symlink_tree(kit_source)
    _reject_symlink_path(out_dir)
    worker_src = REPO_ROOT / WORKER_REPO_REL
    if not worker_src.is_file():
        raise FileNotFoundError(f"repo worker missing: {worker_src}")
    worker_bytes = worker_src.read_bytes()
    worker_sha = hashlib.sha256(worker_bytes).hexdigest()

    tmp = Path(tempfile.mkdtemp(prefix="kitbuild-"))
    try:
        staging = tmp / "kit"
        # Preserve links during copy and reject them before any kit code is
        # loaded; never dereference a source-tree link into the release staging area.
        shutil.copytree(kit_source, staging, symlinks=True,
                        ignore=shutil.ignore_patterns(".gitkeep"))
        _reject_symlink_tree(staging)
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
        # Deterministic build stamp (same timestamp => same bytes).
        manifest["built_utc"] = timestamp.replace(microsecond=0).isoformat()
        manifest["builder"] = "tools/build_laptop_kit.py"
        manifest["worker_sha256"] = worker_sha
        manifest["tree_dirty"] = _git_dirty()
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

        out_dir.mkdir(parents=True, exist_ok=True)
        _reject_symlink_path(out_dir)
        zip_path = out_dir / zip_name
        companion_path = out_dir / companion_name
        readme_path = out_dir / readme_name
        for artifact in (zip_path, companion_path, readme_path):
            _reject_symlink_path(artifact)
        dt = timestamp.astimezone(timezone.utc).timetuple()[:6]
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for p in sorted(files + [staging / INDEX_NAME],
                            key=lambda q: q.relative_to(staging).as_posix()):
                rel = p.relative_to(staging).as_posix()
                info = zipfile.ZipInfo(f"{ZIP_WRAPPER}/{rel}", date_time=dt)
                info.create_system = 0
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, p.read_bytes())

        _reject_symlink_path(companion_path)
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
        readme_path = out_dir / readme_name
        readme_path.write_text(readme_body, encoding="utf-8")
        return {
            "version": version, "previous": previous,
            "zip": str(zip_path), "zip_bytes": zip_path.stat().st_size,
            "zip_sha256": zip_sha, "companion": str(companion_path),
            "readme": str(readme_path), "files": len(files),
            "check_notes": check_notes[:3],
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministically build a v11 laptop kit.")
    ap.add_argument("--version", required=True, help="Full version, e.g. 11.14.0")
    ap.add_argument("--kit-source", default=None, help="Kit source dir (default kit-source-v11.<minor>/)")
    ap.add_argument("--main-commit", default=None, help="Repo commit (default: git HEAD)")
    ap.add_argument("--notes", default="", help="Release notes for VERSION.json")
    ap.add_argument("--timestamp", default=None, help="Build stamp ISO (default: now UTC)")
    ap.add_argument("--out-dir", default="dist", help="Output dir (default dist/)")
    args = ap.parse_args(argv)

    version = args.version.strip()
    try:
        major, minor, _patch = version.lstrip("v").split(".")
        int(major), int(minor)
    except (ValueError, AttributeError):
        print(f"KIT_BUILD_REFUSED reason=version_invalid value={version!r}")
        return 1
    kit_source = Path(args.kit_source) if args.kit_source else REPO_ROOT / f"kit-source-v11.{minor}"
    if not kit_source.is_dir():
        print(f"KIT_BUILD_REFUSED reason=kit_source_missing path={kit_source}")
        return 1
    try:
        timestamp = (datetime.fromisoformat(args.timestamp) if args.timestamp
                     else datetime.now(timezone.utc))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
    except ValueError:
        print(f"KIT_BUILD_REFUSED reason=timestamp_invalid value={args.timestamp!r}")
        return 1
    try:
        result = build(kit_source=kit_source, version=version,
                       main_commit=args.main_commit or _git_head(),
                       notes=args.notes, timestamp=timestamp,
                       out_dir=Path(args.out_dir))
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
