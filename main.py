#!/usr/bin/env python3
"""Creator control-plane CLI. External actions remain fail-closed by default."""
from __future__ import annotations
import argparse
import json
import re
from pathlib import Path

SLUG_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,78}[a-z0-9])?\Z")
ROOT = Path(__file__).resolve().parent

def validate_slug(value: str) -> str:
    if not isinstance(value, str) or not SLUG_PATTERN.fullmatch(value):
        raise ValueError("slug must be 1-80 lowercase letters, digits, underscores, or hyphens; it must start and end with a letter or digit")
    return value

def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secure creator control plane")
    sub = parser.add_subparsers(dest="command")
    pre = sub.add_parser("preflight", help="validate an input without external activity")
    pre.add_argument("--slug", required=True); pre.add_argument("--dry-run", action="store_true")
    sub.add_parser("run", help="run all safe agents and production planning once")
    sub.add_parser("autopilot", help="one command: tests, repair, plan, audit and report")
    watch = sub.add_parser("watch", help="continuously run safe agents"); watch.add_argument("--once", action="store_true")
    dash = sub.add_parser("dashboard", help="serve local live dashboard")
    dash.add_argument("--host"); dash.add_argument("--port", type=int)
    # Backwards-compatible preflight interface.
    parser.add_argument("--slug"); parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    command = args.command or ("preflight" if args.slug else None)
    if command == "preflight":
        if not args.dry_run: parser.error("Dry-run only; pass --dry-run. Upload is not implemented here.")
        try: slug = validate_slug(args.slug)
        except ValueError as exc: parser.error(str(exc))
        print("SAFE PREFLIGHT — DRY RUN ONLY"); print(f"Candidate slug: {slug}")
        print("No API request, credential access, or upload was made."); return 0
    if command in ("run", "autopilot", "watch"):
        from autopilot.controller import Controller
        from autopilot.operations import run_tests
        from autopilot.safety import CycleBlocked, stop_requested
        stopped,reason=stop_requested(ROOT)
        if stopped:
            print(json.dumps({"status":"stopped","reason":reason,"actions_started":False},indent=2));return 2
        test_result = run_tests(ROOT) if command == "autopilot" else None
        if test_result is not None and not test_result["ok"]:
            print(json.dumps({"status": "blocked", "tests": test_result, "actions_started": False}, indent=2)); return 2
        try:
            controller = Controller(ROOT)
        except (OSError, ValueError, TypeError, AttributeError):
            print(json.dumps({"status": "blocked", "reason": "configuration is unavailable or unsafe",
                              "actions_started": False}, indent=2))
            return 2
        if command in ("run", "autopilot") or args.once:
            try:
                report = controller.run_once()
            except CycleBlocked as exc:
                print(json.dumps({"status": "blocked", "reason": str(exc),
                                  "actions_started": exc.actions_started}, indent=2))
                return 2
            if test_result is not None: report["tests"] = test_result
            print(json.dumps(report, indent=2))
            return 0 if report.get("status") == "ok" else 1
        watch_status = controller.run_forever()
        print(json.dumps({"status": watch_status}, indent=2))
        return 0 if watch_status == "stopped" else 2
    if command == "dashboard":
        from autopilot.config import load_config
        from autopilot.server import Dashboard
        try:
            cfg = load_config(ROOT)["security"]
            dashboard = Dashboard(ROOT)
            host, port = args.host or cfg["bind"], args.port or int(cfg["port"])
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            print(json.dumps({"status": "blocked", "reason": "configuration is unavailable or unsafe",
                              "actions_started": False}, indent=2))
            return 2
        dashboard.serve(host, port); return 0
    parser.print_help(); return 2

def main(argv: list[str] | None = None) -> int: return cli(argv)
if __name__ == "__main__": raise SystemExit(main())
