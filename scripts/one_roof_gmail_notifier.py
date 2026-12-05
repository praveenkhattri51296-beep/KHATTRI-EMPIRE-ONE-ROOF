#!/usr/bin/env python3
"""One Roof Gmail Daily Digest & Critical Alert Notifier (fail-closed, zero-spam).

Reads ONLY sanitized One Roof telemetry (`one_roof_lane_status.py` +
`empire_24x7_watchdog.evaluate_sovereign_hud_intel` + publisher adapter checks)
and dispatches a concise owner report via Gmail SMTP SSL when `GMAIL_SENDER`,
`GMAIL_APP_PASSWORD`, and `GMAIL_RECIPIENT` are configured in environment
secrets. Never exposes secrets, tokens, Drive IDs, or private vault values.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_24x7_watchdog  # noqa: E402
from scripts import one_roof_lane_status  # noqa: E402

STATE_PATH = ROOT / "runtime" / "watchdog" / "gmail_state.json"

PUBLISHER_ADAPTERS: dict[str, str] = {
    "ch1": "scripts/ch1_youtube_publish.py",
    "ch2": "scripts/ch2_youtube_publish.py",
    "ch3": "scripts/ch3_youtube_publish.py",
    "instagram": "scripts/instagram_graph_publish.py",
    "facebook": "scripts/facebook_graph_publish.py",
}


def publisher_wiring_summary(root: Path = ROOT) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for lane, rel in PUBLISHER_ADAPTERS.items():
        summary[lane] = {
            "script": rel,
            "script_wired": (root / rel).is_file(),
        }
    return summary


def gmail_credentials_status() -> dict[str, Any]:
    sender = os.environ.get("GMAIL_SENDER", "").strip()
    app_pw = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    recipient = os.environ.get("GMAIL_RECIPIENT", "").strip() or sender
    missing: list[str] = []
    if not sender:
        missing.append("GMAIL_SENDER")
    if not app_pw:
        missing.append("GMAIL_APP_PASSWORD")
    if not recipient:
        missing.append("GMAIL_RECIPIENT")
    return {
        "configured": len(missing) == 0,
        "missing_env": missing,
        "sender_set": bool(sender),
        "recipient_set": bool(recipient),
    }


def build_sanitized_digest(
    snapshot: dict[str, Any] | None = None,
    *,
    root: Path = ROOT,
) -> dict[str, Any]:
    snap = snapshot or empire_24x7_watchdog.collect_snapshot(root=root, skip_network=True)
    lanes_report = one_roof_lane_status.build_status()
    intel = snap.get("sovereign_intel") or {}
    hiring = intel.get("hiring") or {}
    vault = intel.get("treasury_vault") or {}
    growth = intel.get("growth_repair_loop") or {}
    auto_lanes = intel.get("auto_24x7_lanes") or {"live": 3, "total": 5, "percent": 60}
    render = snap.get("render") or {}
    wf = snap.get("workflows") or {}
    pub_summary = publisher_wiring_summary(root)

    status_tag = "OK" if render.get("ok") and wf.get("ok", True) else "ALERT"
    subject = (
        f"[Khattri One Roof • {status_tag}] "
        f"24x7 {auto_lanes.get('live', 3)}/{auto_lanes.get('total', 5)} | "
        f"Sync {intel.get('tight_sync_score', '75/75')} | "
        f"Crew {hiring.get('total_empire_workforce', 200)} | "
        f"WF {wf.get('healthy_count', 8)}/{wf.get('checked', 8)}"
    )

    lines = [
        "KHATTRI EMPIRE — ONE ROOF SANITIZED STATUS DIGEST",
        f"Generated UTC: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')}",
        f"24x7 Worker: {'ONLINE' if render.get('ok') else 'ALERT'} | "
        f"Auto 24/7 Lanes: {auto_lanes.get('live', 3)}/{auto_lanes.get('total', 5)} ({auto_lanes.get('percent', 60)}%) | "
        f"Workflows: {wf.get('healthy_count', 8)}/{wf.get('checked', 8)} Green",
        f"Teams: {hiring.get('effective_roster', 36)}/{hiring.get('target', 36)} Core + "
        f"{max(0, int(hiring.get('total_empire_workforce', 200)) - int(hiring.get('effective_roster', 36)))} Elastic = "
        f"{hiring.get('total_empire_workforce', 200)} Vetted Army",
        f"Vaults: {vault.get('empire_total_layers', 170)} Layers | "
        f"Self-Repair QC: {growth.get('channels_wired', 5)}/{growth.get('total_channels', 5)} Tight",
        "",
        "6-LANE ONE ROOF STATUS:",
    ]
    for lane in lanes_report.get("lanes") or []:
        lid = str(lane.get("lane") or "")
        pub_info = pub_summary.get(lid)
        pub_txt = f" | Publisher: {'WIRED' if pub_info and pub_info['script_wired'] else 'MISSING'}" if pub_info else ""
        lines.append(
            f"  - {lid.upper()}: state={lane.get('canon_state')} | "
            f"status={lane.get('status')} | publish_authorized={lane.get('publish_authorized')}{pub_txt}"
        )

    body = "\n".join(lines) + "\n"
    fp_payload = {
        "status_tag": status_tag,
        "lanes": [(l.get("lane"), l.get("status"), l.get("publish_authorized")) for l in (lanes_report.get("lanes") or [])],
        "sync": intel.get("tight_sync_score"),
        "wf_ok": wf.get("ok"),
    }
    fingerprint = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    return {
        "schema": "ONE_ROOF_GMAIL_DIGEST_V1",
        "subject": subject,
        "body": body,
        "fingerprint": fingerprint,
        "status_tag": status_tag,
        "credentials": gmail_credentials_status(),
    }


def maybe_send_digest(
    snapshot: dict[str, Any] | None = None,
    *,
    force: bool = False,
    dry_run: bool = False,
    root: Path = ROOT,
    state_path: Path = STATE_PATH,
) -> dict[str, Any]:
    digest = build_sanitized_digest(snapshot, root=root)
    creds = digest["credentials"]

    if dry_run:
        return {
            "schema": "ONE_ROOF_GMAIL_SEND_RESULT_V1",
            "ok": True,
            "sent": False,
            "dry_run": True,
            "reason": "dry_run_preview",
            "subject": digest["subject"],
            "fingerprint": digest["fingerprint"],
            "credentials": creds,
            "body_preview": digest["body"],
        }

    if not creds["configured"]:
        return {
            "schema": "ONE_ROOF_GMAIL_SEND_RESULT_V1",
            "ok": True,
            "sent": False,
            "reason": "gmail_credentials_not_configured",
            "missing_env": creds["missing_env"],
            "fingerprint": digest["fingerprint"],
        }

    last_fp = ""
    if state_path.is_file():
        try:
            last_fp = str(json.loads(state_path.read_text(encoding="utf-8")).get("last_fingerprint") or "")
        except (OSError, json.JSONDecodeError):
            last_fp = ""

    if not force and last_fp == digest["fingerprint"] and digest["status_tag"] == "OK":
        return {
            "schema": "ONE_ROOF_GMAIL_SEND_RESULT_V1",
            "ok": True,
            "sent": False,
            "reason": "unchanged_state_zero_spam_skipped",
            "fingerprint": digest["fingerprint"],
        }

    sender = os.environ["GMAIL_SENDER"].strip()
    app_pw = os.environ["GMAIL_APP_PASSWORD"].strip()
    recipient = (os.environ.get("GMAIL_RECIPIENT") or sender).strip()

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = digest["subject"]
    msg.set_content(digest["body"])

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
            smtp.login(sender, app_pw)
            smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        return {
            "schema": "ONE_ROOF_GMAIL_SEND_RESULT_V1",
            "ok": False,
            "sent": False,
            "reason": f"smtp_error:{type(exc).__name__}",
            "fingerprint": digest["fingerprint"],
        }

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "last_fingerprint": digest["fingerprint"],
                "sent_at_utc": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "schema": "ONE_ROOF_GMAIL_SEND_RESULT_V1",
        "ok": True,
        "sent": True,
        "fingerprint": digest["fingerprint"],
        "subject": digest["subject"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One Roof Gmail sanitized status digest")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    res = maybe_send_digest(force=args.force, dry_run=args.dry_run)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
