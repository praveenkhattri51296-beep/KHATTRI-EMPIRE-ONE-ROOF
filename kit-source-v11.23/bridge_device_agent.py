#!/usr/bin/env python3
"""Khattri Bridge Device Agent v11.11 — outbound-only, read-only metadata inventory.

Contract: config/laptop-owner-approval-bridge-contract.json
  device_initiated_outbound_only: true
  inbound_listener: false
  reads_file_contents: false        (default; --hash opts in for SAFE paths only)
  opens_encrypted_vaults: false
  requests_vault_passphrase: false
  moves/deletes/changes permissions: false

Writes ONE manifest into KHATTRI-BLIND-OUTPUT/SAFE-UPLOAD-TO-DRIVE/.
It never connects to the internet: the Owner carries the manifest to Drive.
--status-only instead reads fixed kit/runtime status through the exact reviewed
local implementation; no inventory, content hashing, writes or process control.
"""
from __future__ import annotations
import argparse
import hashlib, json, os, stat, sys
from datetime import datetime, timezone
from pathlib import Path

AGENT_VERSION = "11.11"
STOP_ROOTS = (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1])


class ScanStopped(RuntimeError):
    """An explicit STOP prevents further inventory or output creation."""


def _check_stop() -> None:
    if (os.environ.get("CONTROL_PLANE_STOP", "").strip().lower()
            in {"1", "true", "yes", "stop"} or
            any(os.path.lexists(root / "STOP") for root in STOP_ROOTS)):
        raise ScanStopped("BRIDGE_AGENT_STOPPED")

# Every token/credential/OAuth name the kit must never enumerate.
SECRET_NAMES = (
    # Match broad credential material by name, not only the exact current
    # OAuth filename. The legacy BRIDGE-LAPTOP recurrence used suffixed names
    # such as old-bridge.key.txt and old-tokens-full.json.txt.
    "client_secret", "token", "credential", "secret", "oauth", "youtube_token",
    "ch1_creds", "ch2_creds", "trading_keys", "trading_api", "instagram_token",
    "facebook_token", "github_token", "owner-priv", "bridge-private-key", "id_rsa",
    "id_ed25519", ".key", ".pem", ".pfx", ".p12", ".kdbx",
)

# Directory names that are never descended into (blind inspector's 9 zones + more).
FORBIDDEN_DIRS = (
    "trading", "finance", "khattri", "bridge-laptop", "cryptomator", "my-vault-01", "personal_vault",
    "personal-vault", "crypto_wallets", "vault", "token-security", "private-keep",
    "credentials", "windows", "program files", "program files (x86)", "$recycle.bin",
    "system volume information", "appdata", "programdata", ".git", "node_modules",
)

DRIVE_LETTERS = ("C:", "D:", "E:", "F:", "G:")


def _is_secret(name: str) -> bool:
    low = name.lower()
    return any(s in low for s in SECRET_NAMES)


def _blocked(rel_parts: tuple[str, ...]) -> str | None:
    """Return the reason this path is excluded, or None if it is allowed."""
    for part in rel_parts:
        low = part.lower()
        if low in FORBIDDEN_DIRS:
            return f"excluded_zone:{part}"
        if _is_secret(part):
            return f"secret_name:{part}"
    return None


def _unsafe_link(path: Path) -> bool:
    """Reject links and Windows reparse points; uncertainty must not permit a scan."""
    try:
        info = path.lstat()
        return (stat.S_ISLNK(info.st_mode) or
                bool(getattr(info, "st_file_attributes", 0) & 0x400))
    except OSError:
        return True


def _hash_identity(info: os.stat_result) -> tuple:
    """One regular, unlinked file generation; never a content-read grant."""
    if (not stat.S_ISREG(info.st_mode) or not info.st_ino or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise OSError('unsafe hash input')
    # Windows path/descriptor ctime may differ; birth time is comparable there.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, getattr(info, 'st_birthtime_ns', info.st_ctime_ns))


def _roots() -> list[Path]:
    if os.name == "nt":
        return [Path(f"{d}\\") for d in DRIVE_LETTERS if Path(f"{d}\\").exists()]
    # Non-Windows: honour an explicit root so the logic is testable, else nothing.
    env = os.environ.get("KHATTRI_AGENT_ROOT")
    return [Path(env)] if env and Path(env).is_dir() else []


def _firewall_scan(path: Path) -> tuple[bool, list[str]]:
    """L5 gate for --hash mode. Fails closed when the module is missing."""
    try:
        import importlib.util

        fw_py = Path(__file__).resolve().parent / "app" / "scripts" / "secret_firewall.py"
        if fw_py.is_symlink() or not fw_py.is_file():
            return True, ["firewall_unavailable"]
        spec = importlib.util.spec_from_file_location("_bridge_firewall", fw_py)
        if spec is None or spec.loader is None:
            return True, ["firewall_unavailable"]
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.scan_path(path)
    except Exception:  # noqa: BLE001 - any firewall fault blocks the file
        return True, ["firewall_unavailable"]


def build_manifest(roots: list[Path], *, do_hash: bool = False,
                   max_files: int = 200000, max_bytes: int = 64 * 1024 * 1024,
                   max_directories: int = 20000) -> dict:
    _check_stop()
    if type(do_hash) is not bool:
        raise ValueError("do_hash must be an explicit boolean")
    # Reject bools, negative and unbounded caller budgets before touching disk.
    for name, value, ceiling in (("max_files", max_files, 200000),
                                 ("max_bytes", max_bytes, 64 * 1024 * 1024),
                                 ("max_directories", max_directories, 20000)):
        if type(value) is not int or not 0 <= value <= ceiling:
            raise ValueError(f"invalid {name}")
    entries, skipped, hashed, drives_seen = [], 0, 0, []
    fw_blocked = 0
    total = 0
    directories = 0
    traversal_errors = []

    def walk_error(_error):
        # Never copy exception text (which may include private paths) to output.
        if not traversal_errors:
            traversal_errors.append(True)
    for root in roots:
        _check_stop()
        try:
            # os.walk follows a symlink when it is supplied as the top-level
            # root, even with followlinks=False. Refuse that root explicitly.
            # Explicit roots must obey the same exclusions as descendants.
            # Check ancestors too: selecting vault/subfolder must not evade policy.
            if (_blocked(root.absolute().parts) or _unsafe_link(root)
                    or any(_unsafe_link(p) for p in root.absolute().parents)
                    or not root.is_dir()):
                skipped += 1
                continue
            drives_seen.append(str(root))
            walker = os.walk(root, followlinks=False, onerror=walk_error)
            for dirpath, dirnames, filenames in walker:
                _check_stop()
                if directories >= max_directories:
                    return _finalise(entries, skipped, hashed, drives_seen, do_hash,
                                     "max_directories", fw_blocked)
                directories += 1
                base = Path(dirpath)
                try:
                    rel = base.relative_to(root)
                except ValueError:
                    continue
                kept = []
                for d in dirnames:
                    if _blocked(rel.parts + (d,)) or _unsafe_link(base / d):
                        skipped += 1
                        continue
                    kept.append(d)
                dirnames[:] = kept
                for fn in filenames:
                    _check_stop()
                    if total >= max_files:
                        return _finalise(entries, skipped, hashed, drives_seen, do_hash, "max_files",
                                         fw_blocked)
                    reason = _blocked(rel.parts + (fn,))
                    if reason:
                        skipped += 1
                        continue
                    fp = base / fn
                    # Never follow file symlinks: even metadata-only stat() follows
                    # the target, and --hash would otherwise read arbitrary bytes
                    # outside the selected inventory root.
                    try:
                        if _unsafe_link(fp):
                            skipped += 1
                            continue
                    except OSError:
                        skipped += 1
                        continue
                    try:
                        st = fp.lstat()
                        if not stat.S_ISREG(st.st_mode):
                            skipped += 1
                            continue
                    except OSError:
                        walk_error(None)
                        skipped += 1
                        continue
                    try:
                        modified_utc = datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime(
                            "%Y-%m-%dT%H:%M:%SZ")
                    except (ValueError, OverflowError, OSError):
                        # Broken filesystem metadata must not lose other inventory
                        # or be replaced with an invented timestamp.
                        walk_error(None)
                        skipped += 1
                        continue
                    if do_hash:
                        # Bound content reads BEFORE the firewall opens a file.
                        # Oversized content cannot be cleared, so omit it entirely.
                        if st.st_nlink != 1 or st.st_size > max_bytes:
                            skipped += 1
                            continue
                        # L5: a file whose bytes look secret is never hashed
                        # and never listed — kind codes only, bytes never kept.
                        blocked, _kinds = _firewall_scan(fp)
                        if blocked:
                            fw_blocked += 1
                            skipped += 1
                            continue
                    item = {
                        "path": str(fp), "size": st.st_size,
                        "modified_utc": modified_utc,
                    }
                    if do_hash and st.st_size <= max_bytes:
                        try:
                            _check_stop()
                            expected = _hash_identity(st)
                            if _hash_identity(fp.lstat()) != expected:
                                raise OSError('hash input changed after firewall')
                            h = hashlib.sha256()
                            flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0)
                                     | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
                            with os.fdopen(os.open(fp, flags), 'rb') as fh:
                                if _hash_identity(os.fstat(fh.fileno())) != expected:
                                    raise OSError('hash input changed during open')
                                bytes_read = 0
                                while True:
                                    _check_stop()
                                    # A file may grow after lstat. Bound actual reads,
                                    # allowing one sentinel byte to detect overflow.
                                    chunk = fh.read(min(1024 * 1024, max_bytes - bytes_read + 1))
                                    if not chunk:
                                        break
                                    bytes_read += len(chunk)
                                    if bytes_read > max_bytes:
                                        raise OSError("hash byte budget exceeded")
                                    h.update(chunk)
                                if (bytes_read != st.st_size
                                        or _hash_identity(os.fstat(fh.fileno())) != expected
                                        or _hash_identity(fp.lstat()) != expected):
                                    raise OSError('hash input changed during read')
                            _check_stop()
                            item["sha256"] = h.hexdigest()
                            hashed += 1
                        except OSError:
                            walk_error(None)
                            item["sha256"] = None
                    entries.append(item)
                    total += 1
        except OSError:
            walk_error(None)
            continue
    _check_stop()
    return _finalise(entries, skipped, hashed, drives_seen, do_hash,
                     "partial_io_error" if traversal_errors else "complete", fw_blocked)


def _finalise(entries, skipped, hashed, drives, do_hash, reason, fw_blocked=0) -> dict:
    return {
        "schema": "khattri-bridge-device-manifest-v1",
        "agent_version": AGENT_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "completion": reason,
        "drives_observed": drives,
        "file_count": len(entries),
        "files_sha256_hashed": hashed,
        "excluded_paths_counted": skipped,
        "firewall_blocked": fw_blocked,
        "reads_file_contents": bool(do_hash),
        "vault_opened": False,
        "passphrase_requested": False,
        "internet_used": False,
        "inbound_listener": False,
        "files": entries,
    }


# Reviewed local status implementation only; never import arbitrary runtime code.
STATUS_IMPLEMENTATION_SHA256 = "162cde191f889c0571aad2bf809aaab5bd98635f5940f55927804b5f9b246b4a"


def status_only(kit_root: Path) -> dict:
    """Fixed read-only bridge tool, not remote command execution or deployment."""
    result = dict(schema='KHATTRI_BRIDGE_STATUS_TOOL_V1', state='hold',
                  network_calls=0, files_written=False, execution_authorized=False,
                  deployment_authorized=False, laptop_verified=False)
    try:
        _check_stop()
        root = kit_root.absolute()
        script = root / 'app' / 'scripts' / 'system_manifest.py'
        def route():
            identities = []
            for parent in (*reversed(script.parent.parents), script.parent):
                info = parent.lstat()
                if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise OSError('status route refused')
                identities.append((info.st_dev, info.st_ino, info.st_mode))
            return tuple(identities)
        initial_route = route()
        initial = _hash_identity(script.lstat())
        if initial[4] > 131072:
            return result
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(script, flags), 'rb') as stream:
            opened = _hash_identity(os.fstat(stream.fileno()))
            raw = stream.read(131073)
            after = _hash_identity(os.fstat(stream.fileno()))
        if (initial != opened or opened != after or after != _hash_identity(script.lstat())
                or len(raw) != initial[4] or initial_route != route()
                or hashlib.sha256(raw).hexdigest() != STATUS_IMPLEMENTATION_SHA256):
            return result
        # Execute only the exact reviewed implementation bytes already read.
        from types import ModuleType
        module = ModuleType('_khattri_bridge_status_contract')
        module.__file__ = str(script)
        exec(compile(raw, str(script), 'exec'), module.__dict__)
        snapshot = module.build_manifest(root, root / 'runtime')
        _check_stop()
        if initial_route != route() or after != _hash_identity(script.lstat()):
            return result
        result.update(state='observed_not_live_attestation',
                      status=snapshot['consolidated_status'])
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        pass
    return result


def _main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--status-only", action="store_true",
                       help="Read consolidated status using the pinned local implementation; no scan, writes or process control")
    modes.add_argument("--hash", action="store_true",
                        help="opt in to content inspection for eligible files")
    args = parser.parse_args(argv)
    if args.status_only:
        print(json.dumps(status_only(Path(__file__).absolute().parent), sort_keys=True))
        return 2  # Read-only observation is not deployment authorization.
    do_hash = args.hash
    _check_stop()
    roots = _roots()
    if not roots:
        print("BRIDGE_AGENT_NO_DRIVES_OBSERVED (non-Windows and KHATTRI_AGENT_ROOT unset)")
        return 0
    manifest = build_manifest(roots, do_hash=do_hash)
    out = Path(__file__).resolve().parent / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
    _check_stop()
    target = out / "bridge-device-manifest.json"
    try:
        # Never truncate through a pre-existing link or a shared hardlink.
        # Create each level separately so a linked parent is refused first.
        for directory in (out.parent, out):
            if not os.path.lexists(directory):
                directory.mkdir()
            if _unsafe_link(directory) or not stat.S_ISDIR(directory.lstat().st_mode):
                raise OSError('unsafe output directory')
        expected = _hash_identity(target.lstat()) if os.path.lexists(target) else None
        flags = (os.O_WRONLY | getattr(os, 'O_BINARY', 0)
                 | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
        if expected is None:
            flags |= os.O_CREAT | os.O_EXCL
        payload = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode('utf-8')
        with os.fdopen(os.open(target, flags, 0o600), 'wb') as fh:
            opened = _hash_identity(os.fstat(fh.fileno()))
            if expected is not None and opened != expected:
                raise OSError('output changed during open')
            if (_hash_identity(target.lstat()) != opened
                    or any(_unsafe_link(p) for p in (out.parent, out))):
                raise OSError('output path changed during open')
            _check_stop()
            fh.truncate(0)
            fh.write(payload)
    except OSError:
        print('BRIDGE_AGENT_OUTPUT_REFUSED')
        return 2
    status = "OK" if manifest["completion"] == "complete" else "PARTIAL"
    print(f"BRIDGE_AGENT_{status} completion={manifest['completion']} "
          f"files={manifest['file_count']} excluded={manifest['excluded_paths_counted']} "
          f"hashed={manifest['files_sha256_hashed']} reads_content={manifest['reads_file_contents']}")
    print(f"  manifest -> {target}")
    print("  Upload this single JSON to Drive by hand. The agent never connects.")
    return 0 if status == "OK" else 2


def main(argv: list[str]) -> int:
    try:
        return _main(argv)
    except ScanStopped:
        print("BRIDGE_AGENT_STOPPED")
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
