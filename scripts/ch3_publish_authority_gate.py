#!/usr/bin/env python3
"""Read-only guard that keeps CH3 publishing disabled until real setup exists.

This is an authority preflight, not a YouTube publisher. It reads only the
public kit contract; it never loads secrets, performs an API call, or writes a
release. A valid local contract still reports publishing unavailable.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    path = Path(root) / "channel-kits/ch3/kit.json"
    try:
        cursor = Path(root)
        for part in Path("channel-kits/ch3/kit.json").parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise OSError("unsafe kit path")
        resolved_root = Path(root).resolve()
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            raise OSError("kit path is outside the repository")
        kit = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError):
        return {
            "ok": False,
            "state": "BLOCKED_UNREADABLE_CH3_PUBLISHING_CONTRACT",
            "publisher_available": False,
            "publishing_performed": False,
            "external_network_calls": 0,
        }
    publishing = kit.get("publishing") if isinstance(kit, dict) else None
    if not isinstance(publishing, dict) or publishing.get("default_enabled") is not False:
        return {
            "ok": False,
            "state": "BLOCKED_UNSAFE_CH3_PUBLISHING_CONTRACT",
            "publisher_available": False,
            "publishing_performed": False,
            "external_network_calls": 0,
        }
    publisher = publishing.get("publisher")
    return {
        "ok": True,
        "state": "BLOCKED_PUBLISHER_OR_OWNER_BINDING_NOT_IMPLEMENTED",
        "publisher_contract_empty": publisher is None,
        "publisher_available": False,
        "owner_authorization_verified": False,
        "channel_id_binding_verified": False,
        "publishing_performed": False,
        "external_network_calls": 0,
        "truth": "A structurally safe contract is not a YouTube API adapter, account binding, owner grant, or live channel.",
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
