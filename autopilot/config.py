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


def load_config(root: Path) -> dict[str, Any]:
    path = root / "config" / "control-plane.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    out = json.loads(json.dumps(DEFAULTS))
    for section, value in data.items():
        if isinstance(value, dict) and isinstance(out.get(section), dict):
            out[section].update(value)
        else:
            out[section] = value
    return out
