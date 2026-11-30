"""Small, deterministic agents. They inspect and repair only safe local state."""
from __future__ import annotations
import os
import stat
from itertools import islice
from dataclasses import dataclass
from datetime import datetime, timezone
from .command_gate import _timestamp as _known_timestamp
from pathlib import Path
from typing import Any, Callable
from .toonbaazi import audit as toonbaazi_audit
from .creative_engine import generate_battle, validate_battle
from .backtest import backtest
from .operations import _quality_json, read_current_bank_jobs
from .config import validate_primary_bank_config

@dataclass
class AgentResult:
    name: str
    status: str
    detail: dict[str, Any]


def integrity_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    required = ["main.py", "toonbaazi/episodes.json",
                "toonbaazi/series-canon.json", "toonbaazi/dna/drive-source-manifest.json",
                ".github/workflows/control-plane.yml"]
    missing = [p for p in required if not (root / p).exists()]
    syntax_errors = []
    from scripts.ci_artifact_secret_gate import read_regular
    sources = list(islice((root / 'autopilot').glob('*.py'), 257))
    if len(sources) > 256:
        return AgentResult('integrity', 'error', {'missing': missing,
                           'syntax_errors': ['Source inventory exceeds syntax-check budget.']})
    total_bytes = 0
    for path in sources + [root / "main.py"]:
        try:
            raw = read_regular(root, path.relative_to(root).as_posix())
            total_bytes += len(raw)
            if total_bytes > 12_000_000:
                syntax_errors.append('Source byte budget exceeded.')
                break
            compile(raw, path.name, 'exec')  # Syntax only: no execution or bytecode writes.
        except (OSError, ValueError, SyntaxError, RecursionError):
            # SyntaxError text can include private source lines and absolute paths.
            syntax_errors.append('Source syntax input is invalid or unsafe.')
    status = "ok" if not missing and not syntax_errors else "error"
    return AgentResult("integrity", status, {"missing": missing, "syntax_errors": syntax_errors})


def content_agent(root: Path, config: dict[str, Any]) -> AgentResult:
    try:
        validate_primary_bank_config(config)
        if 'channels' not in config:
            raise ValueError('content channels are missing')
        source_channels = config['channels']
        if any(channel.get('bank') != 'toonbaazi/episodes.json'
               or not isinstance(channel.get('id'), str) or not channel['id'].strip()
               for channel in source_channels):
            raise ValueError('invalid content channel')
    except (TypeError, ValueError):
        return AgentResult('content', 'error', {'rule': 'Content channel configuration is invalid or unsafe.'})
    channels = []
    try:
        jobs = read_current_bank_jobs(root) if source_channels else []
    except (OSError, ValueError):
        return AgentResult("content", "error", {"rule": "The current Toonbaazi bank is unsafe, missing or invalid."})
    for channel in source_channels:
        valid = [j for j in jobs if j.get("kind") == "long" and
                 type(j.get("runtime_target_sec")) is int and 300 <= j["runtime_target_sec"] <= 600]
        claimed_ready = [j for j in valid if j.get("approval") == "approved" and
                         j.get("rights_status") == "approved" and j.get("render_status") == "qc_passed"]
        channels.append({"id": channel["id"], "paused": bool(channel.get("paused")),
                         "valid_long_form": len(valid), "claimed_ready": len(claimed_ready), "production_ready": 0,
                         "proposals": sum(j.get("canon") == "proposal" for j in jobs),
                         "invalid_or_non_primary": len(jobs) - len(valid)})
    primary = [c for c in channels if not c["paused"]]
    warning = any(c["production_ready"] == 0 for c in primary)
    return AgentResult("content", "warning" if warning else "ok", {
        "channels": channels, "rule": "Status claims are not independent final-media, rights, QC or owner-approval evidence."})


def toonbaazi_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    try:
        detail = toonbaazi_audit(root)
    except (OSError, ValueError, KeyError):
        return AgentResult("toonbaazi_canon", "error", {"error": "Canon input could not be safely validated."})
    return AgentResult("toonbaazi_canon", "ok" if detail["ok"] else "error", detail)


def creative_room_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    try:
        battle = generate_battle(root, "tb-s01e01", 200)
        errors = validate_battle(battle)
    except (OSError, ValueError, KeyError):
        return AgentResult("creative_room", "error", {"error": "Creative input could not be safely validated."})
    return AgentResult("creative_room", "ok" if not errors else "error", {
        "episode": battle["episode"], "explored": battle["generated"],
        "shortlist": len(battle["shortlist"]), "digest": battle["candidate_digest"],
        "errors": errors, "truth": "structural preflight only; no views or artistic quality predicted"})


def audience_calibration_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    detail = backtest(root)
    return AgentResult("audience_calibration", "ok" if detail["status"] == "calibrated" else "waiting-data", detail)


def queue_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    try:
        data = _quality_json(root, 'state/publish-queue.json', missing={'items': []})
        if (not isinstance(data, dict) or not isinstance(data.get('items'), list)
                or any(not isinstance(item, dict)
                       or not isinstance(item.get('state', 'unknown'), str) for item in data['items'])):
            raise ValueError('invalid queue shape')
    except (OSError, ValueError):
        return AgentResult('queue', 'error', {'error': 'Queue input is invalid or unsafe; no repair performed.'})
    counts: dict[str, int] = {}
    stale = invalid_slots = 0
    now = datetime.now(timezone.utc)
    for item in data.get("items", []):
        state = item.get("state", "unknown")
        counts[state] = counts.get(state, 0) + 1
        if state != 'queued':
            continue  # Historical nonqueued timestamps are not new scheduling evidence.
        try:
            slot = _known_timestamp(item.get('slot'), 'slot', allow_minutes=True)
            stale += int(slot < now)
        except (TypeError, ValueError, OverflowError):
            invalid_slots += 1
    status = "warning" if stale or invalid_slots or counts.get("failed", 0) else "ok"
    return AgentResult("queue", status, {"counts": counts, "overdue": stale, 'invalid_slots': invalid_slots})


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
    images = videos = entries = directories = 0
    try:
        for parent in (root, root / 'toonbaazi'):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                if parent == root:
                    raise ValueError('missing media root')
                continue
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('unsafe media directory')
        pending = [(root / 'toonbaazi/assets', True), (root / 'toonbaazi/output', False)]
        while pending:
            directory, recursive = pending.pop()
            try:
                info = directory.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('unsafe media directory')
            directories += 1
            if directories > 256:
                raise ValueError('media directory budget')
            with os.scandir(directory) as listing:
                for entry in listing:
                    entries += 1
                    if entries > 2048:
                        raise ValueError('media entry budget')
                    metadata = entry.stat(follow_symlinks=False)
                    if (stat.S_ISLNK(metadata.st_mode)
                            or getattr(metadata, 'st_file_attributes', 0) & 0x400):
                        raise ValueError('linked media entry')
                    if stat.S_ISDIR(metadata.st_mode):
                        if recursive:
                            pending.append((Path(entry.path), True))
                    elif stat.S_ISREG(metadata.st_mode):
                        if metadata.st_nlink != 1:
                            raise ValueError('hardlinked media entry')
                        suffix = Path(entry.name).suffix.lower()
                        images += int(recursive and suffix in ('.jpg', '.jpeg', '.png'))
                        videos += int(not recursive and suffix == '.mp4' and metadata.st_size > 0)
                    else:
                        raise ValueError('nonregular media entry')
    except (OSError, ValueError):
        return AgentResult('media', 'error', {'error': 'Media metadata scope is unsafe or over budget.',
                                            'production_ready': 0})
    return AgentResult("media", "warning" if not videos else "ok", {
        "scope": "toonbaazi", "source_assets": images, "rendered_videos": videos,
        "production_ready": 0, "note": "File presence is technical health; animation, lip-sync and human QC gates are separate."})


def integrations_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    try:
        registry = _quality_json(root, 'config/integrations.json', missing={})
        if not isinstance(registry, dict) or any(not isinstance(item, dict) for item in registry.values()):
            raise ValueError('invalid integrations shape')
        for item in registry.values():
            required = item.get('required', [])
            if ('enabled' in item and type(item['enabled']) is not bool
                    or not isinstance(required, list)
                    or any(not isinstance(key, str) or not key.strip() or '=' in key or '\x00' in key
                           for key in required)
                    or len(set(required)) != len(required)):
                raise ValueError('invalid integration admission fields')
    except (OSError, ValueError):
        return AgentResult('integrations', 'error', {'error': 'Integrations input is invalid or unsafe.'})
    result = {}
    for name, item in registry.items():
        required = item.get("required", [])
        result[name] = {"mode": item.get("mode"), "enabled": bool(item.get("enabled")),
                        "configured": all(bool(os.environ.get(key)) for key in required) if required else True}
    active = sum(x["enabled"] and x["configured"] for x in result.values())
    return AgentResult("integrations", "ok" if active else "warning", {"active": active, "platforms": result})


def rights_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    try:
        manifest = _quality_json(root, 'state/rights-manifest.json', missing={'items': {}})
        items = manifest.get('items') if isinstance(manifest, dict) else None
        if not isinstance(items, dict) or any(not isinstance(row, dict) for row in items.values()):
            raise ValueError('invalid rights shape')
    except (OSError, ValueError):
        return AgentResult('rights', 'error', {'error': 'Rights input is invalid or unsafe.'})
    approved = sum(isinstance(row, dict) and row.get("approved") is True for row in items.values())
    status = "waiting-data" if items and approved == len(items) else "blocked"
    return AgentResult("rights", status,
                       {"approved": approved, "total": len(items),
                        "rule": "Boolean flags alone do not verify exact-asset rights; unverified media is not publish-ready."})


def monetization_agent(root: Path, _: dict[str, Any]) -> AgentResult:
    try:
        data = _quality_json(root, 'state/monetization.json', missing={})
        if not isinstance(data, dict):
            raise ValueError('invalid monetization shape')
    except (OSError, ValueError):
        return AgentResult('monetization', 'error', {'error': 'Monetization input is invalid or unsafe.'})
    required = ("studio_status", "subscribers", "public_watch_hours_365d", "public_shorts_views_90d")
    missing = [key for key in required if data.get(key) is None]
    invalid = []
    for key in required:
        value = data.get(key)
        if value is None:
            continue  # Missing observations remain waiting-data, never invented zeros.
        if key == 'studio_status':
            valid = isinstance(value, str) and bool(value.strip())
        elif key == 'public_watch_hours_365d':
            valid = type(value) in (int, float) and value >= 0
        else:
            valid = type(value) is int and value >= 0
        if not valid:
            invalid.append(key)
    if invalid:
        return AgentResult('monetization', 'error', {'invalid_fields': invalid,
                           'rule': 'Invalid observations do not establish eligibility; no change performed.'})
    return AgentResult("monetization", "waiting-data" if missing else "ok",
                       {"missing": missing, "studio_status": data.get("studio_status", "unknown"),
                        "rule": "YouTube Studio Earn is authoritative; this agent never invents eligibility."})


def policy_agent(root: Path, config: dict[str, Any]) -> AgentResult:
    required = {"original_or_licensed", "human_review_for_publish", "no_engagement_manipulation",
                "no_credential_bypass"}
    try:
        policy = _quality_json(root, 'policy/youtube-policy.json', missing={})
        rules = policy.get('rules', {}) if isinstance(policy, dict) else None
        if not isinstance(rules, dict):
            raise ValueError('invalid policy rules')
    except (OSError, ValueError):
        return AgentResult('policy', 'error', {'error': 'Policy input is invalid or unsafe; no change performed.'})
    missing = sorted(name for name in required
                     if not isinstance(rules.get(name), str) or not rules[name].strip())
    autonomy = config["autonomy"]
    unsafe = autonomy.get("destructive_actions") is not False or autonomy.get("external_publish") is not False
    return AgentResult("policy", "error" if missing or unsafe else "ok",
                       {"missing_rules": missing, "external_publish": autonomy["external_publish"],
                        "destructive_actions": autonomy["destructive_actions"]})

AGENTS: tuple[Callable[[Path, dict[str, Any]], AgentResult], ...] = (
    integrity_agent, toonbaazi_agent, creative_room_agent, audience_calibration_agent, content_agent, queue_agent, credentials_agent, media_agent,
    integrations_agent, rights_agent, monetization_agent, policy_agent,
)
