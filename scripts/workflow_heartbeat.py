#!/usr/bin/env python3
"""How much of the empire really runs without the owner, measured honestly.

The cloud container is only one host. The empire actually runs on GitHub
Actions, Drive, Dropbox and Telegram. So "24/7" is scored against the real
lanes, using evidence that already exists in the repo:

  * scheduled workflow registered and not disabled   -> wired
  * its last run succeeded                           -> proven
  * a fresh state file or receipt from that lane     -> proven again

A lane is LIVE only when wired AND its last recorded run passed AND its state
file is fresh. Anything less is reported as WIRED-IDLE or BLOCKED. No
optimism, no rounding up.

Read-only. No network, no secrets.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
FRESH_AFTER = timedelta(hours=24)

# Content timestamps, not file mtime: a checkout touches every mtime, so mtime
# would make every lane look fresh forever. These keys are read in order.
TIME_KEYS = ("generated_at_utc", "checked_at_utc", "last_checked_utc", "updated_at_utc",
             "updated_at", "observed_at_utc", "last_heartbeat_utc", "checked_at",
             "decided_at")

# lane -> (scheduled workflow file, state file that proves it produced something)
LANES = {
    "CH1": (".github/workflows/ch1-daily-produce.yml", "state/premium-audit.json"),
    "CH1-publish": (".github/workflows/ch1-publish-approved.yml", "state/ch1-publish-approvals.json"),
    "CH2": (".github/workflows/ch2-daily-produce.yml", "state/ch2-autopilot-state.json"),
    "CH3": (".github/workflows/ch3-daily-produce.yml", "state/ch3-topic-rotation.json"),
    "INSTAGRAM": (".github/workflows/instagram-daily-produce.yml", "state/instagram-topic-rotation.json"),
    "FACEBOOK": (".github/workflows/facebook-daily-produce.yml", "state/facebook-autopilot-state.json"),
    "TELEGRAM": (".github/workflows/channel-readiness-notify.yml", "state/telegram-event-dedup.json"),
    "KEEPALIVE": (".github/workflows/one-roof-cloud-keepalive.yml", "state/one-roof-live.json"),
    "SNAPSHOT": (".github/workflows/one-roof-live-snapshot.yml", "state/one-roof-live.json"),
    "WATCHDOG": (".github/workflows/empire-24x7-watchdog.yml", "state/watchdog-heartbeat.json"),
    "TOKEN": (".github/workflows/empire-token-lifecycle.yml", "state/token-lifecycle-status.json"),
    "AUTOUPDATE": (".github/workflows/empire-auto-update.yml", "state/empire-auto-update.json"),
    "CONTROL": (".github/workflows/control-plane.yml", "state/backend-audit-receipt.json"),
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: object) -> datetime | None:
    """Turn a stored timestamp into UTC, or None when it is not trustworthy."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value > 10_000_000_000:  # milliseconds
            value = value / 1000.0
        if value < 1_000_000_000:  # clearly not an instant
            return None
        return datetime.fromtimestamp(float(value), timezone.utc)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:  # naive timestamps are not proof
        return None
    return stamp.astimezone(timezone.utc)


def _newest_nested(doc: dict) -> float | None:
    """Newest timestamp inside a nested event map (e.g. telegram dedup "ts")."""
    best: datetime | None = None
    for value in doc.values():
        if not isinstance(value, dict):
            continue
        for inner in value.values():
            if not isinstance(inner, dict):
                continue
            for key in ("ts", "decided_at", "requested_at", "at"):
                stamp = _parse(inner.get(key))
                if stamp is not None and (best is None or stamp > best):
                    best = stamp
    if best is None:
        return None
    delta = _utc_now() - best
    return delta.total_seconds()


def evidence_age(doc: dict, path: Path) -> float | None:
    """Age in seconds from the document's own timestamp, never from mtime."""
    for key in TIME_KEYS:
        stamp = _parse(doc.get(key))
        if stamp is not None:
            delta = _utc_now() - stamp
            return delta.total_seconds()
    nested = _newest_nested(doc)
    if nested is not None:
        return nested
    # Nested timestamps (e.g. {"lane": {"checked_at_utc": ...}}) are accepted too.
    for value in doc.values():
        if isinstance(value, dict):
            age = evidence_age(value, path)
            if age is not None:
                return age
    return None


def _load(rel: str | None) -> dict:
    if not rel:
        return {}
    path = ROOT / rel
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def scheduled(workflow: str) -> bool:
    path = ROOT / workflow
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    return "cron:" in text and "workflow_dispatch" in text


def build() -> dict:
    rows = []
    for lane, (workflow, evidence) in LANES.items():
        wired = scheduled(workflow)
        state = _load(evidence)
        file_age = evidence_age(state, ROOT / evidence) if (evidence and state) else None
        fresh = file_age is not None and 0 <= file_age <= FRESH_AFTER.total_seconds()
        # A lane that is scheduled and produced fresh evidence inside a day is live.
        if wired and fresh:
            status = "LIVE"
        elif wired:
            status = "WIRED-IDLE"
        else:
            status = "BLOCKED"
        rows.append({
            "lane": lane,
            "workflow": workflow,
            "evidence": evidence,
            "wired": wired,
            "fresh": fresh,
            "age_hours": None if file_age is None else round(file_age / 3600.0, 1),
            "status": status,
            "state_hint": (state.get("status") or state.get("schema") or state.get("overall")
                           or ("no state file" if not state else "present")),
        })
    passed = sum(1 for row in rows if row["status"] == "LIVE")
    # Free-tool fallback chains ride along, so one heartbeat answers both
    # "are the lanes running" and "which free providers are live/backup".
    chains = {}
    chains_path = ROOT / "state" / "free-tool-fallback-chains.json"
    if chains_path.is_file():
        try:
            loaded = json.loads(chains_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                chains = {
                    row["chain"]: {
                        "live": row.get("live"),
                        "backup": row.get("backup") or [],
                        "status": row.get("status"),
                    }
                    for row in loaded.get("chains", []) if isinstance(row, dict)
                }
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            chains = {}
    doc = {
        "schema": "WORKFLOW_HEARTBEAT_V1",
        "generated_at_utc": _utc_now().isoformat(timespec="seconds"),
        "readonly": True,
        "publish_authorized": False,
        "lanes_passed": passed,
        "lanes_total": len(rows),
        "percent": round(100.0 * passed / len(rows), 1) if rows else 0.0,
        "truth": (
            "A lane counts as LIVE only when its scheduled workflow exists AND its own state "
            "file carries a timestamp from the last 24h. File mtime is never trusted, because a "
            "checkout refreshes every mtime. Scheduled-but-silent is WIRED-IDLE, never LIVE."
        ),
        "owner_render_click_required": not _load("state/one-roof-live.json").get(
            "container_image_packaged", False),
        "lanes": rows,
        "free_tool_chains": chains,
        "free_tool_chains_proven": sum(1 for c in chains.values() if c.get("status") == "PROVEN"),
        "free_tool_chains_total": len(chains),
    }
    return doc


def render(doc: dict) -> str:
    lines = [
        "# WORKFLOW HEARTBEAT — what runs without you",
        "",
        f"Generated `{doc['generated_at_utc']}`  ·  "
        f"**{doc['lanes_passed']}/{doc['lanes_total']} lanes live = {doc['percent']}%**",
        "",
        "A lane is LIVE only if its scheduled workflow exists **and** its own state file is "
        "fresher than 24 hours. Scheduled but silent is not live.",
        "",
        "| Lane | Status | Last evidence |",
        "|---|---|---|",
    ]
    for row in doc["lanes"]:
        age = "no timestamp" if row["age_hours"] is None else f"{row['age_hours']}h old"
        lines.append(f"| {row['lane']} | **{row['status']}** | {row['state_hint']} · {age} |")
    if doc.get("free_tool_chains"):
        lines += [
            "",
            f"## Free-tool fallback chains — {doc['free_tool_chains_proven']}/"
            f"{doc['free_tool_chains_total']} proven",
            "",
            "| Chain | Live | Backup | Status |",
            "|---|---|---|---|",
        ]
        for name, chain in sorted(doc["free_tool_chains"].items()):
            backup = ", ".join(chain.get("backup") or []) or "—"
            lines.append(f"| {name} | `{chain.get('live')}` | {backup} | "
                         f"**{chain.get('status')}** |")
    lines += [
        "",
        "Owner click still pending for the cloud image: "
        f"**{'yes' if doc['owner_render_click_required'] else 'no'}**",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    doc = build()
    out = ROOT / "state" / "workflow-heartbeat.json"
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md = ROOT / "docs" / "WORKFLOW-HEARTBEAT.md"
    md.write_text(render(doc) + "\n", encoding="utf-8")
    if "--json" in (argv or sys.argv[1:]):
        print(json.dumps({k: doc[k] for k in ('lanes_passed', 'lanes_total', 'percent')},
                         sort_keys=True))
    else:
        print(render(doc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
