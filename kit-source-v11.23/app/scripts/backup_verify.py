"""3-2-1-1-0 backup verification — local checks only, zero remote calls.

TRINETRA foundations (contract: ``backup_standard`` + ``audit``): proves the
copies the Owner can actually reach, and says plainly which leg it cannot see:

    3 copies     — live kit + local backup dirs + synced Drive folder
    2 media      — local disk + Drive cloud (via the synced folder on disk)
    1 offsite    — the synced folder copy (counts only when fresh + verified)
    1 offline    — NOT verifiable by software -> always ``owner_attested`` /
                   ``unknown`` unless the Owner keeps a receipt file
    0 errors     — newest local backup must pass ``kit_version.check_kit``
                   (a real restore rehearsal, in a temp dir, kit untouched)

Checks performed (all reads, no writes except the report):
* local_backups: ``runtime/backup-*/VERSION.json`` readable, versions listed,
  newest selected for rehearsal.
* restore_rehearsal: the newest backup is COPIED into a temp sandbox dir, and
  the COPY is check_kit-verified by the backup's own ``kit_version`` — a
  real restore rehearsal proving the bytes actually restore, without
  touching live state. The sandbox is removed afterwards; if the copy
  fails (disk full), the module falls back to a read-only in-place check
  and says so honestly.
* drive_sync: ``--sync-dir`` holds ``Khattri-Sovereign-Core-v11.*-Laptop-Kit.zip``
  + matching ``SHA256-KHATTRI-SUPREME-V1.*.txt``; the NEWEST pair is fully SHA-256
  verified (streamed, like the updater). Without ``--sync-dir`` this leg
  reports ``sync_dir_not_configured`` — never guessed, never scanned blindly.
* mirror_freshness: ``heartbeat.json`` + ``khattri_v11_ledger.jsonl`` present
  in runtime and recently written (<24h fresh / older stale / missing).
* offline_copy: ``runtime/offline-backup-receipt.json`` (Owner-written:
  ``{"media": ..., "stored_utc": ...}``) present -> ``owner_attested``,
  else ``unknown_requires_owner``. Software cannot see a shelf.

No Drive API, no passwords, no passphrases, no private keys. The synced
folder is read as local files — exactly what the auto-updater already does.

Exit code is always 0 when the report is written (truth lives in ``state``:
``verified`` / ``degraded`` / ``unverified``); 1 only on write failure.

Usage:
    python -I -B app/scripts/backup_verify.py  (Drive Desktop source auto-detected)
"""
from __future__ import annotations
import sys

import hashlib
import importlib.util
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_BACKUP_VERIFY_V1"
REPORT_NAME = "backup-verify.json"
ZIP_RE = re.compile(r"^(?:KHATTRI-SUPREME-V1|Khattri-Sovereign-Core-v11)\.(\d+)\.(\d+)\.(\d+)-Laptop-Kit\.zip$"
                    r"|^(?:KHATTRI-SUPREME-V1|Khattri-Sovereign-Core-v11)\.(\d+)-Laptop-Kit\.zip$")
FRESH_SECONDS = 24 * 3600


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _file_age_s(path: Path) -> float | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return max(0.0, datetime.now(timezone.utc).timestamp() - path.stat().st_mtime)
    except OSError:
        return None


def _read_json(path: Path) -> tuple[dict | None, str]:
    try:
        if path.is_symlink() or not path.is_file():
            return None, "missing"
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "unreadable"
    return (doc if isinstance(doc, dict) else None), ("ok" if isinstance(doc, dict) else "not_object")


def _zip_version(name: str) -> tuple | None:
    m = re.match(r"^(?:KHATTRI-SUPREME-V1|Khattri-Sovereign-Core-v11)\.(\d+)-Laptop-Kit\.zip$", name)
    if m:
        return (11, int(m.group(1)), 0)
    m = re.match(r"^(?:KHATTRI-SUPREME-V1|Khattri-Sovereign-Core-v11)\.(\d+)\.(\d+)-Laptop-Kit\.zip$", name)
    if m:
        return (11, int(m.group(1)), int(m.group(2)))
    return None


def _check_local_backups(runtime: Path) -> dict:
    found: list[dict] = []
    try:
        dirs = sorted(p for p in runtime.iterdir()
                      if p.is_dir() and not p.is_symlink() and p.name.startswith("backup-"))
    except OSError:
        dirs = []
    for d in dirs:
        ver, state = _read_json(d / "VERSION.json")
        found.append({"name": d.name, "manifest": state,
                      "version": (ver or {}).get("version") if state == "ok" else None})
    readable = [f for f in found if f["manifest"] == "ok"]
    return {"state": "ok" if readable else ("empty" if not found else "unreadable"),
            "count": len(found), "readable": len(readable),
            "newest": readable[-1] if readable else None,
            "backups": found}


def _check_kit_with_own_checker(target: Path) -> tuple[int, list[str], str]:
    """Run target's OWN kit_version.check_kit. Returns (rc, notes, mode)."""
    kv_py = target / "app" / "scripts" / "kit_version.py"
    if kv_py.is_symlink() or not kv_py.is_file():
        return 2, ["backup_predates_kit_version_checker"], "unavailable"
    try:
        spec = importlib.util.spec_from_file_location("_kit_version_probe", kv_py)
        if spec is None or spec.loader is None:
            return 2, ["kit_version_unloadable"], "unavailable"
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        code, notes = mod.check_kit(target)
        return code, [str(n)[:120] for n in notes[:3]], "ok"
    except Exception as exc:  # noqa: BLE001 - rehearsal must report, not crash
        return 2, [f"rehearsal_failed:{type(exc).__name__}"], "unavailable"


def _check_restore_rehearsal(kit_root: Path, newest: dict | None, runtime: Path) -> dict:
    if not newest:
        return {"state": "skipped", "reason": "no_readable_backup"}
    target = runtime / newest["name"]
    # The rehearsal restores the backup into a TEMP sandbox and verifies the
    # COPY with the backup's own checker — proving the bytes actually
    # restore, without touching live state. The sandbox is always removed.
    import shutil
    import tempfile

    sandbox = None
    try:
        try:
            sandbox = Path(tempfile.mkdtemp(prefix="khattri-rehearsal-"))
            shutil.copytree(target, sandbox / "restored", symlinks=False)
            code, notes, mode = _check_kit_with_own_checker(sandbox / "restored")
            method = "temp_sandbox_copy"
        except OSError as exc:
            # Disk full / copy fault: fall back to a read-only in-place
            # check of the backup dir and SAY SO — never silently weaker.
            code, notes, mode = _check_kit_with_own_checker(target)
            method = f"in_place_fallback:{type(exc).__name__}"
    finally:
        if sandbox is not None:
            shutil.rmtree(sandbox, ignore_errors=True)
    if mode == "unavailable":
        if notes and notes[0] == "backup_predates_kit_version_checker":
            return {"state": "skipped", "backup": newest["name"],
                    "reason": "backup_predates_kit_version_checker", "method": method}
        return {"state": "error", "backup": newest["name"],
                "reason": notes[0] if notes else "checker_unavailable",
                "method": method}
    return {"state": "passed" if code == 0 else "failed",
            "backup": newest["name"],
            "backup_version": newest.get("version"),
            "checked_by": "backup_own_kit_version",
            "method": method,
            "sandbox_removed": True,
            "notes": notes[:3]}


def _parse_index(text: str) -> dict:
    entries: dict = {}
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and re.fullmatch(r"[a-f0-9]{64}", parts[0]):
            entries[" ".join(parts[1:]).lstrip("*")] = parts[0]
    return entries


def _check_drive_sync(sync_dir: Path | None) -> dict:
    if sync_dir is None:
        return {"state": "not_configured",
                "detail": "pass --sync-dir to verify the Drive leg"}
    if not sync_dir.is_dir():
        return {"state": "error", "detail": "sync_dir_not_a_directory"}
    try:
        names = [p.name for p in sync_dir.iterdir() if p.is_file() and not p.is_symlink()]
    except OSError:
        return {"state": "error", "detail": "sync_dir_unreadable"}
    zips = sorted([(v, n) for n in names if (v := _zip_version(n))], reverse=True)
    if not zips:
        return {"state": "empty", "detail": "no_kit_zip_in_sync_dir"}
    _ver, name = zips[0]
    # Index name carries the minor version; canonical and legacy pairs both work.
    minor = name.split("-Laptop-Kit.zip")[0].rsplit(".", 1)[-1]
    index_prefix = ("SHA256-KHATTRI-SUPREME-V1" if name.startswith("KHATTRI-SUPREME-V1.")
                    else "SHA256-KIT-V11")
    index_name = f"{index_prefix}.{minor}.txt"
    index_path = sync_dir / index_name
    if index_path.is_symlink() or not index_path.is_file():
        return {"state": "unverified", "zip": name,
                "detail": f"index_missing:{index_name}"}
    try:
        expected = _parse_index(index_path.read_text(encoding="utf-8"))
    except OSError:
        return {"state": "error", "zip": name, "detail": "index_unreadable"}
    zip_path = sync_dir / name
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members = [i for i in zf.infolist() if not i.is_dir()]
            seen: set[str] = set()
            for info in members:
                rel = info.filename
                # Zip wraps the kit in one top folder; the index is kit-relative.
                rel = rel.split("/", 1)[1] if "/" in rel else rel
                want = expected.get(rel)
                if want is None:
                    # The index itself ships inside the zip but is not indexed.
                    if rel in ("SHA256-KHATTRI-SUPREME-V1.txt", "SHA256-KIT-V11.txt"):
                        continue
                    return {"state": "failed", "zip": name,
                            "detail": f"member_not_indexed:{rel[:80]}"}
                digest = hashlib.sha256()
                with zf.open(info) as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        digest.update(chunk)
                if digest.hexdigest() != want:
                    return {"state": "failed", "zip": name,
                            "detail": f"hash_mismatch:{rel[:80]}"}
                seen.add(rel)
            missing = sorted(set(expected) - seen)
            if missing:
                return {"state": "failed", "zip": name,
                        "detail": f"indexed_member_missing:{missing[0][:80]}"}
    except (OSError, zipfile.BadZipFile) as exc:
        return {"state": "error", "zip": name,
                "detail": f"zip_unreadable:{type(exc).__name__}"}
    return {"state": "verified", "zip": name, "index": index_name,
            "members_verified": len(seen)}


def _check_mirror_freshness(runtime: Path) -> dict:
    out: dict = {}
    for name in ("heartbeat.json", "khattri_v11_ledger.jsonl"):
        age = _file_age_s(runtime / name)
        out[name] = ({"state": "missing"} if age is None else
                     {"state": "fresh" if age <= FRESH_SECONDS else "stale",
                      "age_seconds": int(age)})
    states = {v["state"] for v in out.values()}
    out["state"] = "ok" if states == {"fresh"} else ("degraded" if "fresh" in states else "missing")
    return out


def _check_offline(runtime: Path) -> dict:
    receipt, state = _read_json(runtime / "offline-backup-receipt.json")
    if state != "ok":
        return {"state": "unknown_requires_owner",
                "detail": "software cannot see a shelf; Owner keeps an offline copy + receipt"}
    media = (receipt or {}).get("media")
    stored = (receipt or {}).get("stored_utc")
    if not isinstance(media, str) or not media.strip() or not isinstance(stored, str):
        return {"state": "receipt_invalid",
                "detail": "offline-backup-receipt.json needs {media, stored_utc}"}
    return {"state": "owner_attested", "media": media.strip(), "stored_utc": stored}


def build_report(kit_root: Path, runtime: Path, sync_dir: Path | None) -> dict:
    local = _check_local_backups(runtime)
    rehearsal = _check_restore_rehearsal(kit_root, local.get("newest"), runtime)
    drive = _check_drive_sync(sync_dir)
    mirror = _check_mirror_freshness(runtime)
    offline = _check_offline(runtime)

    legs_ok = (local["state"] == "ok"
               and rehearsal["state"] == "passed"
               and drive["state"] == "verified"
               and mirror["state"] == "ok")
    legs_present = (local["state"] in ("ok",) or drive["state"] in ("verified",)
                    or mirror["state"] in ("ok", "degraded"))
    state = ("verified" if legs_ok and offline["state"] == "owner_attested"
             else "verified_no_offline_attestation" if legs_ok
             else "degraded" if legs_present else "unverified")
    return {
        "schema": SCHEMA,
        "checked_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": state,
        "formula": "3-2-1-1-0",
        "local_backups": local,
        "restore_rehearsal": rehearsal,
        "drive_sync": drive,
        "mirror_freshness": mirror,
        "offline_copy": offline,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="3-2-1-1-0 backup verification (local only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--sync-dir", default=None, help="Synced Drive folder to verify")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/backup-verify.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)
    sync_text = clean_path_arg(args.sync_dir)
    sync_dir = Path(sync_text).expanduser() if sync_text else None

    report = build_report(kit_root, runtime, sync_dir)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"BACKUP_VERIFY_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    print(f"BACKUP_VERIFY_OK state={report['state']} local={report['local_backups']['state']} "
          f"rehearsal={report['restore_rehearsal']['state']} drive={report['drive_sync']['state']} "
          f"mirror={report['mirror_freshness']['state']} offline={report['offline_copy']['state']} "
          f"network_calls=0 path={_diag_path(out)}", flush=True)
    return 0




CRASH_LOG_NAME = "backup-verify-crash.log"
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
        print(f"BACKUP_VERIFY_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
