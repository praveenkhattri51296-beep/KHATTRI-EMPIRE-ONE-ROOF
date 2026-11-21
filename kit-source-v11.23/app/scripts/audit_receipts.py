"""Append-only hash-chain audit receipts for kit system events.

TRINETRA foundations (contract: ``audit.append_only_hash_chain``): a local,
tamper-evident JSONL ledger at ``runtime/system-audit.jsonl``. Every entry
carries ``prev_hash`` + ``entry_hash`` (SHA-256 over the canonical entry);
genesis uses 64 zeros. Verification replays the chain — any edit, delete, or
reorder breaks it loudly.

Receipts are privacy-minimal: callers pass short kind/detail strings, never
secret values, never file contents, never device serials. This module never
reads anything except the ledger it verifies, never touches the network, and
never deletes (not even on ``--verify`` failure — a broken chain is evidence,
not garbage).

Usage:
    python -I -B app/scripts/audit_receipts.py --runtime runtime --append thermal_throttle_on
    python -I -B app/scripts/audit_receipts.py --runtime runtime --append backup_verified --detail ok
    python -I -B app/scripts/audit_receipts.py --runtime runtime --verify
    python -I -B app/scripts/audit_receipts.py --runtime runtime --tail 5

Exit codes: 0 ok / chain valid, 1 usage or IO error, 2 chain broken.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_SYSTEM_AUDIT_V1"
LEDGER_NAME = "system-audit.jsonl"
GENESIS_HASH = "0" * 64
KIND_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")


def _entry_hash(prev_hash: str, kind: str, detail: str, ts: str) -> str:
    return hashlib.sha256(
        _canonical({"prev_hash": prev_hash, "kind": kind,
                    "detail": detail, "ts_utc": ts})).hexdigest()


def read_entries(ledger_path: Path) -> tuple[list[dict], str | None]:
    """Read the ledger. Returns (entries, error_reason_or_None)."""
    if ledger_path.is_symlink():
        return [], "ledger_is_symlink"
    if not ledger_path.is_file():
        return [], ""
    try:
        lines = ledger_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], "ledger_unreadable"
    entries: list[dict] = []
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            doc = json.loads(line)
        except ValueError:
            return [], f"line_{lineno}_invalid_json"
        if not isinstance(doc, dict):
            return [], f"line_{lineno}_not_object"
        entries.append(doc)
    return entries, ""


def verify_chain(entries: list[dict]) -> tuple[bool, str]:
    """Replay the hash chain. (True, tip_hash) or (False, reason)."""
    prev = GENESIS_HASH
    for index, entry in enumerate(entries):
        for key in ("schema", "kind", "detail", "ts_utc", "prev_hash", "entry_hash"):
            if key not in entry:
                return False, f"entry_{index}_missing_{key}"
        if entry.get("schema") != SCHEMA:
            return False, f"entry_{index}_schema_mismatch"
        if entry.get("prev_hash") != prev:
            return False, f"entry_{index}_chain_break"
        expect = _entry_hash(prev, str(entry.get("kind")),
                             str(entry.get("detail")), str(entry.get("ts_utc")))
        if entry.get("entry_hash") != expect:
            return False, f"entry_{index}_hash_mismatch"
        prev = str(entry.get("entry_hash"))
    return True, prev


def append_entry(ledger_path: Path, kind: str, detail: str = "") -> dict:
    """Append one receipt. Raises ValueError/OSError on any problem."""
    if not KIND_RE.fullmatch(kind):
        raise ValueError("invalid_kind")
    detail = str(detail or "")[:500]
    entries, err = read_entries(ledger_path)
    if err:
        raise ValueError(f"ledger_unreadable:{err}")
    ok, tip = verify_chain(entries)
    if not ok:
        raise ValueError(f"ledger_chain_broken:{tip}")
    ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    entry = {
        "schema": SCHEMA,
        "kind": kind,
        "detail": detail,
        "ts_utc": ts,
        "prev_hash": tip,
        "entry_hash": _entry_hash(tip, kind, detail, ts),
    }
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
        handle.flush()
    return entry


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Append-only hash-chain audit receipts.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--append", default=None, metavar="KIND",
                    help="Append a receipt of this kind (a-z0-9_)")
    ap.add_argument("--detail", default="", help="Short detail string (<=500 chars, no secrets)")
    ap.add_argument("--verify", action="store_true", help="Verify the chain")
    ap.add_argument("--tail", type=int, default=0, help="Print last N entries as JSON")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    ledger = runtime / LEDGER_NAME

    if args.append:
        try:
            entry = append_entry(ledger, clean_path_arg(args.append),
                                 clean_path_arg(args.detail))
        except (ValueError, OSError) as exc:
            print(f"AUDIT_APPEND_REFUSED reason={exc}", flush=True)
            return 1
        print(f"AUDIT_APPENDED kind={entry['kind']} tip={entry['entry_hash'][:12]} "
              f"path={_diag_path(ledger)}", flush=True)
        return 0

    if args.verify or args.tail:
        entries, err = read_entries(ledger)
        if err:
            print(f"AUDIT_UNREADABLE reason={err}", flush=True)
            return 1
        ok, tip = verify_chain(entries)
        if args.tail and args.tail > 0:
            print(json.dumps(entries[-args.tail:], indent=2, sort_keys=True))
        if ok:
            print(f"AUDIT_CHAIN_OK entries={len(entries)} tip={tip[:12]}", flush=True)
            return 0
        print(f"AUDIT_CHAIN_BROKEN reason={tip} entries={len(entries)}", flush=True)
        return 2

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
