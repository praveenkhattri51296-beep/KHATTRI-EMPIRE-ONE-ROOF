"""Small, deterministic agents. They inspect and repair only safe local state."""
from __future__ import annotations
import json
import os
import py_compile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

@dataclass
class AgentResult:
    name: str
    status: str
    detail: dict[str, Any]


def _json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def integrity_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    required = ["main.py", "scripts/auto_publish.py", "channel1-dark-v3/scripts-bank.json",
                ".github/workflows/control-plane.yml"]
    missing = [p for p in required if not (root / p).exists()]
    syntax_errors = []
    for path in list((root / "autopilot").glob("*.py")) + [root / "main.py"]:
        try: py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc: syntax_errors.append(str(exc)[:180])
    status = "ok" if not missing and not syntax_errors else "error"
    return AgentResult("integrity", status, {"missing": missing, "syntax_errors": syntax_errors})


def content_agent(root: Path, config: dict[str, Any]) -> AgentResult:
    channels = []
    for channel in config["channels"]:
        bank = _json(root / channel["bank"], {})
        jobs = bank.get("jobs", [])
        longs = sum(1 for j in jobs if j.get("kind") != "short" and (j.get("est_sec") or 999) > 60)
        shorts = len(jobs) - longs
        need = config["content"]["min_ready_days"]
        channels.append({"id": channel["id"], "longs": longs, "shorts": shorts,
                         "ready_days": longs, "target_days": need})
    warning = any(c["ready_days"] < c["target_days"] for c in channels)
    return AgentResult("content", "warning" if warning else "ok", {"channels": channels})


def queue_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    data = _json(root / "state" / "publish-queue.json", {"items": []})
    counts: dict[str, int] = {}
    stale = 0
    now = datetime.now().astimezone()
    for item in data.get("items", []):
        state = item.get("state", "unknown")
        counts[state] = counts.get(state, 0) + 1
        try:
            slot = datetime.fromisoformat(item["slot"])
            stale += int(state == "queued" and slot < now)
        except (KeyError, TypeError, ValueError): pass
    status = "warning" if stale or counts.get("failed", 0) else "ok"
    return AgentResult("queue", status, {"counts": counts, "overdue": stale})


def credentials_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    names = ["YT_CREDENTIALS", "YT_TOKENS_MAIN", "META_ACCESS_TOKEN", "DROPBOX_TOKEN"]
    local = {"YT_CREDENTIALS": root / "config/credentials.json",
             "YT_TOKENS_MAIN": root / "config/tokens-main.json"}
    present = {n: bool(os.environ.get(n)) or bool(local.get(n) and local[n].exists()) for n in names}
    # Presence only. Never read or return credential contents.
    required_ok = present["YT_CREDENTIALS"] and present["YT_TOKENS_MAIN"]
    return AgentResult("credentials", "ok" if required_ok else "blocked",
                       {"present": present, "note": "Official OAuth is required for external actions."})


def media_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    images = [p for base in (root / "channel1-dark-v3/art", root / "babloo-auto/art", root / "babloo-auto/panels")
              if base.exists() for p in base.rglob("*") if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png")]
    videos = [p for base in (root / "channel1-dark-v3/output", root / "babloo-auto/output")
              if base.exists() for p in base.glob("*.mp4") if p.stat().st_size > 0]
    status = "ok" if len(images) >= 20 else "warning"
    return AgentResult("media", status, {"images": len(images), "rendered_videos": len(videos), "minimum_images": 20})


def integrations_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    registry = _json(root / "config/integrations.json", {})
    result = {}
    for name, item in registry.items():
        required = item.get("required", [])
        result[name] = {"mode": item.get("mode"), "enabled": bool(item.get("enabled")),
                        "configured": all(bool(os.environ.get(key)) for key in required) if required else True}
    active = sum(x["enabled"] and x["configured"] for x in result.values())
    return AgentResult("integrations", "ok" if active else "warning", {"active": active, "platforms": result})


def rights_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    manifest = _json(root / "state/rights-manifest.json", {"items": {}})
    items = manifest.get("items", {})
    approved = sum(bool(x.get("approved")) for x in items.values())
    return AgentResult("rights", "ok" if items and approved == len(items) else "blocked",
                       {"approved": approved, "total": len(items), "rule": "unverified media never becomes publish-ready"})


def monetization_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    data = _json(root / "state/monetization.json", {})
    required = ("studio_status", "subscribers", "public_watch_hours_365d", "public_shorts_views_90d")
    missing = [key for key in required if data.get(key) is None]
    return AgentResult("monetization", "waiting-data" if missing else "ok",
                       {"missing": missing, "studio_status": data.get("studio_status", "unknown"),
                        "rule": "YouTube Studio Earn is authoritative; this agent never invents eligibility."})


def policy_agent(root: Path, config: dict[str, Any]) -> AgentResult:
    policy = _json(root / "policy/youtube-policy.json", {})
    required = {"original_or_licensed", "human_review_for_publish", "no_engagement_manipulation",
                "no_credential_bypass"}
    missing = sorted(required - set(policy.get("rules", {})))
    autonomy = config["autonomy"]
    unsafe = autonomy.get("destructive_actions") or autonomy.get("external_publish") not in (True, False)
    return AgentResult("policy", "error" if missing or unsafe else "ok",
                       {"missing_rules": missing, "external_publish": autonomy["external_publish"],
                        "destructive_actions": autonomy["destructive_actions"]})

AGENTS: tuple[Callable[[Path, dict[str, Any]], AgentResult], ...] = (
    integrity_agent, content_agent, queue_agent, credentials_agent, media_agent,
    integrations_agent, rights_agent, monetization_agent, policy_agent,
)
