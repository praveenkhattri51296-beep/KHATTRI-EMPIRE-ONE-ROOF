#!/usr/bin/env python3
"""Khattri Safe Workshop Cleanup v11.11 — DRY-RUN by default, archive never delete.

RULE 31 / RULE 36. Nothing is ever permanently deleted. The only write operation
is moving an old folder into an archive directory, plus writing a SHA-256 manifest
so the move can be reversed exactly.

Never touches, by NAME, anywhere in the tree:
  client_secret.json, token.local.json, owner-priv.pem, *.pem, *.kdbx,
  and any path under a vault / trading / finance / cryptomator / protected zone.

v11.10 hardening — also refuses by CONTENT: before a folder qualifies, every
regular file inside has its head bytes sniffed (bounded 8 KiB read) for
private-key armor, KeePass vault magic, and common token prefixes. A match
refuses the whole folder with a reason CODE only — matched bytes are never
printed, logged, or stored. Rollback additionally refuses to restore into a
protected zone or over a symlink.

Usage:
  python safe_cleanup.py                  -> dry run, prints what WOULD move
  python safe_cleanup.py --apply          -> move into archive + write manifest
  python safe_cleanup.py --rollback M.json-> move everything back
"""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, sys
from datetime import datetime, timezone
from pathlib import Path

VERSION = "11.11"
DEFAULT_MIN_AGE_DAYS = 30
CONTENT_SNIFF_BYTES = 8 * 1024
# Head-byte markers that refuse a folder by content. Matched bytes are NEVER
# printed — only the kind code below reaches any output or manifest.
SECRET_CONTENT_MARKERS = (
    (b"-----BEGIN ", b"PRIVATE KEY"),       # PEM armor (any private flavor)
    (b"-----BEGIN OPENSSH PRIVATE KEY", None),
    (b"\x03\xd9\xa2\x9a", None),            # KeePass KDBX magic (first half)
    (b"AKIA", None),                        # AWS access key prefix
    (b"ghp_", None), (b"gho_", None),       # GitHub token prefixes
    (b"xox", None),                         # Slack token family
    (b"ya29.", None),                       # Google OAuth access token
    (b"AIza", None),                        # Google API key
)
SECRET_CONTENT_KINDS = (
    "pem_armor", "openssh_key", "kdbx_magic", "aws_key", "github_token",
    "github_token", "slack_token", "google_oauth", "google_api_key",
)

PROTECTED_NAME_PARTS = (
    "client_secret", "token.local", "token.json", "owner-priv", ".pem", ".pfx",
    ".p12", ".kdbx", ".key", "credentials", "id_rsa", "id_ed25519",
)
PROTECTED_DIR_PARTS = (
    "vault", "cryptomator", "my-vault-01", "personal_vault", "personal-vault",
    "trading", "finance", "khattri", "crypto_wallets", "token-security",
    "private-keep", "credentials", "windows", "program files", "programdata",
    "appdata", "$recycle.bin", "system volume information", ".git",
    "00-khattri-laptop-24x7-core-v11", "khattri-sovereign-core-v11",
)
# The three Drive-protected vault IDs are also refused by substring, so a folder
# literally named after them can never be swept.
PROTECTED_DRIVE_IDS = (
    "14hkkg yvgOrlhAM8dD9Jd7csC0IKe8Cxy".replace(" ", "").lower(),
    "1enpc3zxt3jbzjlstwqmgu2cl_xbb7uh",
    "1ovquh0ggimpeydocj1abaj44mfyvduh",
)


def _blocked(rel_parts: tuple[str, ...]) -> str | None:
    joined = "/".join(rel_parts).lower()
    for pid in PROTECTED_DRIVE_IDS:
        if pid in joined:
            return f"protected_drive_id:{pid[:8]}"
    for part in rel_parts:
        low = part.lower()
        for bad_dir in PROTECTED_DIR_PARTS:
            if bad_dir in low:
                return f"protected_dir:{part}"
        for bad in PROTECTED_NAME_PARTS:
            if bad in low:
                return f"protected_name:{part}"
    return None


def _firewall_scan_bytes(head: bytes) -> list[str] | None:
    """Ask the L5 firewall; None when the module is unavailable (fallback)."""
    try:
        import importlib.util

        fw_py = Path(__file__).resolve().parent / "app" / "scripts" / "secret_firewall.py"
        if fw_py.is_symlink() or not fw_py.is_file():
            return None
        spec = importlib.util.spec_from_file_location("_cleanup_firewall", fw_py)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        kinds = mod.scan_bytes(head)
        return [str(k) for k in kinds] if kinds else []
    except Exception:  # noqa: BLE001 - fall back to built-in markers below
        return None


def sniff_secret_content(p: Path) -> str | None:
    """Bounded head-byte sniff. Returns a kind CODE or None. Matched bytes
    never leave this function — callers only ever see the kind code."""
    try:
        if p.is_symlink() or not p.is_file():
            return None
        with p.open("rb") as fh:
            head = fh.read(CONTENT_SNIFF_BYTES)
    except OSError:
        return None
    # L5 firewall first (headers + entropy + DPAPI + Cryptomator); the
    # built-in marker list below stays as the offline fallback.
    fw_kinds = _firewall_scan_bytes(head)
    if fw_kinds:
        return fw_kinds[0]
    if fw_kinds is None:
        for idx, (marker, extra) in enumerate(SECRET_CONTENT_MARKERS):
            if marker in head and (extra is None or extra in head):
                return SECRET_CONTENT_KINDS[idx]
    return None


def sha256_file(p: Path, cap: int = 512 * 1024 * 1024) -> str | None:
    try:
        if p.stat().st_size > cap:
            return None
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def find_candidates(roots: list[Path], min_age_days: int, now: float) -> tuple[list[dict], list[str]]:
    """Top-level folders older than min_age_days that are not protected."""
    found, refused = [], []
    cutoff = now - min_age_days * 86400
    for root in roots:
        if not root.is_dir():
            continue
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir() or child.is_symlink():
                continue
            reason = _blocked((child.name,))
            if reason:
                refused.append(f"{child} ({reason})")
                continue
            # Content check: a folder is refused if ANY descendant carries a
            # protected name OR secret-looking head bytes. Archiving such a
            # folder would still move a secret, so the name of the top folder
            # is not enough to clear it. Only kind codes are recorded.
            inner = None
            try:
                for f in child.rglob("*"):
                    rel = f.relative_to(child).parts
                    hit = _blocked(rel) if rel else None
                    if hit:
                        inner = f"{hit} inside {child.name}"
                        break
                    if f.is_file() and not f.is_symlink():
                        kind = sniff_secret_content(f)
                        if kind:
                            inner = f"secret_content_suspected:{kind} inside {child.name}"
                            break
            except OSError:
                inner = f"unreadable inside {child.name}"
            if inner:
                refused.append(f"{child} ({inner})")
                continue
            try:
                mtime = child.stat().st_mtime
                size = sum(f.stat().st_size for f in child.rglob("*")
                           if f.is_file() and not f.is_symlink())
                count = sum(1 for f in child.rglob("*") if f.is_file())
            except OSError:
                continue
            if mtime < cutoff:
                found.append({
                    "path": str(child), "name": child.name, "files": count,
                    "bytes": size,
                    "last_modified_utc": datetime.fromtimestamp(mtime, timezone.utc)
                                         .strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
    return found, refused


def dry_run(roots, min_age_days, now):
    found, refused = find_candidates(roots, min_age_days, now)
    print(f"SAFE_CLEANUP_DRY_RUN candidates={len(found)} refused={len(refused)}")
    print(f"  cutoff: older than {min_age_days} days. NOTHING WAS MOVED OR DELETED.")
    for c in found:
        print(f"  WOULD ARCHIVE  {c['name']}  files={c['files']} bytes={c['bytes']}  last={c['last_modified_utc']}")
    for r in refused[:20]:
        print(f"  REFUSED (protected, never touched)  {r}")
    if not found:
        print("  nothing qualifies — the workshop is already clean")
    return 0


def apply(roots, min_age_days, now, archive_root: Path):
    found, refused = find_candidates(roots, min_age_days, now)
    if not found:
        print("SAFE_CLEANUP_NOTHING_TO_DO refused=%d" % len(refused))
        return 0
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target_dir = archive_root / f"archive-{stamp}"
    target_dir.mkdir(parents=True, exist_ok=True)
    moved = []
    for c in found:
        src = Path(c["path"])
        dst = target_dir / src.name
        if dst.exists():
            print(f"  SKIP (destination exists) {src.name}")
            continue
        try:
            shutil.move(str(src), str(dst))
        except OSError as exc:
            print(f"  FAILED {src.name}: {type(exc).__name__}")
            continue
        files = []
        for f in dst.rglob("*"):
            if f.is_file() and not f.is_symlink():
                files.append({"rel": str(f.relative_to(dst)), "sha256": sha256_file(f),
                              "bytes": f.stat().st_size})
        moved.append({"name": src.name, "original_path": str(src),
                      "archived_to": str(dst), "files": files})
        print(f"  ARCHIVED {src.name} -> {dst}  ({len(files)} files hashed)")
    manifest = {
        "schema": "khattri-safe-cleanup-manifest-v1", "version": VERSION,
        "created_at_utc": stamp, "min_age_days": min_age_days,
        "nothing_permanently_deleted": True, "moved": moved,
        "refused_protected": refused,
    }
    mpath = target_dir / "cleanup-manifest.json"
    mpath.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"SAFE_CLEANUP_DONE moved={len(moved)} manifest={mpath}")
    print("  Reverse with:  python safe_cleanup.py --rollback \"%s\"" % mpath)
    return 0


def rollback(manifest_path: Path) -> int:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    restored = failed = 0
    for item in doc.get("moved", []):
        src = Path(item["archived_to"])
        dst = Path(item["original_path"])
        if not src.exists():
            print(f"  MISSING {src}")
            failed += 1
            continue
        if dst.exists() or dst.is_symlink():
            print(f"  REFUSED (original path occupied) {dst}")
            failed += 1
            continue
        zone_hit = _blocked(dst.parts)
        if zone_hit:
            print(f"  REFUSED (restore target protected: {zone_hit}) {dst}")
            failed += 1
            continue
        try:
            shutil.move(str(src), str(dst))
            restored += 1
            print(f"  RESTORED {src.name} -> {dst}")
        except OSError as exc:
            print(f"  FAILED {src.name}: {type(exc).__name__}")
            failed += 1
    print(f"SAFE_CLEANUP_ROLLBACK restored={restored} failed={failed}")
    return 0 if failed == 0 else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--root", action="append", default=[])
    ap.add_argument("--min-age-days", type=int, default=DEFAULT_MIN_AGE_DAYS)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--rollback", metavar="MANIFEST")
    args = ap.parse_args(argv)

    if args.rollback:
        return rollback(Path(args.rollback))

    roots = [Path(r) for r in args.root] or [Path.cwd() / "workshop", Path.cwd() / "arena-temp"]
    now = datetime.now(timezone.utc).timestamp()
    if args.apply:
        return apply(roots, args.min_age_days, now, Path.cwd() / "SAFE-ARCHIVE")
    print("  roots: " + ", ".join(str(r) for r in roots))
    return dry_run(roots, args.min_age_days, now)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
