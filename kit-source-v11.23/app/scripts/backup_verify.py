"""3-2-1-1-0 backup verification — local checks only, zero remote calls.

The 3-2-1-1-0 standard is a goal, not verified by the local report.
* local_backups: list bounded, local ``runtime/backup-*`` manifests.
* restore_rehearsal: compare the newest recognized backup's fixed kit files
  with its recorded hashes, in place. Never execute backup code, copy the
  whole tree, or fall back to an older backup. Local consistency is not
  archive authenticity, full restore, or recovery authorization.
* drive_sync: compare only the existing bound, independently pinned V1 core
  feed with the local install, using the updater's read-only bridge check.
  An explicit path is a match check, not a selector. A local match does not
  verify offsite delivery or any alternate store.
* mirror_freshness: local heartbeat and ledger report ages only.
* offline_copy: a local Owner receipt is an attestation, not a media check.

No Drive API, network, passwords, passphrases or private keys. Exit code 0
means the report was written, not that the backup standard has been met.

Usage:
    python -I -B app/scripts/backup_verify.py  (bound local V1 feed, if available)
"""
from __future__ import annotations

import json
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from runpy import run_path

SCHEMA = "KHATTRI_BACKUP_VERIFY_V1"
REPORT_NAME = "backup-verify.json"
FRESH_SECONDS = 24 * 3600
_BACKUP_NAME = re.compile(r"backup-[0-9]{8}T[0-9]{6}Z\Z")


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
        age = datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
        # A future timestamp is unconfirmed, not a zero-age observation.
        # Clock rollback must not turn old local data into fresh evidence.
        return age if age >= 0 else None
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


def _check_local_backups(runtime: Path, checker) -> dict:
    found = []
    paths = []
    try:
        for count, path in enumerate(runtime.iterdir(), 1):
            if count > 4096:
                return {"state": "unverified", "detail": "backup_inventory_limit", "newest": None}
            if _BACKUP_NAME.fullmatch(path.name):
                paths.append(path)
                if len(paths) > 32:
                    return {"state": "unverified", "detail": "backup_inventory_limit", "newest": None}
    except OSError:
        return {"state": "unverified", "detail": "backup_inventory_unreadable", "newest": None}
    for target in sorted(paths):
        try:
            _, manifest = checker._read_local_backup_manifest(target)
            version = manifest["version"]
        except (OSError, ValueError, RecursionError):
            version = None
        found.append({"name": target.name, "manifest": "ok" if version else "unreadable", "version": version})
    readable = sum(row["manifest"] == "ok" for row in found)
    return {"state": "ok" if readable else ("unreadable" if found else "empty"),
            "count": len(found), "readable": readable, "newest": found[-1] if found else None, "backups": found}


def _check_restore_rehearsal(runtime: Path, newest: dict | None, checker) -> dict:
    # This scheduled read never stages, swaps or launches code from a backup.
    scope = {"method": "bounded_in_place", "scope": "local_manifest_consistency_only",
             "full_restore_verified": False}
    if not newest:
        return {**scope, "state": "skipped", "reason": "no_recognized_backup"}
    selected = {**scope, "backup": newest["name"], "backup_version": newest["version"]}
    if not newest["version"]:
        return {**selected, "state": "unverified", "reason": "backup_manifest_unconfirmed"}
    try:
        count, complete = checker.compare_local_backup(runtime / newest["name"], observed_version=newest["version"])
    except (OSError, RecursionError):
        return {**selected, "state": "unverified", "reason": "backup_input_unavailable"}
    except ValueError as exc:
        reason = str(exc)
        if reason.startswith("installed_file_mismatch "):
            return {**selected, "state": "failed", "reason": "backup_file_mismatch"}
        return {**selected, "state": "unverified",
                "reason": (reason if reason in {"backup_manifest_changed", "backup_inventory_outside_reviewed_scope",
                                               "backup_member_unconfirmed", "backup_read_limit"}
                           else "backup_input_unconfirmed")}
    return {**selected, "state": "passed" if complete else "partial", "files_checked": count}


def _local_context(kit_root: Path, runtime: Path) -> tuple[dict, Path, Path]:
    # Only this installed kit supplies the checker, never an argv override,
    # backup, downloaded package, or another provider.
    local = Path(__file__).resolve(strict=True).parents[2]
    requested = kit_root.absolute()
    runtime = runtime.absolute()
    physical = local / "runtime"
    if runtime not in (physical, requested / "runtime"):
        raise ValueError("unreviewed_runtime")
    sibling = local / "app/scripts/laptop_runtime_mirror.py"
    info = sibling.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("unavailable_observer")
    observer = run_path(str(sibling))
    if (requested not in (local, observer["_canonical_core_root"]())
            or observer["_physical_kit_root"](requested) != local
            or observer["_local_runtime"](str(runtime)) != physical):
        raise ValueError("unreviewed_runtime")
    return observer, physical, requested


def _drive_result(feed: Path | None, detail: str) -> dict:
    return {"state": "verified" if feed is not None else "unverified", "detail": detail,
            "scope": "bound_local_release_only", "provider_delivery_verified": False}


def _observe_drive_sync(context: tuple[dict, Path, Path], explicit: Path | None) -> dict:
    observer, physical, requested = context
    folder = observer["_folder_identity"](physical)
    feed, detail = observer["observe_bound_v1_update_feed"](physical, explicit)
    if feed is not None and (folder is None or observer["_folder_identity"](physical) != folder
                             or observer["_physical_kit_root"](requested) != physical.parent):
        feed, detail = None, "bound_route_changed_during_watch"
    return _drive_result(feed, detail)


_OBSERVATION_ERRORS = (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError, SyntaxError)


def _check_drive_sync(kit_root: Path, runtime: Path, explicit: Path | None) -> dict:
    try:
        return _observe_drive_sync(_local_context(kit_root, runtime), explicit)
    except _OBSERVATION_ERRORS:
        return _drive_result(None, "bound_v1_observation_unavailable")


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
    local = {"state": "unverified", "detail": "local_backup_observation_unavailable", "newest": None}
    rehearsal = {"state": "unverified", "full_restore_verified": False}
    drive = _drive_result(None, "bound_v1_observation_unavailable")
    mirror = {"state": "missing"}
    offline = {"state": "unknown_requires_owner"}
    try:
        context = _local_context(kit_root, runtime)
    except _OBSERVATION_ERRORS:
        context = None
    if context is not None:
        observer, physical, _ = context
        try:
            checker = observer["_load_kit_checker"]()
            local = _check_local_backups(physical, checker)
            rehearsal = _check_restore_rehearsal(physical, local["newest"], checker)
        except _OBSERVATION_ERRORS + (AttributeError,):
            pass  # An unavailable local checker does not infer drive or offline status.
        try:
            drive = _observe_drive_sync(context, sync_dir)
        except _OBSERVATION_ERRORS:
            pass
        mirror = _check_mirror_freshness(physical)
        offline = _check_offline(physical)

    legs_ok = (rehearsal["state"] == "passed" and drive["state"] == "verified" and mirror["state"] == "ok")
    legs_present = (local["state"] == "ok" or drive["state"] == "verified"
                    or mirror["state"] in ("ok", "degraded"))
    state = "local_checks_passed" if legs_ok else "degraded" if legs_present else "unverified"
    return {
        "schema": SCHEMA,
        "checked_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": state,
        "formula": "3-2-1-1-0",
        "backup_standard_verified": False,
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
    ap.add_argument("--sync-dir", default=None, help="Optional exact match against the already-bound V1 core feed")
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
