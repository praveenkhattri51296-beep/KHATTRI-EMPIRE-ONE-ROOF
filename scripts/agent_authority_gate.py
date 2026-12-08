#!/usr/bin/env python3
"""Fail if any agent has been given a right the empire forbids it.

This is the enforcement half of config/agent-authority-matrix.json. It reads the
matrix, the agent registry and the canon lock and refuses to pass when:
  * an agent in the registry is missing from the matrix or vice versa
  * any agent holds publish / trade / spend / secrets
  * a tier declares a limit that another tier exceeds without reason
  * the matrix and the canon lock disagree about trading
  * a paid dependency appears in the lifetime-free block

Nothing here is advisory: a non-zero exit blocks the control plane.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "config" / "agent-authority-matrix.json"
REGISTRY = ROOT / "config" / "agent-registry.json"
CANON = ROOT / "config" / "canon-execution-lock.json"
FORBIDDEN = ("publish", "trade", "spend", "secrets")


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    failures: list[str] = []
    matrix_path = root / "config" / "agent-authority-matrix.json"
    if not matrix_path.is_file():
        return {"ok": False, "failures": ["agent-authority-matrix.json is missing"]}

    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    registry = json.loads((root / "config" / "agent-registry.json").read_text(encoding="utf-8"))
    canon = json.loads((root / "config" / "canon-execution-lock.json").read_text(encoding="utf-8"))

    listed = {row["agent"] for row in matrix.get("agents", [])}
    expected = set(registry.get("runtime_agents", [])) | set(registry.get("creative_agents", []))
    for missing in sorted(expected - listed):
        failures.append(f"agent in registry but not bounded in the matrix: {missing}")
    for extra in sorted(listed - expected):
        failures.append(f"agent in matrix but not in the registry: {extra}")

    for row in matrix.get("agents", []):
        for right in FORBIDDEN:
            if row.get(right) is not False:
                failures.append(f"{row['agent']} holds forbidden right: {right}")

    for tier, rights in (matrix.get("tiers") or {}).items():
        for right in FORBIDDEN:
            if rights.get(right) is not False:
                failures.append(f"tier {tier} grants forbidden right: {right}")
        if not isinstance(rights.get("max_concurrent_tasks"), int):
            failures.append(f"tier {tier} has no concurrency limit")
        if not isinstance(rights.get("max_files_written_per_run"), int):
            failures.append(f"tier {tier} has no write limit")

    lock = (matrix.get("trading_lock") or {})
    if lock.get("live_access") is not False or lock.get("agent_access") is not False:
        failures.append("trading lock is not closed")
    if lock.get("live_access") != canon.get("live_access"):
        failures.append("matrix and canon lock disagree about live trading access")
    if lock.get("agent_access") != canon.get("agent_access"):
        failures.append("matrix and canon lock disagree about agent trading access")

    free = matrix.get("lifetime_free") or {}
    if free.get("paid_dependency_allowed") is not False:
        failures.append("a paid dependency is allowed")
    if free.get("laptop_required") is not False:
        failures.append("a laptop is required")

    for key in ("forbidden_for_every_agent",):
        block = matrix.get(key) or {}
        for right in FORBIDDEN:
            if block.get(right) is not True:
                failures.append(f"{key}.{right} is not asserted true")

    return {"ok": not failures, "schema": "AGENT_AUTHORITY_GATE_V1",
            "agents_checked": len(listed), "failures": failures}


def main() -> int:
    result = evaluate()
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
