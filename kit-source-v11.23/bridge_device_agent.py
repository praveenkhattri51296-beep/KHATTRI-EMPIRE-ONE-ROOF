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
"""
from __future__ import annotations
import hashlib, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

AGENT_VERSION = "11.11"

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
    if rel_parts and _is_secret(rel_parts[-1]):
        return f"secret_name:{rel_parts[-1]}"
    return None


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
                   max_files: int = 200000, max_bytes: int = 64 * 1024 * 1024) -> dict:
    entries, skipped, hashed, drives_seen = [], 0, 0, []
    fw_blocked = 0
    total = 0
    for root in roots:
        drives_seen.append(str(root))
        try:
            # os.walk follows a symlink when it is supplied as the top-level
            # root, even with followlinks=False. Refuse that root explicitly.
            if root.is_symlink() or not root.is_dir():
                skipped += 1
                continue
            walker = os.walk(root, followlinks=False)
            for dirpath, dirnames, filenames in walker:
                base = Path(dirpath)
                try:
                    rel = base.relative_to(root)
                except ValueError:
                    continue
                kept = []
                for d in dirnames:
                    if _blocked(rel.parts + (d,)):
                        skipped += 1
                        continue
                    kept.append(d)
                dirnames[:] = kept
                for fn in filenames:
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
                        if fp.is_symlink():
                            skipped += 1
                            continue
                    except OSError:
                        skipped += 1
                        continue
                    if do_hash:
                        # L5: a file whose bytes look secret is never hashed
                        # and never listed — kind codes only, bytes never kept.
                        blocked, _kinds = _firewall_scan(fp)
                        if blocked:
                            fw_blocked += 1
                            skipped += 1
                            continue
                    try:
                        st = fp.stat()
                    except OSError:
                        skipped += 1
                        continue
                    item = {
                        "path": str(fp), "size": st.st_size,
                        "modified_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc)
                                       .strftime("%Y-%m-%dT%H:%M:%SZ"),
                    }
                    if do_hash and st.st_size <= max_bytes:
                        try:
                            h = hashlib.sha256()
                            with fp.open("rb") as fh:
                                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                                    h.update(chunk)
                            item["sha256"] = h.hexdigest()
                            hashed += 1
                        except OSError:
                            item["sha256"] = None
                    entries.append(item)
                    total += 1
        except OSError:
            continue
    return _finalise(entries, skipped, hashed, drives_seen, do_hash, "complete",
                     fw_blocked)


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


def main(argv: list[str]) -> int:
    do_hash = "--hash" in argv
    roots = _roots()
    if not roots:
        print("BRIDGE_AGENT_NO_DRIVES_OBSERVED (non-Windows and KHATTRI_AGENT_ROOT unset)")
        return 0
    manifest = build_manifest(roots, do_hash=do_hash)
    out = Path(__file__).resolve().parent / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
    out.mkdir(parents=True, exist_ok=True)
    target = out / "bridge-device-manifest.json"
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"BRIDGE_AGENT_OK files={manifest['file_count']} excluded={manifest['excluded_paths_counted']} "
          f"hashed={manifest['files_sha256_hashed']} reads_content={manifest['reads_file_contents']}")
    print(f"  manifest -> {target}")
    print("  Upload this single JSON to Drive by hand. The agent never connects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
