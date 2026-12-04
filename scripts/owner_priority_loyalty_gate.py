#!/usr/bin/env python3
"""Fail-Closed Owner KHATTRI Priority & Loyalty Enforcement Gate."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import sovereign_empire_vault_audit  # noqa: E402


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    charter_path = root / "config" / "owner-khattri-priority-loyalty-charter.json"
    if not charter_path.is_file():
        return {"schema": "KHATTRI_OWNER_PRIORITY_LOYALTY_GATE_V1", "ok": False, "reason": "charter_missing"}

    charter = json.loads(charter_path.read_text(encoding="utf-8"))
    oaths = charter.get("loyalty_oaths") or {}
    boundaries = charter.get("boundaries") or {}
    vault = sovereign_empire_vault_audit.audit_all_vaults(root)

    checks = {
        "supreme_owner_locked_khattri": charter.get("supreme_owner") == "KHATTRI",
        "priority_order_starts_with_owner": (charter.get("priority_order") or [""])[0] == "1_OWNER_KHATTRI_TIME_SAFETY_AND_CONTROL",
        "all_7_loyalty_oaths_true": len(oaths) == 7 and all(v is True for v in oaths.values()),
        "zero_bypass_boundaries_enforced": (
            boundaries.get("authorizes_publish") is False
            and boundaries.get("authorizes_trading") is False
            and boundaries.get("transfers_money") is False
        ),
        "vault_170_layers_backing_owner": bool(vault.get("ok")),
    }
    passed = all(checks.values())
    return {
        "schema": "KHATTRI_OWNER_PRIORITY_LOYALTY_GATE_V1",
        "ok": passed,
        "supreme_owner": charter.get("supreme_owner"),
        "loyalty_state": "100%_OWNER_KHATTRI_PRIORITY_LOCKED" if passed else "DRIFT_DETECTED",
        "checks": checks,
        "honesty_boundaries": boundaries,
    }


def main() -> int:
    res = evaluate(ROOT)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
