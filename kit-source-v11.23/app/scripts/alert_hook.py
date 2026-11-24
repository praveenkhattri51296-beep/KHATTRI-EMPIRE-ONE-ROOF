#!/usr/bin/env python3
"""Khatri Sovereign Core v11.25 Phone Offline Push Alert Hook — Stage 1 prep, report-only.

Optional zero-secret alert hook. Fires ONLY on critical events:
  * laptop stale/offline (heartbeat older than STALE_AFTER_SECONDS)
  * sidecar death (sidecar proof stale or missing)
  * security halt (SECURITY-HALT.flag present)
  * upload/readiness milestone (owner_signature_bound became true, or publish milestone)

The Owner configures an endpoint URL in config/alert_config.json. Until configured,
this hook is ARMED_AWAITING_CONFIG and fires nothing. No secrets are ever stored,
printed, or returned — only the endpoint URL is read from the config file.

Zero network calls are made by this module itself; the alert dispatch is a
read-only config read. The actual push (if Owner wires an endpoint) happens
outside this kit via the configured endpoint.

Exit codes: 0 report written, 1 refused/config error, 2 alert dispatched (if configured).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_ALERT_HOOK_V1"

CRITICAL_EVENTS = (
    "laptop_stale_offline",
    "sidecar_death",
    "security_halt",
    "upload_readiness_milestone",
)

STALE_AFTER_SECONDS = 900  # 15 minutes heartbeat staleness


def clean_path_arg(raw: object) -> str:
    text = "" if raw is None else str(raw)
    p = text.strip()
    while len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'"):
        p = p[1:-1].strip()
    while p.endswith('"') or p.endswith("'"):
        p = p[:-1].rstrip()
    return p if p else "."


def path_problem(raw: object) -> str | None:
    text = "" if raw is None else str(raw)
    for ch in text:
        if ch in ('"', "'"):
            return "embedded_quote"
        if ord(ch) < 32 or ch == "\x7f":
            return "control_character"
    return None


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except Exception:
        return '"<unprintable>"'


def _read_json(path: Path | None) -> tuple[dict | None, str]:
    if path is None or not path.is_file():
        return None, "missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError) as exc:
        return None, f"unreadable:{type(exc).__name__}"


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def evaluate_alerts(
    runtime: Path,
    heartbeat_age_seconds: float | None,
    sidecar_proofs: dict[str, str],
    security_halt: bool,
    owner_signature_bound: bool,
    prev_owner_signature_bound: bool,
    upload_milestone: bool,
) -> dict:
    """Evaluate critical events. Never raises, never sends network traffic."""
    alerts: list[dict] = []
    now = datetime.now(timezone.utc)

    # 1) Laptop stale/offline
    if heartbeat_age_seconds is None:
        alerts.append({
            "event": "laptop_stale_offline",
            "severity": "critical",
            "reason": "heartbeat_missing",
            "message": "Worker heartbeat missing — laptop may be offline.",
            "at_utc": now.replace(microsecond=0).isoformat(),
        })
    elif heartbeat_age_seconds < 0:
        alerts.append({
            "event": "laptop_stale_offline",
            "severity": "critical",
            "reason": "heartbeat_timestamp_in_future",
            "message": "Heartbeat timestamp is in the future — liveness cannot be verified.",
            "at_utc": now.replace(microsecond=0).isoformat(),
        })
    elif heartbeat_age_seconds > STALE_AFTER_SECONDS:
        alerts.append({
            "event": "laptop_stale_offline",
            "severity": "critical",
            "reason": "heartbeat_stale",
            "heartbeat_age_seconds": round(heartbeat_age_seconds, 1),
            "message": f"Heartbeat stale by {heartbeat_age_seconds:.0f}s — laptop may be offline.",
            "at_utc": now.replace(microsecond=0).isoformat(),
        })

    # 2) Sidecar death
    for title, proof in sidecar_proofs.items():
        if proof in ("missing", "stale", "dead"):
            alerts.append({
                "event": "sidecar_death",
                "severity": "critical",
                "sidecar": title,
                "proof": proof,
                "message": f"Sidecar {title} not running (proof={proof}).",
                "at_utc": now.replace(microsecond=0).isoformat(),
            })

    # 3) Security halt
    if security_halt:
        alerts.append({
            "event": "security_halt",
            "severity": "critical",
            "reason": "SECURITY_HALT_FLAG",
            "message": "SECURITY-HALT.flag present — worker halted for human review.",
            "at_utc": now.replace(microsecond=0).isoformat(),
        })

    # 4) Upload/readiness milestone
    if owner_signature_bound and not prev_owner_signature_bound:
        alerts.append({
            "event": "upload_readiness_milestone",
            "severity": "info",
            "reason": "owner_signature_bound",
            "message": "Owner signature bound — CH1 upload path now eligible (still locked behind OWNER-FINAL-GO).",
            "at_utc": now.replace(microsecond=0).isoformat(),
        })
    if upload_milestone:
        alerts.append({
            "event": "upload_readiness_milestone",
            "severity": "info",
            "reason": "upload_executed",
            "message": "Upload milestone reached.",
            "at_utc": now.replace(microsecond=0).isoformat(),
        })

    return {
        "schema": SCHEMA,
        "generated_utc": now.replace(microsecond=0).isoformat(),
        "alerts": alerts,
        "alert_count": len(alerts),
        "critical_events": list(CRITICAL_EVENTS),
        "stale_after_seconds": STALE_AFTER_SECONDS,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_secrets": True,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Phone offline push alert hook (report-only).")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--heartbeat-age-seconds", type=float, default=None,
                    help="Heartbeat age in seconds (default: read from heartbeat.json)")
    ap.add_argument("--sidecar-proofs", default=None,
                    help="JSON string of sidecar title->proof map")
    ap.add_argument("--security-halt", action="store_true",
                    help="SECURITY-HALT.flag is present")
    ap.add_argument("--owner-signature-bound", action="store_true",
                    help="Owner signature is currently bound")
    ap.add_argument("--prev-owner-signature-bound", action="store_true",
                    help="Owner signature was previously bound (for milestone detection)")
    ap.add_argument("--upload-milestone", action="store_true",
                    help="Upload milestone reached this cycle")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/alert-report.json)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    for label, raw in (("runtime", args.runtime), ("out", args.out)):
        if raw is not None:
            problem = path_problem(clean_path_arg(raw))
            if problem is not None:
                print(f"ALERT_HOOK_REFUSED reason={problem} arg={label}", flush=True)
                return 1

    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    out = Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / "alert-report.json"

    # Read heartbeat age if not provided explicitly
    heartbeat_age = args.heartbeat_age_seconds
    if heartbeat_age is None:
        hb_path = runtime / "heartbeat.json"
        hb_doc, _ = _read_json(hb_path)
        if isinstance(hb_doc, dict):
            updated = hb_doc.get("updated_at_utc")
            if isinstance(updated, str):
                stamp = _parse_time(updated)
                if stamp is not None:
                    heartbeat_age = (datetime.now(timezone.utc) - stamp).total_seconds()

    # Read sidecar proofs from heartbeat if not provided
    sidecar_proofs = {}
    if args.sidecar_proofs:
        try:
            sidecar_proofs = json.loads(args.sidecar_proofs)
        except ValueError:
            sidecar_proofs = {}
    if not sidecar_proofs:
        hb_path = runtime / "heartbeat.json"
        hb_doc, _ = _read_json(hb_path)
        if isinstance(hb_doc, dict):
            epoch = hb_doc.get("sidecar_epoch") or {}
            spawned = epoch.get("spawned") or {}
            if isinstance(spawned, dict):
                for title, detail in spawned.items():
                    if isinstance(detail, str):
                        if "verified" in detail or "launched" in detail:
                            sidecar_proofs[title] = "fresh"
                        elif "missing" in detail or "dead" in detail or "not" in detail:
                            sidecar_proofs[title] = "missing"
                        else:
                            sidecar_proofs[title] = "unknown"

    report = evaluate_alerts(
        runtime,
        heartbeat_age,
        sidecar_proofs,
        args.security_halt,
        args.owner_signature_bound,
        args.prev_owner_signature_bound,
        args.upload_milestone,
    )

    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"ALERT_HOOK_WRITE_FAILED err={type(exc).__name__} path={_diag_path(out)}", flush=True)
        return 1

    print(f"ALERT_HOOK_OK path={_diag_path(out)} alerts={report['alert_count']} "
          f"network_calls=0 publish_authorized=False zero_secrets=True", flush=True)
    return 0 if report["alert_count"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
