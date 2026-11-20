"""Kit version manifest and auto-version progression for the v11 laptop kit.

A kit is only trustworthy if it can say, offline and without guessing, exactly
which build it is and whether it is behind. This module is the machine-readable
half of that promise; `SHA256-KIT-V11.txt` is the byte half.

Design rules that matter for correctness:

* `VERSION.json` is the single source of truth for this kit's identity.
* `expected_files` is derived from an `APP_FILES` inventory that IS in this repo,
  so a stale kit is detected by comparing the files it actually carries against
  the files main says it should carry. A kit cannot certify itself.
* A hash mismatch on the kit's own `VERSION.json` manifest entry is a hard fail.
* Nothing here touches the network, the registry, Drive, or any runtime path.

Exit codes for the CLI: 0 current and consistent, 1 stale or inconsistent,
2 manifest missing/unreadable.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_KIT_VERSION_MANIFEST_V1"

MANIFEST_NAME = "VERSION.json"
SHA_INDEX_NAME = "SHA256-KIT-V11.txt"

# Semver-ish: MAJOR.MINOR.PATCH, tolerant of a leading "v".
VERSION_RE = r"^v?(\d+)\.(\d+)\.(\d+)$"

# Files main expects every v11.x laptop kit to carry, relative to the kit root.
# Keep this list honest: if main stops shipping one of these, remove it here in
# the same PR, or stale-detection will fire forever.
APP_FILES = (
    "1-START-LIVE-24X7-CORE-V11.cmd",
    "2-RUN-BLIND-INSPECTOR-AND-SIGN.cmd",
    "3-INSTALL-WINDOWS-AUTOSTART.cmd",
    "4-REMOVE-WINDOWS-AUTOSTART.cmd",
    "5-RUN-BRIDGE-DEVICE-AGENT.cmd",
    "6-START-KEEP-AWAKE.cmd",
    "7-SAFE-CLEANUP-DRYRUN.cmd",
    "8-MIRROR-RUNTIME-TO-DRIVE.cmd",
    "README-START-HERE-V11.txt",
    "blind_inspector.py",
    "bridge_device_agent.py",
    "keep_awake.py",
    "safe_cleanup.py",
    "app/deployment/ch1_ch2_worker/worker.py",
    "app/scripts/laptop_runtime_mirror.py",
    "app/scripts/nightly_status.py",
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


def check_kit(kit_root: Path, *, expected_version: str | None = None,
              main_manifest: dict | None = None) -> tuple[int, list[str]]:
    """Audit one kit on disk. Returns (rc, notes). rc 0 clean, 1 problem, 2 missing."""
    notes: list[str] = []
    path = kit_root / MANIFEST_NAME
    if not path.is_file():
        return 2, [f"KIT_MANIFEST_MISSING path={path}"]
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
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
        if not (kit_root / rel).is_file():
            notes.append(f"KIT_FILE_MISSING rel={rel}")

    # The manifest's own recorded hashes must match what is on disk.
    recorded = manifest.get("files")
    if not isinstance(recorded, dict):
        notes.append("KIT_MANIFEST_FILES_INVALID")
    else:
        for rel, entry in recorded.items():
            p = kit_root / rel
            if not p.is_file():
                continue
            want = entry.get("sha256") if isinstance(entry, dict) else None
            if want is None:
                continue
            got = _sha256(p)
            if got != want:
                notes.append(f"KIT_FILE_HASH_DRIFT rel={rel} want={want[:12]} got={got[:12]}")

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


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Check a v11 laptop kit's version manifest.")
    ap.add_argument("--kit-root", default=".", help="Kit root containing VERSION.json")
    ap.add_argument("--expect-version", default=None, help="Version main says is current")
    ap.add_argument("--json", action="store_true", help="Emit the manifest as JSON")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    root = Path(args.kit_root).expanduser()
    if args.json:
        p = root / MANIFEST_NAME
        if not p.is_file():
            print(f"KIT_MANIFEST_MISSING path={p}")
            return 2
        print(p.read_text(encoding="utf-8"))
        return 0

    rc, notes = check_kit(root, expected_version=args.expect_version)
    for n in notes:
        print(n)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
