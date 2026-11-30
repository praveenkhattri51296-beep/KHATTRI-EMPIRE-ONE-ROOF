"""Check the existing kit's manifest and packaged index at boot and periodically.

This is consistency with the installed pins, not an independent release
attestation. A mismatch writes the existing SECURITY-HALT flag if absent
and reports HOLD for independently pinned, stopped recovery. The running
guard does not enumerate, load code from, or restore files from backups.
Ordinary supervisor restarts and the separate read-only backup comparison
are not affected.

States in ``runtime/integrity-guard.json``:
  verified   — the installed pins matched
  halted     — drift; stopped recovery needed
  error      — the guard could not finish

Exit codes: 0 verified, 2 halted, 1 error.

Usage (called by the START launcher at boot; periodic via --watch):
    python -I -B app/scripts/integrity_guard.py --once
    python -I -B app/scripts/integrity_guard.py --watch --interval 900
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_INTEGRITY_GUARD_V1"
REPORT_NAME = "integrity-guard.json"
INDEX_NAME = "SHA256-KHATTRI-SUPREME-V1.txt"
LEGACY_INDEX_NAME = "SHA256-KIT-V11.txt"
HALT_NAME = "SECURITY-HALT.flag"
HALT_REASON = "kit_integrity_tamper_unrecoverable"


def _index_name_for(kit_root: Path) -> str:
    """Accept a legacy index on an old installed kit until it auto-updates."""
    try:
        if (kit_root / INDEX_NAME).is_file():
            return INDEX_NAME
    except OSError:
        pass
    return LEGACY_INDEX_NAME


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _sha256_file(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _load_checker(scripts_dir: Path):
    target = scripts_dir / "kit_version.py"
    if target.is_symlink() or not target.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("_integrity_guard_kv", target)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:  # noqa: BLE001 - unloadable checker is reported, not fatal
        return None


def _parse_index(text: str) -> dict:
    entries: dict = {}
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and len(parts[0]) == 64:
            try:
                int(parts[0], 16)
            except ValueError:
                continue
            entries[" ".join(parts[1:]).lstrip("*")] = parts[0]
    return entries


def verify_tree(kit_root: Path) -> tuple[list[str], dict]:
    """Compare the live tree against pinned hashes. Returns (drifted, info).

    Pure verification — writes nothing. ``drifted`` holds kit-relative paths.
    """
    info: dict = {"manifest_rc": None, "manifest_notes": [], "indexed": 0,
                  "checked": 0}
    drifted: list[str] = []
    mod = _load_checker(kit_root / "app" / "scripts")
    if mod is None:
        info["checker"] = "unloadable"
        return [".checker_unloadable"], info
    try:
        rc, notes = mod.check_kit(kit_root)
    except Exception as exc:  # noqa: BLE001 - checker crash is drift, not a crash
        info["checker"] = f"crashed:{type(exc).__name__}"
        return [".checker_crashed"], info
    info["manifest_rc"] = rc
    info["manifest_notes"] = [str(n)[:120] for n in notes[:5]]
    if rc != 0:
        for note in notes:
            if not isinstance(note, str):
                continue
            if note.startswith(("KIT_FILE_MISSING rel=", "KIT_FILE_HASH_DRIFT rel=",
                                "KIT_FILE_DIFFERS_FROM_MAIN rel=")):
                for token in note.split():
                    if token.startswith("rel="):
                        drifted.append(token.split("rel=", 1)[1])
        if not drifted:
            drifted.append(".manifest_check_failed")
    active_index_name = _index_name_for(kit_root)
    index_path = kit_root / active_index_name
    try:
        if index_path.is_symlink() or not index_path.is_file():
            info["index"] = "missing"
            return drifted + [".index_missing"], info
        expected = _parse_index(index_path.read_text(encoding="utf-8"))
    except OSError:
        info["index"] = "unreadable"
        return drifted + [".index_unreadable"], info
    info["indexed"] = len(expected)
    for rel, want in expected.items():
        if rel == active_index_name:
            continue
        info["checked"] += 1
        got = _sha256_file(kit_root / rel)
        if got != want and rel not in drifted:
            drifted.append(rel)
    # Planted-file detection: a tamper that ADDS a .py/.cmd/config file has
    # no pin to fail against, so the pinned SET is closed — anything extra
    # in code/config locations is drift. Owner areas (runtime/,
    # KHATTRI-BLIND-OUTPUT/, .secure/, flags) are never scanned.
    try:
        candidates: list[Path] = []
        for entry in kit_root.iterdir():
            if entry.is_file() and not entry.is_symlink() and entry.suffix.lower() in (".py", ".cmd"):
                candidates.append(entry)
        for sub, suffixes in (("app/scripts", (".py",)), ("app/config", (".json",))):
            sdir = kit_root / sub
            if sdir.is_dir() and not sdir.is_symlink():
                for entry in sdir.iterdir():
                    if entry.is_file() and not entry.is_symlink() and entry.suffix.lower() in suffixes:
                        candidates.append(entry)
        unexpected = 0
        for entry in candidates:
            rel = entry.relative_to(kit_root).as_posix()
            if rel not in expected and rel not in drifted:
                drifted.append(f".unexpected:{rel}")
                unexpected += 1
        info["unexpected"] = unexpected
    except OSError:
        info["unexpected_scan"] = "unreadable"
    return drifted, info


def _write_halt(runtime: Path) -> bool:
    payload = {
        "schema": "KHATTRI_SECURITY_HALT_V1",
        "reason": HALT_REASON,
        "detected_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "publish_authorized": False,
        "uploads_performed": 0,
    }
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        # Presence stops the runner even before the diagnostic is complete.
        # Never truncate or replace another guard's marker.
        with (runtime / HALT_NAME).open("x", encoding="utf-8") as marker:
            marker.write(json.dumps(payload, sort_keys=True) + "\n")
        return True
    except OSError:
        return False


def run_once(kit_root: Path, runtime: Path) -> dict:
    drifted, info = verify_tree(kit_root)
    report: dict = {
        "schema": SCHEMA,
        "checked_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": "verified",
        "drifted_files": drifted,
        "verify": info,
        "recovery": {"attempted": False},
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }
    if not drifted:
        return report
    # An older backup's own checker is neither trusted code nor evidence
    # that its files are safe to reintroduce into the running generation.
    report["state"] = "halted"
    report["recovery"]["reason"] = "pinned_stopped_recovery_required"
    report["halt_written"] = _write_halt(runtime)
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="File-integrity guard; stopped recovery on drift.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/integrity-guard.json)")
    ap.add_argument("--once", action="store_true", help="Verify once and exit")
    ap.add_argument("--watch", action="store_true", help="Verify periodically")
    ap.add_argument("--interval", type=int, default=900, help="Seconds between --watch passes")
    args = ap.parse_args(argv)
    if os.name == "nt":
        if args.watch and not args.once:
            print("V1_ROLE_HOLD reason=integrity_runs_in_existing_scheduler", flush=True)
            return 2
        from runpy import run_path

        try:
            allowed = run_path(str(Path(__file__).resolve().with_name("boot_preflight.py")))["in_owned_job"]("integrity", "KHATTRI-SCHEDULER")
        except (OSError, KeyError, RuntimeError, SyntaxError):
            allowed = False
        if not allowed:
            return 2

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)

    def _pass() -> tuple[dict, int]:
        try:
            report = run_once(kit_root, runtime)
        except Exception as exc:  # noqa: BLE001 - guard errors are reported, exit 1
            report = {"schema": SCHEMA, "state": "error",
                      "detail": f"guard_crashed:{type(exc).__name__}",
                      "network_calls": 0, "publish_authorized": False,
                      "uploads_performed": 0, "zero_mix": True}
        try:
            runtime.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(f".{out.name}.tmp")
            tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(out)
        except OSError:
            print("INTEGRITY_GUARD_WRITE_FAILED", flush=True)
            return report, 1
        code = {"verified": 0, "halted": 2}.get(report["state"], 1)
        print(f"INTEGRITY_GUARD_{report['state'].upper()} drift={len(report.get('drifted_files', []))} "
              f"checked={report.get('verify', {}).get('checked', 0)} network_calls=0 "
              f"path={_diag_path(out)}", flush=True)
        return report, code

    _report, code = _pass()
    if not args.watch or args.once:
        return code
    print(f"INTEGRITY_GUARD_WATCH_ACTIVE interval={max(60, args.interval)}s", flush=True)
    while True:
        try:
            time.sleep(max(60, args.interval))
        except KeyboardInterrupt:
            print("INTEGRITY_GUARD_WATCH_STOPPED reason=interrupt", flush=True)
            return 0
        _report, code = _pass()
        if code == 2:
            print("INTEGRITY_GUARD_WATCH_STOPPED reason=halted_waiting_for_human", flush=True)
            return 2




CRASH_LOG_NAME = "integrity-guard-crash.log"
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
        print(f"INTEGRITY_GUARD_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
