#!/usr/bin/env python3
"""Multi-drive storage pool + smart retention for the 24/7 laptop kit.

Keeps the laptop + Drive acting as a lean Private Sovereign Cloud:

  1. DRIVES (always, read-only): scans fixed drives (C:/D:/E:/F:/G: on
     Windows via ``wmic logicaldisk``; ``/`` elsewhere) and reports
     free/total per drive plus the freest routing target.
  2. RETENTION (runtime/ only, bounded): gzips ``*.log`` files older than
     ``--min-age-days`` (round-trip verified before the original is
     removed) and deletes byte-identical duplicates (keeps newest).
  3. ROUTE (cold only): moves ``runtime/ledger_archive/*.jsonl`` older than
     ``--min-age-days`` to ``KHATTRI-COLD/ledger_archive/`` on the freest
     drive (sha-verified copy, then the original is removed; every move is
     receipted in ``runtime/cold-route-manifest.jsonl``).

Hard refusals (fail closed, counted with reasons, never fatal):

  * Live state is never touched: the live ledger, ``*.json`` reports,
    ``*.flag``/``*.json`` markers, ``backup-*``/``failed-*`` rollback trees,
    ``scratch/`` (thermal hygiene owns it), ``KHATTRI-BLIND-OUTPUT/``,
    ``.secure/`` and anything outside ``runtime/`` (except the cold target).
  * Secrets never move and never compress: forbidden names/suffixes are
    refused, and every candidate is scanned by the L5 secret firewall
    (``secret_firewall.scan_path``); a blocked file is skipped with its
    kind codes, never read into any report.
  * At most ``--max-actions`` (default 100) mutating actions per run; the
    rest wait for the next run. No runaway, no wipe semantics: only
    verified-old-log compression, identical-duplicate removal, and
    verified cold-archive moves exist in this module.

Exit 0 whenever the report is written (truth lives in its ``state`` and
counters); 1 only when the report itself cannot be written.

Usage (scheduler runs this daily; Owner never needs to):
    python -I -B app/scripts/storage_pool.py --kit-root . --runtime runtime
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_STORAGE_POOL_V1"
REPORT_NAME = "storage-pool.json"
ARCHIVE_DIRNAME = "ledger_archive"
COLD_DIRNAME = "KHATTRI-COLD"
MANIFEST_NAME = "cold-route-manifest.jsonl"

DEFAULT_MIN_AGE_DAYS = 7
DEFAULT_MAX_ACTIONS = 100
WINDOWS_POOL_DRIVES = ("C:", "D:", "E:", "F:", "G:")

FORBIDDEN_NAMES = frozenset({
    "token.local.json", "token.json", "client_secret.json",
    "owner-priv.pem", "owner-pub.pem", "credentials.json",
    ".netrc", "id_rsa", "id_ed25519",
})
FORBIDDEN_SUFFIXES = (".pem", ".key", ".kdbx", ".pfx", ".p12")
# Live-state suffixes the pool never compresses, dedupes, moves, or deletes.
PROTECTED_SUFFIXES = (".json", ".flag", ".tmp")
PROTECTED_DIRS = frozenset({"backup-", "failed-", "scratch", "KHATTRI-BLIND-OUTPUT", ".secure"})


def clean_path_arg(raw: object) -> str:
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return '"<unprintable-path>"'


def _run_capture(argv: list[str], timeout: int = 30) -> str | None:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def parse_wmic_logicaldisk(text: str) -> list[dict]:
    """Parse ``wmic logicaldisk get DeviceID,FreeSpace,Size /value`` blocks.

    Returns [{device, free_bytes, total_bytes}] for entries with a positive
    size. Pure function — canned-testable.
    """
    out: list[dict] = []
    cur: dict[str, str] = {}

    def _flush() -> None:
        device = (cur.get("deviceid") or "").strip().upper()
        try:
            free = int((cur.get("freespace") or "0").strip())
            total = int((cur.get("size") or "0").strip())
        except ValueError:
            free, total = 0, 0
        if device and total > 0:
            out.append({"device": device[:8], "free_bytes": free, "total_bytes": total})
        cur.clear()

    for line in (text or "").splitlines() + [""]:
        stripped = line.strip()
        if not stripped:
            if cur:
                _flush()
            continue
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            cur[key.strip().lower()] = value.strip()
    return out


def scan_drives(extra_roots: list[str] | None = None) -> list[dict]:
    """Fixed-drive free space. Never raises; [] when nothing is readable."""
    drives: list[dict] = []
    try:
        if sys.platform == "win32" and not extra_roots:
            out = _run_capture(["wmic", "logicaldisk", "where", "DriveType=3",
                                "get", "DeviceID,FreeSpace,Size", "/value"])
            if out:
                drives = parse_wmic_logicaldisk(out)
        roots = [Path(r) for r in (extra_roots or (["/"] if sys.platform != "win32" else []))]
        for root in roots:
            try:
                usage = shutil.disk_usage(str(root))
            except OSError:
                continue
            if usage.total > 0:
                drives.append({"device": str(root),
                               "free_bytes": usage.free, "total_bytes": usage.total})
    except Exception:  # noqa: BLE001 - a scan never breaks the pool
        pass
    for entry in drives:
        try:
            total = entry["total_bytes"]
            entry["free_mb"] = round(entry["free_bytes"] / (1024 * 1024), 1)
            entry["total_mb"] = round(total / (1024 * 1024), 1)
            entry["pct_free"] = round(100.0 * entry["free_bytes"] / total, 1)
        except (KeyError, ZeroDivisionError, TypeError):
            entry["free_mb"] = None
            entry["total_mb"] = None
            entry["pct_free"] = None
    return drives


def pick_freest(drives: list[dict], current_device: str,
                pool: tuple[str, ...] = WINDOWS_POOL_DRIVES) -> dict | None:
    """Freest pool drive that is NOT the current one. Pure — canned-testable.

    Only pool members (C:/D:/E:/F:/G:) are eligible; ties break by device
    name so the choice is deterministic.
    """
    current = (current_device or "").upper().rstrip("\\/")
    candidates = [d for d in drives
                  if str(d.get("device", "")).upper() in pool
                  and str(d.get("device", "")).upper() != current
                  and isinstance(d.get("free_bytes"), int)]
    if not candidates:
        return None
    return sorted(candidates, key=lambda d: (-d["free_bytes"], str(d["device"])))[0]


def _current_device(runtime: Path) -> str:
    try:
        anchor = runtime.resolve().anchor
    except OSError:
        anchor = ""
    if not anchor and sys.platform == "win32":
        anchor = str(runtime)[:2]
    return (anchor or "/").upper()


def _firewall_scan(scripts_dir: Path, path: Path) -> tuple[bool, list[str]]:
    """L5 firewall verdict for one candidate. Fails closed (blocked) on error."""
    try:
        import importlib.util

        fw_py = scripts_dir / "secret_firewall.py"
        if fw_py.is_symlink() or not fw_py.is_file():
            return True, ["firewall_unavailable"]
        spec = importlib.util.spec_from_file_location("_pool_firewall", fw_py)
        if spec is None or spec.loader is None:
            return True, ["firewall_unavailable"]
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.scan_path(path)
    except Exception:  # noqa: BLE001 - any firewall fault blocks the action
        return True, ["firewall_unavailable"]


def _refuse_reason(runtime: Path, path: Path, live_ledger_name: str) -> str | None:
    """Fixed reason token, or None when the file is a retention candidate."""
    try:
        rel = path.relative_to(runtime)
    except ValueError:
        return "outside_runtime"
    if path.is_symlink() or not path.is_file():
        return "not_a_regular_file"
    if path.name == live_ledger_name:
        return "live_ledger"
    if path.name.lower() in FORBIDDEN_NAMES:
        return "forbidden_secret_name"
    lowered = path.name.lower()
    if any(lowered.endswith(sfx) for sfx in FORBIDDEN_SUFFIXES):
        return "forbidden_secret_suffix"
    if any(lowered.endswith(sfx) for sfx in PROTECTED_SUFFIXES):
        return "protected_live_state"
    first = rel.parts[0] if rel.parts else ""
    if any(first == name or first.startswith(name) for name in PROTECTED_DIRS):
        return "protected_dir"
    return None


def _sha256(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _is_old(path: Path, min_age_seconds: float, now: float) -> bool:
    try:
        return (now - path.stat().st_mtime) >= min_age_seconds
    except OSError:
        return False


def run_retention(runtime: Path, scripts_dir: Path, live_ledger_name: str,
                  min_age_seconds: float, max_actions: int) -> dict:
    """Compress old *.log + remove identical dupes. Returns counts. Never raises."""
    counts: dict = {"scanned": 0, "compressed": 0, "compressed_bytes_saved": 0,
                    "deduped": 0, "skipped": 0, "actions_capped": False}
    skip_reasons: dict[str, int] = {}
    now = time.time()
    actions = 0

    def _skip(reason: str) -> None:
        counts["skipped"] += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    try:
        candidates = sorted((p for p in runtime.rglob("*") if p.is_file() and not p.is_symlink()),
                            key=str)
    except OSError:
        counts["unreadable"] = True
        return counts

    # Pass 1: gzip old *.log (round-trip verified before removal).
    for path in candidates:
        if path.suffix.lower() != ".log":
            continue
        counts["scanned"] += 1
        reason = _refuse_reason(runtime, path, live_ledger_name)
        if reason is not None:
            _skip(reason)
            continue
        if not _is_old(path, min_age_seconds, now):
            _skip("too_fresh")
            continue
        if actions >= max_actions:
            counts["actions_capped"] = True
            _skip("action_cap")
            continue
        blocked, kinds = _firewall_scan(scripts_dir, path)
        if blocked:
            _skip(f"firewall_blocked:{kinds[0] if kinds else 'unknown'}")
            continue
        try:
            original = path.read_bytes()
            gz_path = path.with_name(path.name + ".gz")
            if gz_path.exists():
                _skip("gz_exists")
                continue
            tmp = path.with_name(f".{path.name}.gz.tmp")
            # filename="" + mtime=0: identical content compresses to identical
            # bytes (no name/time in the header), so the dedupe pass can still
            # recognize the pair afterwards.
            with open(tmp, "wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw,
                                   compresslevel=9, mtime=0) as fh:
                    fh.write(original)
            with gzip.open(tmp, "rb") as fh:
                if fh.read() != original:  # round-trip gate: bytes must survive
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    _skip("roundtrip_mismatch")
                    continue
            os.replace(tmp, gz_path)
            before = len(original)
            path.unlink()
            counts["compressed"] += 1
            counts["compressed_bytes_saved"] += max(0, before - gz_path.stat().st_size)
            actions += 1
        except OSError:
            _skip("io_error")

    # Pass 2: identical duplicates keep the newest, drop the rest.
    try:
        by_hash: dict[str, list[Path]] = {}
        for path in sorted((p for p in runtime.rglob("*") if p.is_file() and not p.is_symlink()),
                           key=str):
            if path.suffix.lower() not in (".log", ".gz", ".jsonl"):
                continue
            if _refuse_reason(runtime, path, live_ledger_name) is not None:
                continue
            digest = _sha256(path)
            if digest is None:
                continue
            by_hash.setdefault(digest, []).append(path)
        for digest, group in sorted(by_hash.items()):
            if len(group) < 2:
                continue
            try:
                group.sort(key=lambda p: (p.stat().st_mtime, str(p)), reverse=True)
            except OSError:
                continue
            for dupe in group[1:]:
                if actions >= max_actions:
                    counts["actions_capped"] = True
                    break
                blocked, kinds = _firewall_scan(scripts_dir, dupe)
                if blocked:
                    _skip(f"firewall_blocked:{kinds[0] if kinds else 'unknown'}")
                    continue
                try:
                    if _sha256(dupe) != digest:  # re-verify: identical or nothing
                        _skip("changed_during_pass")
                        continue
                    dupe.unlink()
                    counts["deduped"] += 1
                    actions += 1
                except OSError:
                    _skip("io_error")
    except OSError:
        counts["unreadable"] = True

    counts["skip_reasons"] = skip_reasons
    return counts


def run_routing(runtime: Path, scripts_dir: Path, live_ledger_name: str,
                cold_target: Path | None, min_age_seconds: float,
                max_actions: int, actions_used: int) -> dict:
    """Move cold ledger archives to the freest drive. Returns counts. Never raises."""
    counts: dict = {"scanned": 0, "moved": 0, "moved_bytes": 0,
                    "skipped": 0, "target": str(cold_target) if cold_target else None}
    skip_reasons: dict[str, int] = {}
    now = time.time()
    actions = actions_used

    def _skip(reason: str) -> None:
        counts["skipped"] += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    archive_dir = runtime / ARCHIVE_DIRNAME
    try:
        if archive_dir.is_symlink() or not archive_dir.is_dir():
            counts["skip_reasons"] = {"archive_dir_absent": 1}
            return counts
        members = sorted((p for p in archive_dir.iterdir()
                          if p.is_file() and not p.is_symlink()), key=str)
    except OSError:
        counts["unreadable"] = True
        return counts

    for path in members:
        if path.suffix.lower() != ".jsonl":
            continue
        counts["scanned"] += 1
        reason = _refuse_reason(runtime, path, live_ledger_name)
        if reason is not None:
            _skip(reason)
            continue
        if not _is_old(path, min_age_seconds, now):
            _skip("too_fresh")
            continue
        if cold_target is None:
            _skip("no_cold_target")
            continue
        if actions >= max_actions:
            counts["actions_capped"] = True
            _skip("action_cap")
            continue
        blocked, kinds = _firewall_scan(scripts_dir, path)
        if blocked:
            _skip(f"firewall_blocked:{kinds[0] if kinds else 'unknown'}")
            continue
        digest = _sha256(path)
        if digest is None:
            _skip("hash_failed")
            continue
        try:
            dest_dir = cold_target / ARCHIVE_DIRNAME
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / path.name
            if dest.exists():
                _skip("already_routed")
                continue
            tmp = dest_dir / f".{path.name}.route.tmp"
            shutil.copyfile(path, tmp)
            if _sha256(tmp) != digest:  # verified copy or nothing moves
                try:
                    tmp.unlink()
                except OSError:
                    pass
                _skip("copy_mismatch")
                continue
            os.replace(tmp, dest)
            moved_bytes = dest.stat().st_size
            path.unlink()
            receipt = {"moved_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                       "name": path.name, "sha256": digest, "bytes": moved_bytes,
                       "dest": str(dest)}
            manifest = runtime / MANIFEST_NAME
            with manifest.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(receipt, sort_keys=True) + "\n")
            counts["moved"] += 1
            counts["moved_bytes"] += moved_bytes
            actions += 1
        except OSError:
            _skip("io_error")

    counts["skip_reasons"] = skip_reasons
    counts["actions_used"] = actions
    return counts


def build_report(kit_root: Path, runtime: Path, scripts_dir: Path,
                 min_age_days: int, max_actions: int,
                 extra_roots: list[str] | None = None,
                 cold_override: str | None = None) -> dict:
    live_ledger_name = "khattri_v11_ledger.jsonl"
    drives = scan_drives(extra_roots)
    current = _current_device(runtime)
    freest = pick_freest(drives, current)
    cold_target: Path | None = None
    if cold_override:
        try:
            candidate = Path(cold_override).expanduser()
            if not candidate.is_symlink():
                cold_target = candidate
        except (TypeError, ValueError, OSError):
            cold_target = None
    elif freest is not None:
        try:
            candidate = Path(str(freest["device"]) + "\\") / COLD_DIRNAME
            if not candidate.is_symlink():
                cold_target = candidate
        except (TypeError, ValueError, OSError):
            cold_target = None

    min_age_seconds = max(0, min_age_days) * 86400.0
    retention = run_retention(runtime, scripts_dir, live_ledger_name,
                              min_age_seconds, max_actions)
    actions_used = retention["compressed"] + retention["deduped"]
    routing = run_routing(runtime, scripts_dir, live_ledger_name, cold_target,
                          min_age_seconds, max_actions, actions_used)

    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": "ok",
        "drives": drives,
        "current_device": current,
        "freest_pool_drive": (freest["device"] if freest else None),
        "cold_target": str(cold_target) if cold_target else None,
        "retention": retention,
        "routing": routing,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Multi-drive storage pool + smart retention.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None, help="Report path (default <runtime>/storage-pool.json)")
    ap.add_argument("--min-age-days", type=int, default=DEFAULT_MIN_AGE_DAYS)
    ap.add_argument("--max-actions", type=int, default=DEFAULT_MAX_ACTIONS)
    ap.add_argument("--roots", default=None,
                    help="Comma-separated scan roots (default: fixed drives)")
    ap.add_argument("--cold-target", default=None, help="Override cold archive dir")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)
    roots = [r.strip() for r in str(args.roots or "").split(",") if r.strip()] or None

    report = build_report(kit_root, runtime, kit_root / "app" / "scripts",
                          max(0, args.min_age_days), max(1, args.max_actions),
                          extra_roots=roots, cold_override=args.cold_target)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"STORAGE_POOL_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1
    retention = report["retention"]
    routing = report["routing"]
    print(f"STORAGE_POOL_OK drives={len(report['drives'])} freest={report['freest_pool_drive']} "
          f"compressed={retention['compressed']} deduped={retention['deduped']} "
          f"moved={routing['moved']} network_calls=0 path={_diag_path(out)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
