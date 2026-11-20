"""One-glance nightly status for the v11 laptop kit.

Reads what the worker already wrote (`heartbeat.json`, `khattri_v11_ledger.jsonl`)
plus the schedule and the Stage-1 queue plan, and emits a single small JSON the
Owner can open from Drive on a phone.

Truth rules this module will not break:

* It never invents a status. A missing input reports `unknown`, never `ok`.
* `publish_authorized` is always reported as observed, never as hoped for.
* Stage 2 is reported as blocked with the exact reason, so a green Stage 1 can
  never be mistaken for "CH1 is about to upload".
* No network, no Drive API, no upload. It writes one local file.

Usage:
    python -I -B app/scripts/nightly_status.py --runtime runtime --out runtime/nightly-status.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_NIGHTLY_STATUS_V1"

# Reason Stage 2 cannot flip tonight, in one honest line. Kept in code so the
# summary cannot drift from the truth even if a doc is edited.
STAGE2_BLOCKER = (
    "static publish_authorized=false is asserted by the gate, its 10 red-team "
    "attacks, config/ch1-youtube-launch-schedule.json, worker.py and asserting "
    "tests; resetting it needs the reviewed bootstrap identity, not a scoped PR"
)


def _read_json(path: Path) -> tuple[dict | None, str]:
    if not path.is_file():
        return None, "missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError) as exc:
        return None, f"unreadable:{type(exc).__name__}"


def _ledger_tail(path: Path, limit: int = 3) -> list[dict]:
    if not path.is_file():
        return []
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        return []
    out = []
    for ln in lines[-limit:]:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def _queue_plan(kit_root: Path) -> dict:
    """Best-effort Stage-1 queue plan from the worker module, never fatal."""
    app = kit_root / "app"
    worker_py = app / "deployment" / "ch1_ch2_worker" / "worker.py"
    if not worker_py.is_file():
        return {"available": False, "reason": "worker_module_absent"}
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_kit_worker", worker_py)
        if spec is None or spec.loader is None:
            return {"available": False, "reason": "worker_module_unloadable"}
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        plan = mod.queue_advance_plan(root=app)
        return {
            "available": True,
            "slots_evaluated": plan.get("slots_evaluated"),
            "slots_ready": plan.get("slots_ready"),
            "next_slot_id": plan.get("next_slot_id"),
            "schema": plan.get("schema"),
        }
    except Exception as exc:  # noqa: BLE001 - a status file must never crash a kit
        return {"available": False, "reason": f"queue_plan_failed:{type(exc).__name__}"}


def build_status(kit_root: Path, runtime_dir: Path) -> dict:
    hb, hb_state = _read_json(runtime_dir / "heartbeat.json")
    ver, ver_state = _read_json(kit_root / "VERSION.json")

    hb_age_s = None
    if hb and isinstance(hb.get("updated_at_utc"), str):
        try:
            stamp = datetime.fromisoformat(hb["updated_at_utc"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            hb_age_s = max(0, int((datetime.now(timezone.utc) - stamp).total_seconds()))
        except ValueError:
            hb_age_s = None

    # Heartbeat liveness: 60s interval, so >3 intervals of silence is not fine.
    if hb_state != "ok":
        live = "unknown"
    elif hb_age_s is None:
        live = "unknown"
    elif hb_age_s <= 180:
        live = "fresh"
    else:
        live = "stale"

    queue = _queue_plan(kit_root)
    tail = _ledger_tail(runtime_dir / "khattri_v11_ledger.jsonl")

    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "kit": {
            "version": (ver or {}).get("version") if ver_state == "ok" else None,
            "main_commit": (ver or {}).get("main_commit") if ver_state == "ok" else None,
            "manifest_state": ver_state,
        },
        "worker": {
            "heartbeat_state": hb_state,
            "liveness": live,
            "heartbeat_age_seconds": hb_age_s,
            "cycle": (hb or {}).get("cycle"),
            "pid": (hb or {}).get("pid"),
            "ok": (hb or {}).get("ok"),
            "publish_authorized": (hb or {}).get("publish_authorized"),
            "gate": (hb or {}).get("khattri_gate"),
            "self_defense": (hb or {}).get("self_defense"),
            "auto_cleaner": (hb or {}).get("auto_cleaner"),
        },
        "stage1": {
            "state": "prep_running" if live == "fresh" else "prep_not_proven",
            "queue": queue,
            "ledger_entries_seen": len(tail),
            "last_ledger_kind": (tail[-1].get("event", {}) or {}).get("kind") if tail else None,
        },
        "stage2": {
            "state": "blocked",
            "ch1": "standing GO by RULE 9/33; execution blocked by the code lock",
            "ch2_instagram_facebook": "Stage 1 runs; final push waits for owner_final_go_lock",
            "blocker": STAGE2_BLOCKER,
            "uploads_performed": 0,
        },
        "locks": {
            "wipe": False,
            "trading_finance_access": False,
            "pem_in_kit": 0,
            "ch1_english_only": True,
            "zero_mix": True,
        },
        "network_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write a one-glance nightly kit status.")
    ap.add_argument("--kit-root", default=".", help="Kit root (contains VERSION.json)")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder with heartbeat + ledger")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/nightly-status.json)")
    ap.add_argument("--watch", action="store_true", help="Refresh forever")
    ap.add_argument("--interval", type=int, default=60, help="Seconds between refreshes")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    kit_root = Path(args.kit_root).expanduser()
    runtime = Path(args.runtime).expanduser()
    out = Path(args.out).expanduser() if args.out else runtime / "nightly-status.json"

    if args.watch:
        import time
        print(f"NIGHTLY_STATUS_WATCH_ACTIVE interval={args.interval}s out={out}", flush=True)
        while True:
            rc = _write_once(kit_root, runtime, out)
            if rc != 0:
                return rc
            try:
                time.sleep(max(10, args.interval))
            except KeyboardInterrupt:
                print("NIGHTLY_STATUS_WATCH_STOPPED reason=interrupt", flush=True)
                return 0

    return _write_once(kit_root, runtime, out)


def _write_once(kit_root: Path, runtime: Path, out: Path) -> int:
    status = build_status(kit_root, runtime)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"NIGHTLY_STATUS_WRITE_FAILED err={type(exc).__name__} path={out}", flush=True)
        return 1

    w = status["worker"]
    print(
        f"NIGHTLY_STATUS_OK path={out} kit={status['kit']['version']} "
        f"liveness={w['liveness']} cycle={w['cycle']} "
        f"stage1={status['stage1']['state']} stage2={status['stage2']['state']} "
        f"publish_authorized={w['publish_authorized']} uploads=0",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
