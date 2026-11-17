#!/usr/bin/env python3
"""Air-gapped, publish-locked CH1 + CH2 24/7 background readiness worker.

This worker continuously verifies the read-only pipeline state of YouTube CH1
(Unfortunately Human) and YouTube CH2 (ToonBaaZi) without ever mixing their
configs/assets, without mutating files or cloud accounts, and with YouTube
publishing permanently locked off.

Exit codes:
  0 — completed requested cycle(s) cleanly (read-only checks passed)
  1 — fail-closed configuration/readiness error
  2 — cleanly stopped by kill switch (CONTROL_PLANE_STOP, STOP, or PAUSE.flag)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CH1_ASSETS_REL = Path("config/ch1-selected-assets.json")
CH1_CONTROL_REL = Path("config/ch1-control-contract.json")
CH2_SELECTION_REL = Path("toonbaazi/production/episodes/tb-s01e01/active-selection.json")
CH2_INTAKE_REL = Path("toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json")
CH2_RIGHTS_REL = Path("toonbaazi/production/rights-clearance-contract.json")

MIN_INTERVAL_SECONDS = 60
MAX_INTERVAL_SECONDS = 3600
ALLOWED_HEALTH_HOSTS = frozenset({"127.0.0.1", "0.0.0.0"})
EXCLUDED_PILLARS = ("instagram", "facebook", "trading")


def kill_switch_active(root: Path = ROOT) -> bool:
    """Return True whenever env or file kill-switches demand an immediate halt."""
    flag = os.environ.get("CONTROL_PLANE_STOP", "").strip().lower()
    if flag in ("1", "true", "yes", "stop"):
        return True
    for name in ("STOP", "PAUSE.flag"):
        if os.path.lexists(root / name):
            return True
    return False


def _load_json(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or unsafe regular file: {path.name}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object: {path.name}")
    return data


def _sha256_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or unsafe script file: {path.name}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe_ch1(root: Path = ROOT) -> dict[str, Any]:
    """Read-only CH1 readiness probe (never touches CH2 files or publishes)."""
    failures: list[str] = []
    pinned_assets = 0
    try:
        assets_doc = _load_json(root / CH1_ASSETS_REL)
        if assets_doc.get("channel") != "CH1":
            failures.append("ch1_channel_mismatch")
        assets = assets_doc.get("assets")
        if not isinstance(assets, list) or len(assets) != 6:
            failures.append("ch1_expected_6_pinned_assets")
        else:
            keys = {item.get("key") for item in assets if isinstance(item, dict)}
            if len(keys) != 6:
                failures.append("ch1_duplicate_asset_keys")
            pinned_assets = len(assets)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch1_assets_error:{type(exc).__name__}")

    try:
        control_doc = _load_json(root / CH1_CONTROL_REL)
        if control_doc.get("allow_publish") is True or control_doc.get("publish_authorized") is True:
            failures.append("ch1_publish_lock_breached")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch1_control_error:{type(exc).__name__}")

    return {
        "pillar": "youtube_ch1",
        "ok": not failures,
        "state": "MONITORING_READY_PUBLISH_LOCKED" if not failures else "BLOCKED",
        "pinned_assets": pinned_assets,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "failures": failures,
    }


def probe_ch2(root: Path = ROOT) -> dict[str, Any]:
    """Read-only CH2 readiness probe (never touches CH1 files or publishes)."""
    failures: list[str] = []
    episode = None
    rights_categories = 0
    try:
        sel = _load_json(root / CH2_SELECTION_REL)
        episode = sel.get("episode")
        boundaries = sel.get("boundaries")
        if not isinstance(boundaries, dict) or boundaries.get("authorizes_publish") is not False:
            failures.append("ch2_publish_boundary_drift")
        if not isinstance(boundaries, dict) or boundaries.get("claims_release_ready") is not False:
            failures.append("ch2_release_boundary_drift")
        script_rel = sel.get("active_script")
        expected_sha = sel.get("active_script_sha256")
        if not isinstance(script_rel, str) or not isinstance(expected_sha, str):
            failures.append("ch2_active_script_pin_missing")
        else:
            actual_sha = _sha256_file(root / script_rel)
            if actual_sha != expected_sha:
                failures.append("ch2_active_script_sha_mismatch")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch2_selection_error:{type(exc).__name__}")

    try:
        intake = _load_json(root / CH2_INTAKE_REL)
        cats = intake.get("categories")
        if not isinstance(cats, list) or len(cats) != 6:
            failures.append("ch2_rights_categories_drift")
        else:
            rights_categories = len(cats)
        if intake.get("process_state") != "GREEN_100_RIGHTS_INTAKE_ROUTING_READY":
            failures.append("ch2_rights_intake_state_drift")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch2_intake_error:{type(exc).__name__}")

    try:
        rights = _load_json(root / CH2_RIGHTS_REL)
        if not isinstance(rights, dict):
            failures.append("ch2_rights_contract_invalid")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        failures.append(f"ch2_rights_contract_error:{type(exc).__name__}")

    return {
        "pillar": "youtube_ch2",
        "ok": not failures,
        "state": "MONITORING_READY_PUBLISH_LOCKED" if not failures else "BLOCKED",
        "episode": episode,
        "rights_categories": rights_categories,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "failures": failures,
    }


def evaluate_once(root: Path = ROOT, cycle: int = 1) -> dict[str, Any]:
    """Run one air-gapped read-only CH1 + CH2 readiness cycle."""
    ch1 = probe_ch1(root)
    ch2 = probe_ch2(root)
    ok = bool(ch1["ok"] and ch2["ok"])
    return {
        "schema_version": 1,
        "cycle": cycle,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": ok,
        "state": "READY_MONITORING_PUBLISH_LOCKED" if ok else "ATTENTION_REQUIRED",
        "air_gapped_ch1_ch2": True,
        "publish_authorized": False,
        "auto_upload_enabled": False,
        "cloud_mutation_enabled": False,
        "excluded_pillars": list(EXCLUDED_PILLARS),
        "ch1": ch1,
        "ch2": ch2,
        "truth": (
            "Read-only CH1 and CH2 pipeline readiness monitor only. Does not render "
            "live uploads, mutate Drive/Dropbox, bypass owner receipts, or publish to YouTube."
        ),
    }


def format_summary_line(report: dict[str, Any]) -> str:
    """Scanner-safe single-line status with zero raw hashes or private IDs."""
    return (
        f"CH1_CH2_WORKER_{'OK' if report.get('ok') else 'ATTENTION'} "
        f"cycle={report.get('cycle')} "
        f"ch1_assets={report['ch1']['pinned_assets']} "
        f"ch2_rights={report['ch2']['rights_categories']} "
        f"air_gapped=true "
        f"publish_authorized=false "
        f"auto_upload=false"
    )


def _start_health_server(host: str, port: int, state_ref: dict[str, Any], lock: Lock) -> HTTPServer:
    if host not in ALLOWED_HEALTH_HOSTS:
        raise ValueError("health host must be 127.0.0.1 or 0.0.0.0")
    if not (1 <= port <= 65535):
        raise ValueError("health port out of bounds")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/livez":
                body = b'{"live":true,"worker":"ch1_ch2_readiness","publish_authorized":false}\n'
                code = 200
            elif self.path == "/readyz":
                with lock:
                    ready = bool(state_ref.get("ok"))
                body = (
                    b'{"ready":true,"publish_authorized":false}\n'
                    if ready
                    else b'{"ready":false,"publish_authorized":false}\n'
                )
                code = 200 if ready else 503
            else:
                body = b'{"error":"not_found"}\n'
                code = 404
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer((host, port), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Air-gapped read-only CH1+CH2 readiness worker")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root path")
    parser.add_argument("--once", action="store_true", help="Run a single cycle and exit")
    parser.add_argument("--summary-only", action="store_true", help="Emit scanner-safe 1-line summary")
    parser.add_argument("--interval", type=int, default=300, help="Seconds between cycles (60-3600)")
    parser.add_argument("--max-cycles", type=int, default=0, help="0 = continuous 24/7 loop")
    parser.add_argument("--health-host", default="127.0.0.1", help="Health bind host (127.0.0.1 or 0.0.0.0)")
    parser.add_argument("--health-port", type=int, default=0, help="Optional loopback health server port")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not (MIN_INTERVAL_SECONDS <= args.interval <= MAX_INTERVAL_SECONDS):
        print(f"Interval must be between {MIN_INTERVAL_SECONDS} and {MAX_INTERVAL_SECONDS} seconds.", file=sys.stderr)
        return 1
    if args.max_cycles < 0:
        print("max-cycles must be >= 0.", file=sys.stderr)
        return 1

    root = args.root.resolve()
    stop_signal = {"requested": False}

    def _on_signal(signum: int, frame: Any) -> None:
        stop_signal["requested"] = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    state_ref: dict[str, Any] = {"ok": False}
    lock = Lock()
    server: HTTPServer | None = None
    if args.health_port > 0:
        server = _start_health_server(args.health_host, args.health_port, state_ref, lock)

    try:
        cycle = 0
        while True:
            if kill_switch_active(root) or stop_signal["requested"]:
                print("CH1_CH2_WORKER_STOPPED reason=kill_switch_or_signal", flush=True)
                return 2
            cycle += 1
            report = evaluate_once(root, cycle=cycle)
            with lock:
                state_ref["ok"] = report["ok"]
            if args.summary_only:
                print(format_summary_line(report), flush=True)
            else:
                print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
            if args.once:
                return 0 if report["ok"] else 1
            if args.max_cycles > 0 and cycle >= args.max_cycles:
                return 0 if report["ok"] else 1
            for _ in range(args.interval):
                if kill_switch_active(root) or stop_signal["requested"]:
                    print("CH1_CH2_WORKER_STOPPED reason=kill_switch_or_signal", flush=True)
                    return 2
                time.sleep(1)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
