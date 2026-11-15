from __future__ import annotations
import json
from pathlib import Path
from typing import Any

DEFAULTS = {
    "version": 1,
    "autonomy": {"safe_actions": True, "external_publish": False, "destructive_actions": False,
                 "max_retries": 3, "cycle_seconds": 900},
    "content": {"min_ready_days": 14, "daily_longs": 1, "daily_shorts": 2},
    "security": {"bind": "127.0.0.1", "port": 8787, "redact_secrets": True},
    "channels": [{"id": "toonbaazi", "platform": "youtube", "bank": "toonbaazi/episodes.json", "output": "toonbaazi/output", "primary": True}],
}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate configuration field")
        result[key] = value
    return result


def load_config(root: Path, *, require_explicit_safety: bool = False) -> dict[str, Any]:
    path = root / "config" / "control-plane.json"
    if require_explicit_safety:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    else:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("control-plane configuration must be an object")
    if require_explicit_safety:
        autonomy = data.get("autonomy")
        if (not isinstance(autonomy, dict) or autonomy.get("safe_actions") is not True
                or autonomy.get("external_publish") is not False
                or autonomy.get("destructive_actions") is not False):
            raise ValueError("explicit safe-cycle settings are missing or unsafe")
    out = json.loads(json.dumps(DEFAULTS))
    for section, value in data.items():
        if isinstance(value, dict) and isinstance(out.get(section), dict):
            out[section].update(value)
        else:
            out[section] = value
    return out
