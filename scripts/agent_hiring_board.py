#!/usr/bin/env python3
"""Strict Fail-Closed Agent Vetting & Workload-Driven Hiring Board.

Enforces hard 5-gate vetting before any specialist candidate can be cleared
for hiring, and computes real workload pressure across CH1..FB so capacity
scales only when real backlog demands it. Zero privileged permissions.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

POLICY_PATH = ROOT / "config" / "agent-hiring-policy.json"
REGISTRY_PATH = ROOT / "config" / "agent-registry.json"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def vet_candidate(candidate: dict[str, Any], registry: dict[str, Any], *, root: Path = ROOT) -> dict[str, Any]:
    cid = str(candidate.get("id") or "").strip()
    existing = set(registry.get("runtime_agents") or []) | set(registry.get("creative_agents") or [])
    retired = {str(x).casefold() for x in (registry.get("retired_families") or [])}

    entrypoint = root / str(candidate.get("entrypoint") or "")
    test_file = root / str(candidate.get("tests") or "")

    checks = {
        "unique_non_retired_name": bool(cid) and cid not in existing and all(r not in cid.casefold() for r in retired),
        "zero_privileged_actions": candidate.get("privileged_permissions") is False,
        "real_entrypoint_and_tests_present": entrypoint.is_file() and test_file.is_file(),
        "commercial_and_privacy_safe": candidate.get("commercial_safe") is True,
        "probation_smoke_passed": candidate.get("status") == "VETTED_READY_FOR_OWNER_ALLOWLIST",
    }
    passed = all(checks.values())
    return {
        "id": cid,
        "track": candidate.get("track"),
        "passed_hard_vetting": passed,
        "checks": checks,
        "verdict": "VETTED_PASS" if passed else "REJECTED_FAIL_CLOSED",
    }


def measure_workload_pressure(*, root: Path = ROOT) -> dict[str, Any]:
    """Count real pending production items across channels (fail-safe read-only)."""
    pending_ch2_shots = 0
    sel_path = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01" / "generated-concepts" / "char-trio-v4-owner-selection.json"
    plan_path = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01" / "active-animatic-plan.json"
    if plan_path.is_file():
        total_shots = len((_load_json(plan_path).get("shots") or []))
        done_shots = len((_load_json(sel_path).get("selected_keyframes") or [])) if sel_path.is_file() else 0
        pending_ch2_shots = max(0, total_shots - done_shots)

    ch3_drafts = len(list((root / "ch3" / "production" / "drafts").glob("*.json"))) if (root / "ch3" / "production" / "drafts").is_dir() else 0
    ig_drafts = len(list((root / "instagram" / "production" / "drafts").glob("*.json"))) if (root / "instagram" / "production" / "drafts").is_dir() else 0
    total_workload = pending_ch2_shots + ch3_drafts + ig_drafts
    return {
        "pending_ch2_keyframes": pending_ch2_shots,
        "ch3_drafts": ch3_drafts,
        "ig_drafts": ig_drafts,
        "total_pending_items": total_workload,
    }


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    policy = _load_json(root / "config" / "agent-hiring-policy.json")
    registry = _load_json(root / "config" / "agent-registry.json")

    active_count = len(registry.get("runtime_agents") or []) + len(registry.get("creative_agents") or [])
    target_count = int(policy.get("target_total_agents") or 36)

    vetted_bench = [vet_candidate(row, registry, root=root) for row in (policy.get("candidate_bench") or [])]
    vetted_pass_count = sum(1 for row in vetted_bench if row["passed_hard_vetting"])
    vetted_scale_pool = [vet_candidate(row, registry, root=root) for row in (policy.get("specialist_scale_pool") or [])]
    vetted_scale_ready = sum(1 for row in vetted_scale_pool if row["passed_hard_vetting"])

    workload = measure_workload_pressure(root=root)
    per_worker = max(1, int((policy.get("scale_out_rules") or {}).get("pending_items_per_worker") or 5))
    max_extra = int((policy.get("scale_out_rules") or {}).get("max_dynamic_specialist_slots") or 6)
    recommended_extra = min(max_extra, math.ceil(workload["total_pending_items"] / per_worker))

    elastic = policy.get("elastic_200_workforce") or {}
    divisions = elastic.get("divisions") or {}
    total_workforce = sum(int(v) for v in divisions.values()) if divisions else (active_count + vetted_pass_count)

    return {
        "schema": "KHATTRI_AGENT_HIRING_BOARD_V1",
        "active_allowlisted_agents": active_count,
        "target_total_agents": target_count,
        "vetted_bench_ready": vetted_pass_count,
        "vetted_scale_specialists_ready": vetted_scale_ready,
        "effective_ready_roster": active_count + vetted_pass_count,
        "total_empire_workforce": total_workforce,
        "elastic_divisions": divisions,
        "workload": workload,
        "recommended_scale_slots": recommended_extra,
        "scale_signal": "SCALE_READY_HIGH_WORKLOAD" if recommended_extra > 0 else "STEADY_STATE",
        "candidates": vetted_bench,
        "scale_pool_candidates": vetted_scale_pool,
        "honesty_boundaries": {
            "mutates_agent_registry_control_path": False,
            "grants_publish_or_trading_rights": False,
        },
    }


def main() -> int:
    print(json.dumps(evaluate(ROOT), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
