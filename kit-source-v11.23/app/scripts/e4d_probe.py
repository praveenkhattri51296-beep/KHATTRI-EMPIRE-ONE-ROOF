#!/usr/bin/env python3
"""E4(d) hook probe — keeps legal-uploader-hook.json LIVE on the 24/7 loop.

Each run quotes the kit CH1 launch schedule (read-only), picks the first
READY slot (the worker's own ``QUEUE_SLOT_STATES_READY``, imported from the
shipped worker — single source of truth, zero drift by construction), merges
optional Owner pins from ``runtime/e4d-request.json``, then runs
``legal_uploader_hook.main()`` in-process with the same ``--kit-root`` /
``--runtime`` the scheduler was given.

The hook is Phase-1 dry-run-only: it NEVER executes, NEVER networks. Without
Owner consent the report honestly says BLOCKED_CONSENT — a LIVE blocked state
for the heartbeat, never ``report_missing``, never a fake READY. The probe
hard-refuses ``--execute`` even if an Owner request file asks for it.

Owner request file (optional, all keys optional, strings only)::

    {"slot": "S04_NEW", "consent": "D:/vault/consent.json",
     "owner_pubkey": "D:/vault/owner-ed25519.pem",
     "consent_signature": "D:/vault/consent.sig",
     "asset": "D:/vault/S04_NEW.mp4", "thumbnail": "D:/vault/S04_NEW.jpg",
     "vault": "D:/vault"}

A request slot outside the locked schedule is ignored (fail closed onto the
discovered slot). An unreadable request file is ignored with a named reason.

Writes ``runtime/e4d-probe.json`` (this probe's own receipt) beside the hook's
``runtime/legal-uploader-hook.json``. Exit 0 whenever the probe completes
(truth lives in the reports' ``state`` fields); 1 only on IO misuse.

Usage (scheduler runs this; Owner never needs to):
    python -I -B app/scripts/e4d_probe.py --kit-root . --runtime runtime
"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_E4D_PROBE_V1"
REPORT_NAME = "e4d-probe.json"
REQUEST_NAME = "e4d-request.json"
HOOK_MODULE = "legal_uploader_hook.py"
WORKER_REL = Path("app/deployment/ch1_ch2_worker/worker.py")
REQUEST_MAX_BYTES = 64 * 1024
SCHEDULE_MAX_BYTES = 1024 * 1024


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


def _load_module(path: Path, tag: str):
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"probe module missing: {tag}")
    spec = importlib.util.spec_from_file_location(f"_e4d_{tag}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"probe module unloadable: {tag}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read_json_bounded(path: Path, limit: int) -> tuple[object, str]:
    try:
        if path.is_symlink() or not path.is_file():
            return None, "missing"
        if path.stat().st_size > limit:
            return None, "oversized"
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError):
        return None, "unreadable"


def discover_slot(kit_root: Path) -> tuple[str | None, str, str | None]:
    """Return (slot_id, source, schedule_rel_or_None).

    ``source`` is ``worker_ready`` (first READY slot per the worker's own
    state set), ``schedule_first`` (no READY slot; first listed slot), or a
    ``no_*`` reason when nothing usable was found. Never raises.
    """
    try:
        scripts_dir = kit_root / "app" / "scripts"
        if scripts_dir.is_symlink() or not scripts_dir.is_dir():
            return None, "no_worker_states", None
        resolved_root = kit_root.resolve()
        resolved_scripts = scripts_dir.resolve()
        if resolved_root not in resolved_scripts.parents:
            return None, "no_worker_states", None
        scripts_path = str(resolved_scripts)
        if scripts_path not in sys.path:
            sys.path.insert(0, scripts_path)
        worker = _load_module(kit_root / WORKER_REL, "worker")
        sched_rel = worker.CH1_LAUNCH_SCHEDULE_REL
        ready_states = set(worker.QUEUE_SLOT_STATES_READY)
    except Exception:  # noqa: BLE001 - discovery must degrade honestly
        return None, "no_worker_states", None
    try:
        schedule_path = kit_root / "app" / Path(str(sched_rel))
    except (TypeError, ValueError):
        return None, "no_schedule_path", None
    doc, state = _read_json_bounded(schedule_path, SCHEDULE_MAX_BYTES)
    if state != "ok" or not isinstance(doc, dict):
        return None, f"no_schedule_{state}", None
    slots = doc.get("slots")
    if not isinstance(slots, list) or not slots:
        return None, "no_schedule_slots", None
    listed: list[str] = []
    for entry in slots:
        if not isinstance(entry, dict):
            continue
        sid = entry.get("slot_id")
        if isinstance(sid, str) and sid.strip():
            listed.append(sid.strip())
    if not listed:
        return None, "no_slot_ids", None
    for entry in slots:
        if not isinstance(entry, dict):
            continue
        sid = entry.get("slot_id")
        status = entry.get("asset_status")
        if (isinstance(sid, str) and sid.strip()
                and isinstance(status, str) and status in ready_states):
            return sid.strip(), "worker_ready", sched_rel.as_posix() if hasattr(sched_rel, "as_posix") else str(sched_rel)
    return listed[0], "schedule_first", sched_rel.as_posix() if hasattr(sched_rel, "as_posix") else str(sched_rel)


def read_owner_request(runtime: Path) -> tuple[dict, str]:
    """Optional Owner pins. Returns (pins, reason). Never raises."""
    doc, state = _read_json_bounded(runtime / REQUEST_NAME, REQUEST_MAX_BYTES)
    if state == "missing":
        return {}, "no_owner_request"
    if state != "ok" or not isinstance(doc, dict):
        return {}, f"owner_request_{state}"
    pins: dict[str, str] = {}
    for key in ("slot", "consent", "owner_pubkey", "consent_signature",
                "asset", "thumbnail", "vault"):
        value = doc.get(key)
        if isinstance(value, str) and value.strip():
            pins[key] = value.strip()[:512]
    # Phase-1 dry-run only: an execute ask is refused without a trace of doubt.
    if doc.get("execute") is True:
        pins.pop("execute", None)
        return pins, "owner_request_ok_execute_refused"
    return pins, "owner_request_ok"


def run_probe(kit_root: Path, runtime: Path) -> dict:
    """Discover slot, merge Owner pins, run the hook. Returns the receipt."""
    slot, source, sched_rel = discover_slot(kit_root)
    pins, request_reason = read_owner_request(runtime)
    hook_rc: int | None = None
    hook_state = "not_run"
    hook_error: str | None = None
    effective_slot = slot
    if "slot" in pins:
        # Owner pins win — but only inside the locked schedule (fail closed).
        try:
            worker = _load_module(kit_root / WORKER_REL, "worker")
            sched_path = kit_root / "app" / Path(str(worker.CH1_LAUNCH_SCHEDULE_REL))
            doc, _ = _read_json_bounded(sched_path, SCHEDULE_MAX_BYTES)
            known = {e.get("slot_id") for e in doc.get("slots", [])} if isinstance(doc, dict) else set()
        except Exception:  # noqa: BLE001 - schedule unreadable: keep discovered
            known = set()
        if pins["slot"] in known:
            effective_slot = pins["slot"]
            source = "owner_request"
        else:
            request_reason = "owner_request_slot_rejected"
    if effective_slot is None:
        receipt_state = "no_slot_discovered"
    else:
        hook_argv = ["--kit-root", str(kit_root), "--runtime", str(runtime),
                     "--slot", effective_slot]
        for key in ("consent", "owner_pubkey", "consent_signature",
                    "asset", "thumbnail", "vault"):
            if key in pins:
                hook_argv += [f"--{key.replace('_', '-')}", pins[key]]
        try:
            hook = _load_module(kit_root / "app" / "scripts" / HOOK_MODULE, "hook")
            hook_rc = int(hook.main(hook_argv))
        except SystemExit as exc:
            hook_rc = exc.code if isinstance(exc.code, int) else 1
            hook_error = "SystemExit"
        except BaseException as exc:  # noqa: BLE001 - hook death is a fact
            hook_rc = 1
            hook_error = type(exc).__name__
        hook_doc, hook_read = _read_json_bounded(
            runtime / "legal-uploader-hook.json", SCHEDULE_MAX_BYTES)
        if hook_read == "ok" and isinstance(hook_doc, dict):
            hook_state = str(hook_doc.get("state", "report_invalid"))
        else:
            hook_state = f"hook_report_{hook_read}"
        receipt_state = "probed"
    return {
        "schema": SCHEMA,
        "probed_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": receipt_state,
        "slot": effective_slot,
        "slot_source": source,
        "schedule_rel": sched_rel,
        "owner_request": request_reason,
        "hook_rc": hook_rc,
        "hook_state": hook_state,
        "hook_error": hook_error,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Probe the E4(d) hook so its report stays live.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None,
                    help="Receipt path (default <runtime>/e4d-probe.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)

    receipt = run_probe(kit_root, runtime)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"E4D_PROBE_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1
    print(f"E4D_PROBE_OK state={receipt['state']} slot={receipt['slot']} "
          f"source={receipt['slot_source']} hook_rc={receipt['hook_rc']} "
          f"hook_state={receipt['hook_state']} network_calls=0 path={_diag_path(out)}",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
