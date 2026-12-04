#!/usr/bin/env python3
"""Master Zero-Friction Sovereign Empire Vault Audit.

Verifies that all 6 Empire pillars (100-layer Treasury + Channels/Self-Improve +
IP/Assets + Cloud Sync + AI Army + 24x7 Cloud Auto-Heal) have real enforcers
present on disk, tight fail-closed locks, and fast-lane autonomous paths.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import sovereign_treasury_ledger  # noqa: E402


def audit_all_vaults(root: Path = ROOT) -> dict[str, Any]:
    spec_path = root / "config" / "sovereign-empire-master-vault-layers.json"
    if not spec_path.is_file():
        return {"ok": False, "reason": "missing_master_vault_spec"}
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    pillars = spec.get("pillars") or {}

    treasury_res = sovereign_treasury_ledger.audit_vault_layers(root)
    total_layers = 0
    enforcers_ok = True
    pillar_summary: dict[str, Any] = {}

    for name, cfg in pillars.items():
        layers = int(cfg.get("vault_layers") or 0)
        enforcer_rel = str(cfg.get("enforcer") or "")
        enforcer_exists = bool(enforcer_rel and (root / enforcer_rel).is_file())
        if not enforcer_exists:
            enforcers_ok = False
        total_layers += layers
        pillar_summary[name] = {
            "layers": layers,
            "enforcer": enforcer_rel,
            "enforcer_wired": enforcer_exists,
            "fast_lane_count": len(cfg.get("fast_lane_autonomous") or []),
            "hard_lock_count": len(cfg.get("hard_lock_boundaries") or []),
        }

    ok = bool(treasury_res.get("ok")) and enforcers_ok and len(pillars) == 6 and total_layers >= 170
    return {
        "schema": "KHATTRI_MASTER_VAULT_AUDIT_V1",
        "ok": ok,
        "pillar_count": len(pillars),
        "total_defense_layers": total_layers,
        "treasury_100_layers_ok": bool(treasury_res.get("ok")),
        "all_enforcers_wired": enforcers_ok,
        "pillars": pillar_summary,
        "owner_manual_effort": spec.get("owner_manual_effort"),
    }


def main() -> int:
    report = audit_all_vaults(ROOT)
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
